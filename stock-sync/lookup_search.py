#!/usr/bin/env python3
"""Read-only: Amazon.ae search (Dubai address) for TERMS, then for ASINS prints title, price and the size variations.
Usage: TERMS="a,b" ASINS="X Y" python3 -I lookup_search.py"""
import json, os, re, sys, urllib.parse, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402

JS = """() => [...document.querySelectorAll('div[data-component-type="s-search-result"]')].map(d => ({
  asin: d.getAttribute('data-asin'), title: (d.querySelector('h2') || {}).innerText || '',
  price: ((d.querySelector('.a-price .a-offscreen') || {}).textContent || ''),
  sponsored: /Sponsored/i.test(d.innerText.slice(0, 200))}))"""
a.start_browser()
p = a.READER.page
for term in [t.strip() for t in os.environ.get("TERMS", "").split(",") if t.strip()]:
    p.goto("https://www.amazon.ae/s?" + urllib.parse.urlencode({"k": term, "language": "en_AE"}), wait_until="domcontentloaded")
    a.READER._clear_gate()
    try:
        p.wait_for_selector('div[data-component-type="s-search-result"]', timeout=15000)
    except Exception:
        pass
    p.wait_for_timeout(1200)
    for r in p.evaluate(JS):
        if r["asin"]:
            print("ROW", json.dumps({"q": term, **r}, ensure_ascii=False), flush=True)
    time.sleep(5)
for asin in os.environ.get("ASINS", "").split():
    html = a.fetch(asin)
    m = re.search(r'"dimensionValuesDisplayData"\s*:\s*(\{.*?\})\s*,\s*"', html, re.S)
    t = re.search(r'id="productTitle"[^>]*>\s*(.*?)\s*<', html, re.S)
    print("PAGE", asin, json.dumps({"title": t.group(1) if t else None, "dims": m.group(1)[:3000] if m else None,
          "twister": re.findall(r'"variationValues"\s*:\s*(\{.*?\})', html, re.S)[:1]}, ensure_ascii=False), flush=True)
    try:
        pg = a.read_page(asin)
        print("READ", asin, json.dumps({k: v for k, v in pg.items() if k not in ("html", "listOffers")}, ensure_ascii=False, default=str)[:2500], flush=True)
        print("IMG", asin, json.dumps(list(dict.fromkeys(re.findall(r'"hiRes":"(https[^"]+)"', html)))[:8]), flush=True)
    except Exception as e:  # noqa: BLE001
        print("READERR", asin, e, flush=True)
    time.sleep(6)
