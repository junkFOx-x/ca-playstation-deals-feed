# SlideHome Deals

Lightweight public feed repo that fetches live **PlayStation Store Canada (`en-ca`, CAD)** discounted games every 6 hours and publishes them as clean JSON at `data/ps_deals_ca.json`.

## Setup (3 steps)

1. **Create & upload**
   - Create a **public** GitHub repository (for example `SlideHome-Deals`).
   - Upload the files from this zip, keeping the exact folder structure:
     - `.github/workflows/ps_deals_feed.yml`
     - `scripts/fetch_ps_deals.py`
     - `data/ps_deals_ca.json`
     - `README.md`
2. **Run the workflow once**
   - Open the **Actions** tab → **PlayStation Deals Feed** → **Run workflow**.
   - It installs headless Chromium via Playwright, scrapes live PS Store CA deals (with Deku Deals / PlatPrices / GG.deals fallbacks), and commits `data/ps_deals_ca.json` only when at least 1 valid deal is found and the file changed.
   - After that, it refreshes automatically every 6 hours (`cron: '0 */6 * * *'`).
3. **Copy your public JSON URL**
   - Use this raw URL in SlideHome:
     ```
     https://raw.githubusercontent.com/<username>/<repo>/main/data/ps_deals_ca.json
     ```
