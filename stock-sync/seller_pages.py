#!/usr/bin/env python3
"""Temporary test: open a seller profile by clicking its name on a product page."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402

os.makedirs(sys.argv[1], exist_ok=True)
a.start_browser()
for pair in sys.argv[2:]:
    sid, asin = pair.split(":")
    try:
        a.fetch(asin)
        p = a.READER.page
        p.wait_for_timeout(3000)
        link = p.locator("#sellerProfileTriggerId").first
        print("T", sid, "link", link.count(), flush=True)
        with p.expect_navigation(wait_until="domcontentloaded"):
            link.click()
        p.wait_for_timeout(3000)
        h = p.content()
        print("T", sid, "click", len(h), "% positive" in h, p.url[:150], flush=True)
    except Exception as e:
        print("T", sid, "ERR", str(e)[:200], flush=True)
    p = a.READER.page
    try:
        r = p.goto(f"https://www.amazon.ae/gp/aag/main?seller={sid}", wait_until="domcontentloaded")
        p.wait_for_timeout(3000)
        h = p.content()
        print("T", sid, "aag", r.status if r else None, len(h), "% positive" in h, flush=True)
    except Exception as e:
        print("T", sid, "ERR", str(e)[:200], flush=True)
    p.wait_for_timeout(4000)
