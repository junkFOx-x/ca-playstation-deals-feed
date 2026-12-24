#!/usr/bin/env python3
"""Fetch live PlayStation Store Canada (en-ca, CAD) discounted deals into JSON.

Primary source uses Playwright headless Chromium so Next.js/client-rendered
product cards load completely. Falls back to Deku Deals and PlatPrices/GG.deals
if PlayStation Store blocks or yields fewer than 1 deal.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin

try:
    import requests
except ImportError:
    requests = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

PS_STORE_DEALS_URL = "https://store.playstation.com/en-ca/pages/deals"
PS_STORE_CATEGORY_URL = "https://store.playstation.com/en-ca/category/3f772501-f6f8-49b7-abac-874a88ca4897/1"
DEKU_PS5_HOTTEST_URL = "https://www.dekudeals.com/hottest?filter[platform]=ps5"
DEKU_PS_STORE_URL = "https://www.dekudeals.com/games?filter[store]=playstation"
PLATPRICES_CA_URL = "https://platprices.com/en-ca/search.php?psn=&sort=discount&page=1"
GG_DEALS_CA_URL = "https://gg.deals/deals/?platform=128&store=16"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

PRICE_RE = re.compile(r"(?:CA\$|CAD\s*\$?|\$)\s*(\d+(?:[.,]\d{2})?)", re.IGNORECASE)
DISCOUNT_RE = re.compile(r"-\s*(\d{1,2})\s*%")

IGNORED_TITLES = {
    "add to wishlist",
    "add to collection",
    "deals",
    "all deals",
    "browse",
    "view all",
    "show more",
    "playstation",
    "playstation store",
    "ps store",
    "ps5",
    "ps4",
    "filters",
    "sort",
}


def format_cad(raw: str | float | int | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (int, float)):
        return f"CAD ${raw:.2f}"
    text = str(raw).strip()
    if not text or text.lower() == "null":
        return ""
    m = PRICE_RE.search(text)
    if not m:
        return ""
    val = float(m.group(1).replace(",", "."))
    return f"CAD ${val:.2f}"


def parse_discount(text: str | None) -> int:
    if not text:
        return 0
    m = DISCOUNT_RE.search(text)
    if not m:
        return 0
    pct = int(m.group(1))
    return pct if 1 <= pct <= 99 else 0


def build_ps_search_url(title: str) -> str:
    return f"https://store.playstation.com/en-ca/search/{quote(title)}"


def normalize_deal(
    title: str,
    discount_percent: int,
    price_formatted: str,
    original_price_formatted: str,
    image_url: str,
    url: str,
) -> dict[str, Any] | None:
    clean_title = re.sub(r"\s+", " ", title or "").strip()
    if len(clean_title) < 2 or clean_title.lower() in IGNORED_TITLES:
        return None
    if not price_formatted:
        return None
    clean_img = (image_url or "").strip()
    if clean_img.startswith("//"):
        clean_img = "https:" + clean_img
    if not clean_img.startswith("http"):
        clean_img = ""
    clean_url = (url or "").strip() or build_ps_search_url(clean_title)
    if not clean_url.startswith("http"):
        clean_url = build_ps_search_url(clean_title)
    return {
        "title": clean_title,
        "discountPercent": max(0, min(99, int(discount_percent or 0))),
        "priceFormatted": price_formatted,
        "originalPriceFormatted": original_price_formatted or "",
        "imageUrl": clean_img,
        "url": clean_url,
    }


def fetch_with_playwright(limit: int) -> list[dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright not installed; skipping rendered browser fetch.", file=sys.stderr)
        return []

    deals: list[dict[str, Any]] = []
    seen: set[str] = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=USER_AGENT,
            locale="en-CA",
            viewport={"width": 1440, "height": 900},
            extra_http_headers={"Accept-Language": "en-CA,en-US;q=0.9,en;q=0.8"},
        )
        page = context.new_page()

        for target_url in (PS_STORE_CATEGORY_URL, PS_STORE_DEALS_URL):
            if len(deals) >= limit:
                break
            try:
                print(f"[Playwright] Loading {target_url}")
                page.goto(target_url, wait_until="networkidle", timeout=45000)
                page.wait_for_timeout(3000)
                # Trigger lazy-loaded cover artwork and product rows.
                page.evaluate("window.scrollTo(0, 1200)")
                page.wait_for_timeout(1500)

                extracted = page.evaluate(
                    """() => {
                        const out = [];
                        const links = Array.from(document.querySelectorAll('a[href*="/en-ca/product/"], a[href*="/en-ca/concept/"]'));
                        for (const a of links) {
                            const href = a.href || a.getAttribute('href') || '';
                            const container = a.closest('li, article, [data-qa*="grid-tile"], [class*="tile"]') || a.parentElement || a;
                            const text = (container.innerText || a.innerText || '').trim();
                            const img = container.querySelector('img') || a.querySelector('img');
                            let imgUrl = '';
                            if (img) {
                                imgUrl = img.currentSrc || img.getAttribute('src') || img.getAttribute('data-src') || '';
                            }
                            if (!imgUrl) {
                                const srcsetImg = container.querySelector('img[srcset]');
                                if (srcsetImg) {
                                    imgUrl = (srcsetImg.getAttribute('srcset') || '').split(',')[0].trim().split(' ')[0];
                                }
                            }
                            const titleEl = container.querySelector('[data-qa*="product-name"], [class*="psw-t-body"], h2, h3, h4');
                            const title = ((titleEl && titleEl.innerText) || (img && img.getAttribute('alt')) || '').trim();
                            if (title && text) {
                                out.push({ title, text, imgUrl, url: href });
                            }
                        }
                        return out;
                    }"""
                )

                for row in extracted:
                    if len(deals) >= limit:
                        break
                    title = str(row.get("title", "")).strip()
                    key = title.lower()
                    if not key or key in seen:
                        continue
                    text = str(row.get("text", ""))
                    disc = parse_discount(text)
                    prices = [float(m.replace(",", ".")) for m in PRICE_RE.findall(text)]
                    if not prices:
                        continue
                    sale_price = min(prices)
                    orig_price = max(prices) if len(prices) > 1 and max(prices) > sale_price else None
                    if disc <= 0 and orig_price and orig_price > sale_price:
                        disc = round((1.0 - (sale_price / orig_price)) * 100)
                    deal = normalize_deal(
                        title=title,
                        discount_percent=disc,
                        price_formatted=format_cad(sale_price),
                        original_price_formatted=format_cad(orig_price) if orig_price else "",
                        image_url=str(row.get("imgUrl", "")),
                        url=str(row.get("url", "")),
                    )
                    if deal and (deal["discountPercent"] > 0 or orig_price):
                        seen.add(key)
                        deals.append(deal)
                print(f"[Playwright] Total valid deals so far: {len(deals)}")
            except Exception as exc:
                print(f"[Playwright] Error on {target_url}: {exc}", file=sys.stderr)

        browser.close()

    return deals[:limit]


def parse_deku_html(html: str, base_url: str, limit: int) -> list[dict[str, Any]]:
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html, "html.parser")
    deals: list[dict[str, Any]] = []
    seen: set[str] = set()

    for link in soup.select('a[href*="/items/"], a[href*="/games/"]'):
        if len(deals) >= limit:
            break
        card = link.find_parent(class_=re.compile(r"\b(?:col|cell|card)\b")) or link.parent
        if card is None:
            continue
        text = card.get_text(" ", strip=True)
        disc = parse_discount(text)

        title_el = card.select_one(".name, h6, h5, h4, h3")
        img_el = card.select_one("img")
        title = ""
        if title_el:
            title = title_el.get_text(" ", strip=True)
        if not title and img_el:
            title = (img_el.get("alt") or "").strip()
        if not title:
            continue
        key = title.lower()
        if key in seen:
            continue

        img_url = ""
        if img_el:
            img_url = (
                img_el.get("data-src")
                or img_el.get("data-lazy-src")
                or img_el.get("src")
                or ""
            ).strip()
            if img_url.startswith("/"):
                img_url = urljoin(base_url, img_url)

        prices = [float(m.replace(",", ".")) for m in PRICE_RE.findall(text)]
        if not prices:
            continue
        sale_price = min(prices)
        orig_price = max(prices) if len(prices) > 1 and max(prices) > sale_price else None
        if disc <= 0 and orig_price and orig_price > sale_price:
            disc = round((1.0 - (sale_price / orig_price)) * 100)

        ps_link = card.select_one('a[href*="store.playstation.com"]')
        target_url = ps_link.get("href") if ps_link else build_ps_search_url(title)

        deal = normalize_deal(
            title=title,
            discount_percent=disc,
            price_formatted=format_cad(sale_price),
            original_price_formatted=format_cad(orig_price) if orig_price else "",
            image_url=img_url,
            url=target_url,
        )
        if deal and deal["discountPercent"] > 0:
            seen.add(key)
            deals.append(deal)

    return deals[:limit]


def parse_generic_deal_html(html: str, base_url: str, limit: int) -> list[dict[str, Any]]:
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html, "html.parser")
    deals: list[dict[str, Any]] = []
    seen: set[str] = set()

    for card in soup.select("article, .game-item, .deal-item, .card, tr"):
        if len(deals) >= limit:
            break
        text = card.get_text(" ", strip=True)
        disc = parse_discount(text)
        prices = [float(m.replace(",", ".")) for m in PRICE_RE.findall(text)]
        if disc <= 0 or not prices:
            continue
        title_el = card.select_one("h2, h3, h4, h5, .title, .name, a.title")
        img_el = card.select_one("img")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title and img_el:
            title = (img_el.get("alt") or "").strip()
        if not title:
            continue
        key = title.lower()
        if key in seen:
            continue
        img_url = ""
        if img_el:
            img_url = (img_el.get("data-src") or img_el.get("src") or "").strip()
            if img_url.startswith("/"):
                img_url = urljoin(base_url, img_url)
        sale_price = min(prices)
        orig_price = max(prices) if len(prices) > 1 and max(prices) > sale_price else None
        ps_link = card.select_one('a[href*="store.playstation.com"]')
        target_url = ps_link.get("href") if ps_link else build_ps_search_url(title)
        deal = normalize_deal(
            title=title,
            discount_percent=disc,
            price_formatted=format_cad(sale_price),
            original_price_formatted=format_cad(orig_price) if orig_price else "",
            image_url=img_url,
            url=target_url,
        )
        if deal:
            seen.add(key)
            deals.append(deal)
    return deals[:limit]


def fetch_http_fallbacks(limit: int) -> tuple[list[dict[str, Any]], str]:
    if requests is None:
        return [], "none"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-CA,en-US;q=0.9,en;q=0.8",
    }
    sources = [
        ("dekudeals_ps5", DEKU_PS5_HOTTEST_URL, {"country": "ca", "currency": "CAD"}, parse_deku_html),
        ("dekudeals_ps", DEKU_PS_STORE_URL, {"country": "ca", "currency": "CAD"}, parse_deku_html),
        ("platprices_ca", PLATPRICES_CA_URL, {}, parse_generic_deal_html),
        ("gg_deals_ca", GG_DEALS_CA_URL, {}, parse_generic_deal_html),
    ]
    for source_name, url, cookies, parser in sources:
        try:
            print(f"[HTTP] Fetching {source_name}: {url}")
            resp = requests.get(url, headers=headers, cookies=cookies, timeout=20)
            if resp.status_code != 200 or not resp.text:
                print(f"[HTTP] {source_name} returned HTTP {resp.status_code}")
                continue
            deals = parser(resp.text, url, limit)
            print(f"[HTTP] {source_name} parsed {len(deals)} deals")
            if deals:
                return deals, source_name
        except Exception as exc:
            print(f"[HTTP] Error on {source_name}: {exc}", file=sys.stderr)
    return [], "none"


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch live PlayStation Store Canada deals JSON.")
    parser.add_argument("--output", default="data/ps_deals_ca.json", help="Output JSON file path.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum deals to write.")
    args = parser.parse_args()

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    source = "playstation_store_ca"
    deals = fetch_with_playwright(args.limit)

    if not deals:
        deals, fallback_source = fetch_http_fallbacks(args.limit)
        if deals:
            source = fallback_source

    if not deals:
        print("No valid deals retrieved from any source; preserving existing JSON file.", file=sys.stderr)
        return 0

    payload = {
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "currency": "CAD",
        "deals": deals[: args.limit],
    }

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(payload['deals'])} deals from {source} to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
