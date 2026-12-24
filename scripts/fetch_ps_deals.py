#!/usr/bin/env python3
"""Fetch PS Store Canada (CAD) deals into data/ps_deals_ca.json."""
import argparse, datetime as dt, json, re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

PS_URL = "https://store.playstation.com/en-ca/pages/deals"
DEKU_URL = "https://www.dekudeals.com/hottest?filter[platform]=ps5"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
PRICE_RE = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")
PCT_RE = re.compile(r"-?\s*(\d{1,2})\s*%")

def cad(v):
    m = PRICE_RE.search(str(v or ""))
    return f"CAD ${float(m.group(1)):.2f}" if m else ""

def clean(raw, limit):
    seen, out = set(), []
    for d in raw:
        t, u, p = d["t"].strip(), d["u"].strip(), cad(d["p"])
        if not t or not u or not p or u in seen: continue
        seen.add(u)
        o, m = cad(d.get("o")), PCT_RE.search(str(d.get("d") or ""))
        disc = int(m.group(1)) if m else 0
        if disc <= 0 and o:
            pv, ov = float(p[5:]), float(o[5:])
            disc = round((1 - pv / ov) * 100) if ov > pv > 0 else 0
        if disc <= 0: continue
        out.append({"title": t, "discountPercent": disc, "priceFormatted": p,
                    "originalPriceFormatted": o or p, "imageUrl": d.get("i", "").strip(), "url": u})
        if len(out) >= limit: break
    return out

JS_PS = r"""() => {
  const out=[], seen=new Set();
  document.querySelectorAll('a[href*="/en-ca/product/"],a[href*="/en-ca/concept/"]').forEach(a=>{
    const u=a.href.split('?')[0]; if(!u||seen.has(u)) return;
    const c=a.closest('li,article,[data-qa*="product"],[class*="tile"]')||a.parentElement;
    const x=(c&&c.innerText)||''; if(!x.includes('$')||!x.includes('%')) return;
    const pr=x.match(/\$\s*\d+(?:\.\d{1,2})?/g)||[], im=c.querySelector('img');
    const el=c.querySelector('[data-qa*="product-name"],[class*="title"],span[dir="auto"],h2,h3');
    const t=((el&&el.innerText)||a.getAttribute('aria-label')||'').split('\n')[0].trim();
    if(t&&pr.length){seen.add(u);out.push({t,u,i:im?(im.currentSrc||im.src||''):'',p:pr[0],o:pr[1]||'',d:(x.match(/-?\s*\d{1,2}\s*%/)||[''])[0]});}
  }); return out;
}"""

JS_DEKU = r"""() => [...document.querySelectorAll('div.col,div.cell,article')].flatMap(c=>{
  const a=c.querySelector('a[href*="/items/"]'); if(!a) return [];
  const x=c.innerText||'', pr=x.match(/\$\s*\d+(?:\.\d{1,2})?/g)||[];
  const im=c.querySelector('img'), el=c.querySelector('h6,.name,strong');
  const t=((el&&el.innerText)||a.title||a.innerText||'').split('\n')[0].trim();
  return t&&pr.length?[{t,u:a.href,i:im?(im.currentSrc||im.dataset.src||im.src||''):'',p:pr.at(-1),o:pr.length>1?pr[0]:'',d:(x.match(/-?\s*\d{1,2}\s*%/)||[''])[0]}]:[];
})"""

def scrape(page, url, js, ms, scroll=False):
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(ms)
    if scroll:
        for _ in range(4):
            page.mouse.wheel(0, 1400)
            page.wait_for_timeout(600)
    return page.evaluate(js)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="data/ps_deals_ca.json")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()
    deals, src = [], ""
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_context(user_agent=UA, locale="en-CA", viewport={"width": 1440, "height": 900}).new_page()
        for url, js, label, ms, sc in ((PS_URL, JS_PS, "PlayStation Store Canada", 4500, True), (DEKU_URL, JS_DEKU, "Deku Deals (PS5)", 3500, False)):
            try:
                deals = clean(scrape(page, url, js, ms, sc), args.limit)
                if deals: src = label; break
            except Exception as e:
                print(f"{label} failed: {e}", file=sys.stderr)
        b.close()
    if not deals:
        print("No deals found; keeping existing file.", file=sys.stderr); return
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {"updatedAt": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(), "source": src, "currency": "CAD", "deals": deals}
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {len(deals)} deals from {src} to {out}")

if __name__ == "__main__":
    main()
