#!/usr/bin/env python3
"""Read-only: for each ASIN of stock-sync/img-list.txt (shard i % N) reads the Amazon.ae page (Dubai address) and writes
the full title, the shade label, the main photo URLs (hiRes) of that very ASIN and the feature bullets.
Usage: python3 -I images.py SHARD NSHARDS outdir      Changes nothing anywhere."""
import datetime as dt
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402


def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t or "")).strip()


def main():
    shard, n, outdir = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    asins = [x.strip() for x in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "img-list.txt")) if x.strip()]
    mine = [x for i, x in enumerate(asins) if i % n == shard]
    if not mine:
        return
    os.makedirs(outdir, exist_ok=True)
    out = open(os.path.join(outdir, f"img-{shard}.jsonl"), "w", encoding="utf-8")
    delay = float(os.environ.get("DELAY", "6"))
    a.start_browser()
    for i, asin in enumerate(mine, 1):
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).date()
        rec = {"asin": asin}
        try:
            html = a.fetch(asin)
            pg = a.choose_offer(a.parse(html, today, asin))
            i0 = html.find("'colorImages'")
            seg = html[i0:i0 + 30000] if i0 >= 0 else html
            imgs = list(dict.fromkeys(re.findall(r'"hiRes":"(https:[^"]+)"', seg)))
            if not imgs:
                imgs = list(dict.fromkeys(re.findall(r'data-old-hires="(https:[^"]+)"', html)))
            m = re.search(r'id="productTitle"[^>]*>(.*?)</span>', html, re.S)
            bl = re.search(r'id="feature-bullets"(.*?)</ul>', html, re.S)
            bullets = [clean(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", bl.group(1), re.S)] if bl else []
            rec.update({"title": clean(m.group(1)) if m else pg.get("title"), "shade": pg.get("variation"),
                        "pageAsin": pg.get("asin"), "images": [u for u in imgs if u][:4], "bullets": [b for b in bullets if b][:6],
                        "aed": pg.get("aed"), "days": pg.get("sourceDays"), "seller": pg.get("seller"), "inStock": pg.get("inStock"),
                        "stockLeft": pg.get("stockLeft")})
            f = re.search(r'"dimensionValuesDisplayData"\s*:\s*(\{[^}]*\})', html)
            sid = re.search(r'seller=([A-Z0-9]{10,16})', html)
            n = re.search(r'id="acrCustomerReviewText"[^>]*>\s*\(?([\d,.KkMm]+)', html)
            by = re.search(r'id="bylineInfo"[^>]*>(.*?)</a>', html, re.S)
            rec.update({"family": json.loads(f.group(1)) if f else None, "sellerId": sid and sid.group(1),
                        "ratings": n and n.group(1), "byline": by and clean(by.group(1))})
        except Exception as e:  # noqa: BLE001
            rec["error"] = f"{type(e).__name__}: {e}"[:100]
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        if i % 10 == 0:
            print(f"[{i}/{len(mine)}]", flush=True)
        time.sleep(delay + random.uniform(0, delay / 2))
    out.close()


if __name__ == "__main__":
    main()
