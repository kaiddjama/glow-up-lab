#!/usr/bin/env python3
"""Read-only (21 Dec 2026): one Amazon.ae page per product (the seed in family-seeds.json) and the whole family of
variations it belongs to (ASIN -> option name), to compare with the variants of the shop. Changes nothing anywhere.
Usage: python3 -I audit_families.py SHARD NSHARDS outdir"""
import datetime as dt
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402
import families  # noqa: E402


def main():
    shard, n, outdir = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    seeds = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "family-seeds.json")))
    mine = [s for i, s in enumerate(seeds) if i % n == shard]
    os.makedirs(outdir, exist_ok=True)
    out = open(os.path.join(outdir, f"fam-{shard}.jsonl"), "w", encoding="utf-8")
    delay = float(os.environ.get("DELAY", "6"))
    a.start_browser()
    print(f"shard {shard}/{n}: {len(mine)} products", flush=True)
    for i, s in enumerate(mine, 1):
        asin = s["seed"]
        try:
            html = a.fetch(asin)
            today = dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).date()
            pg = a.parse(html, today, asin)
            rec = families.facts(html, asin)
            rec.update({"handle": s["handle"], "title": pg.get("title"), "shade": pg.get("variation"), "pageAsin": pg.get("asin"),
                        "error": pg.get("error"), "gone": pg.get("gone", False), "redirect": pg.get("redirect"),
                        "seller": pg.get("seller"), "amazonShips": pg.get("amazonShips")})
            rec.pop("images", None)
        except Exception as e:  # noqa: BLE001
            rec = {"handle": s["handle"], "seed": asin, "error": f"{type(e).__name__}: {e}"[:100]}
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        if i % 20 == 0:
            print(f"[{i}/{len(mine)}]", flush=True)
        time.sleep(delay + random.uniform(0, delay / 2))
    out.close()


if __name__ == "__main__":
    main()
