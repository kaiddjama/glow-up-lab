#!/usr/bin/env python3
"""Read-only audit (21 Dec 2026): for ASINs whose featured offer is too slow (reason delai:4+ / delai:3), read the page AND
the list of all the offers, and say whether the list holds LIST_MIN_OFFERS offers that the delivery rule accepts.
Usage: python3 -I audit_slow_offers.py outfile.jsonl ASIN...   Changes nothing anywhere (no Shopify access)."""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_page  # noqa: E402
import amazon_sync as a  # noqa: E402


def short(o):
    return {k: o.get(k) for k in ("aed", "inStock", "seller", "amazonShips", "stockLeft", "sourceDays", "promises")}


def main():
    os.makedirs(os.path.dirname(sys.argv[1]) or ".", exist_ok=True)
    out = open(sys.argv[1], "w", encoding="utf-8")
    a.start_browser()
    for asin in sys.argv[2:]:
        rec = {"asin": asin}
        try:
            page = a.parse(a.fetch(asin), a.dubai_today(), asin)
            if page.get("error") == "location":
                a.READER.set_location()
                page = a.parse(a.fetch(asin), a.dubai_today(), asin)
            rec.update(error=page.get("error"), gone=page.get("gone"), redirect=page.get("redirect"), featured=short(page),
                       noFeatured=page.get("noFeatured"), amazonNow=page.get("amazonNow"),
                       offers=[short(o) for o in (page.get("offers") or [])])
            if not page.get("error") and not page.get("gone") and not page.get("redirect"):
                page["hour"] = a.dubai_now().hour
                time.sleep(random.uniform(2, 4))
                lst = amazon_page.parse_offer_list(a.fetch_offers(asin), a.dubai_today(), asin)
                rec["list"] = None if lst is None else [short(o) for o in lst]
                if lst is not None:
                    chosen = a.from_list({**page, "listOffers": lst}, a.MAX_DAYS, False)
                    rec["fromList"] = None if not chosen else {"aed": chosen["aed"], "days": chosen["sourceDays"], "n": chosen["fromList"]}
                rec["strictSellable"] = a.offer_for(a.choose_offer(page, None, False), False)[1]
        except Exception as e:  # noqa: BLE001
            rec["error"] = f"{type(e).__name__}: {e}"[:120]
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        print(asin, rec.get("error"), rec.get("fromList"), flush=True)
        time.sleep(6 + random.uniform(0, 3))
    out.close()


if __name__ == "__main__":
    main()
