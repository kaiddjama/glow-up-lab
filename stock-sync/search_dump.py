#!/usr/bin/env python3
"""Read-only (21 Dec 2026): Amazon.ae search results (Dubai address) for each line of search-terms.txt, with the "+N colours /
sizes / options" mark of each result. Usage: python3 -I search_dump.py outfile.jsonl [terms-file]. Changes nothing anywhere."""
import json
import os
import random
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402

JS = """() => [...document.querySelectorAll('div[data-component-type="s-search-result"]')].map(d => ({
  asin: d.getAttribute('data-asin'),
  title: (d.querySelector('h2') || {}).getAttribute('aria-label') || (d.querySelector('h2') || {}).innerText || '',
  text: d.innerText.replace(/\\s+/g, ' ').slice(0, 260),
  price: ((d.querySelector('.a-price .a-offscreen') || {}).textContent || ''),
  sponsored: /Sponsored/i.test(d.innerText.slice(0, 200)),
  more: (d.innerText.match(/\\+\\s*\\d+\\s*(colou?rs?|sizes?|options?|styles?|flavou?rs?|scents?)/i) || [''])[0],
  swatches: d.querySelectorAll('[class*="swatch"], .s-color-swatch, [data-csa-c-type="swatch"]').length
}))"""


def main():
    os.makedirs(os.path.dirname(sys.argv[1]) or ".", exist_ok=True)
    terms_file = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "search-terms.txt")
    terms = [x.strip() for x in open(terms_file, encoding="utf-8") if x.strip()]
    a.start_browser()
    p = a.READER.page
    out = open(sys.argv[1], "w", encoding="utf-8")
    for i, q in enumerate(terms, 1):
        for pg in (1, 2):
            url = "https://www.amazon.ae/s?" + urllib.parse.urlencode({"k": q, "language": "en_AE", "page": pg})
            try:
                p.goto(url, wait_until="domcontentloaded")
                a.READER._clear_gate()
                try:
                    p.wait_for_selector('div[data-component-type="s-search-result"]', timeout=15000)
                except Exception:
                    pass
                p.wait_for_timeout(1200)
                res = p.evaluate(JS)
            except Exception as e:  # noqa: BLE001
                print("ERR", q, pg, f"{type(e).__name__}: {e}"[:120], flush=True)
                res = []
            for r in res:
                if r["asin"]:
                    out.write(json.dumps({"q": q, "page": pg, **r}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[{i}/{len(terms)}] {q!r} page {pg}: {len(res)} results", flush=True)
            time.sleep(5 + random.uniform(0, 3))
    out.close()


if __name__ == "__main__":
    main()
