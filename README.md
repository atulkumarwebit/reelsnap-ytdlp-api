# ReelSnap yt-dlp Extractor API (For Render Free Tier)

1. Push this folder (`reelsnap-ytdlp-api`) to a GitHub repository.
2. On Render (`dashboard.render.com`), click **New +** -> **Web Service**.
3. Connect your GitHub repo and configure:
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app:app --host 0.0.0.0 --port $PORT`
   - **Instance Type:** Free
4. Add Environment Variable on Render:
   - `YTDLP_API_KEY` = any secret string (match the same value in Hostinger)
5. After deploy, copy your Render URL (e.g. `https://reelsnap-ytdlp-api.onrender.com`) and add it to Hostinger Environment Variables:
   - `YTDLP_API_URL` = `https://reelsnap-ytdlp-api.onrender.com`
   - `YTDLP_API_KEY` = same secret string
