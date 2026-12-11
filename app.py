import ipaddress
import json
import os
import re
import socket
import subprocess
from typing import Optional
from urllib.parse import urlparse

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI(title="ReelSnap yt-dlp Extractor API", version="1.0.0")

API_KEY = os.environ.get("YTDLP_API_KEY", "").strip()
BLOCKED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "music.youtube.com",
    "googlevideo.com",
    "ytimg.com",
    "localhost",
}


class ExtractRequest(BaseModel):
    url: str
    platform: Optional[str] = "all"


def _is_private_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        )
    except ValueError:
        return True


def _validate_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or len(url) > 2048:
        raise HTTPException(status_code=400, detail="Invalid URL.")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Only http/https URLs are supported.")
    host = (parsed.hostname or "").lower()
    if not host or "." not in host:
        raise HTTPException(status_code=400, detail="Invalid hostname.")
    if host in BLOCKED_HOSTS or any(host.endswith(f".{b}") for b in BLOCKED_HOSTS):
        msg = "YouTube links are not supported on ReelSnap." if "youtu" in host else "Blocked host."
        raise HTTPException(status_code=400, detail=msg)
    try:
        for info in socket.getaddrinfo(host, None):
            addr = info[4][0]
            if _is_private_ip(addr):
                raise HTTPException(status_code=400, detail="Restricted network address.")
    except HTTPException:
        raise
    except OSError:
        pass
    return url


def _format_duration(seconds) -> str:
    if not seconds:
        return ""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _build_options(info: dict) -> list[dict]:
    options = []
    seen_urls = set()
    formats = info.get("formats") or []

    # 1. Combined video+audio MP4 formats sorted by height desc
    combined = [
        f
        for f in formats
        if f.get("url")
        and f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
        and f.get("ext") in ("mp4", "m4v", None)
    ]
    combined.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)

    for idx, f in enumerate(combined[:3]):
        u = f["url"]
        if u in seen_urls:
            continue
        seen_urls.add(u)
        height = f.get("height")
        label = f"{height}p HD MP4" if height and height >= 720 else (f"{height}p MP4" if height else "Best MP4")
        badge = "HD" if (height or 0) >= 720 or idx == 0 else "SD"
        options.append(
            {
                "id": f"mp4_{idx}",
                "label": label,
                "ext": "MP4",
                "badge": badge,
                "directUrl": u,
            }
        )

    # Fallback top-level url if no combined format listed
    if not options and info.get("url"):
        u = info["url"]
        seen_urls.add(u)
        options.append(
            {
                "id": "best",
                "label": "Best Quality MP4",
                "ext": "MP4",
                "badge": "HD",
                "directUrl": u,
            }
        )

    # 2. Audio-only option
    audios = [
        f
        for f in formats
        if f.get("url")
        and f.get("vcodec") in (None, "none")
        and f.get("acodec") not in (None, "none")
    ]
    audios.sort(key=lambda f: f.get("abr") or f.get("tbr") or 0, reverse=True)
    if audios:
        au = audios[0]
        if au["url"] not in seen_urls:
            seen_urls.add(au["url"])
            ext = (au.get("ext") or "M4A").upper()
            options.append(
                {
                    "id": "audio",
                    "label": "Original Audio",
                    "ext": ext,
                    "badge": "AUDIO",
                    "directUrl": au["url"],
                }
            )

    # 3. Thumbnail
    thumb = info.get("thumbnail") or ""
    if thumb and thumb not in seen_urls:
        options.append(
            {
                "id": "thumb",
                "label": "Cover Thumbnail",
                "ext": "JPG",
                "badge": "COVER",
                "directUrl": thumb,
            }
        )

    return options


@app.get("/health")
def health():
    return {"status": "ok", "service": "reelsnap-ytdlp-api"}


@app.post("/extract")
def extract(req: ExtractRequest, x_api_key: Optional[str] = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized.")

    url = _validate_url(req.url)
    cmd = [
        "yt-dlp",
        "--dump-single-json",
        "--no-warnings",
        "--no-playlist",
        "--socket-timeout",
        "15",
        url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=28)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Extractor timed out. Please try again.")
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="yt-dlp binary is not installed.")

    if proc.returncode != 0 or not proc.stdout.strip():
        err_msg = (proc.stderr or "").strip().splitlines()[-1] if proc.stderr else "Could not extract media."
        err_msg = re.sub(r"^ERROR:\s*", "", err_msg)
        raise HTTPException(status_code=422, detail=err_msg[:220])

    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise HTTPException(status_code=502, detail="Invalid extractor response.")

    if "entries" in info and isinstance(info["entries"], list) and info["entries"]:
        info = info["entries"][0]

    options = _build_options(info)
    if not options:
        raise HTTPException(status_code=422, detail="No downloadable media formats found.")

    return {
        "title": (info.get("title") or info.get("description") or "Social Media Video")[:140],
        "uploader": info.get("uploader") or info.get("channel") or (req.platform or "Creator").upper(),
        "duration": _format_duration(info.get("duration")),
        "thumbnail": info.get("thumbnail") or "",
        "platform": req.platform or "all",
        "webpage_url": info.get("webpage_url") or url,
        "options": options,
    }
