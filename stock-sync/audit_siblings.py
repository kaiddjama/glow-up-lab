#!/usr/bin/env python3
"""Read-only (21 Dec 2026): reads the Amazon.ae page of every sibling (colour / scent / flavour) that a shop product lacks
(stock-sync/siblings.json: [{asin, handle}]): title, price, seller, delay, variation name, main photo. Changes nothing anywhere.
Usage: python3 -I audit_siblings.py SHARD NSHARDS outdir"""
import datetime as dt
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402


def main():
    shard, n, outdir = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    items = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "siblings.json")))
    mine = [s for i, s in enumerate(items) if i % n == shard]
    os.makedirs(outdir, exist_ok=True)
    out = open(os.path.join(outdir, f"sib-{shard}.jsonl"), "w", encoding="utf-8")
    delay = float(os.environ.get("DELAY", "4"))
    a.start_browser()
    print(f"shard {shard}/{n}: {len(mine)} pages", flush=True)
    for i, s in enumerate(mine, 1):
        asin = s["asin"]
        try:
            html = a.fetch(asin)
            today = dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).date()
            pg = a.parse(html, today, asin)
            m = re.search(r'"hiRes"\s*:\s*"(https[^"]+)"', html) or re.search(r'data-old-hires="(https[^"]+)"', html)
            rec = {"asin": asin, "handle": s["handle"], "title": pg.get("title"), "variation": pg.get("variation"),
                   "aed": pg.get("aed"), "inStock": pg.get("inStock"), "days": pg.get("sourceDays"), "seller": pg.get("seller"),
                   "amazonShips": pg.get("amazonShips"), "left": pg.get("stockLeft"), "pageAsin": pg.get("asin"),
                   "redirect": pg.get("redirect"), "gone": pg.get("gone", False), "error": pg.get("error"),
                   "img": m.group(1) if m else None}
        except Exception as e:  # noqa: BLE001
            rec = {"asin": asin, "handle": s["handle"], "error": f"{type(e).__name__}: {e}"[:100]}
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        if i % 20 == 0:
            print(f"[{i}/{len(mine)}]", flush=True)
        time.sleep(delay + random.uniform(0, delay / 2))
    out.close()


if __name__ == "__main__":
    main()
