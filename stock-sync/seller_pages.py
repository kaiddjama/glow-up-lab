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
        p.wait_for_timeout(4000)
        link = p.locator("#sellerProfileTriggerId").first
        if link.count():
            href = link.get_attribute("href")
            with p.expect_navigation(wait_until="domcontentloaded", timeout=30000):
                link.evaluate("e => e.click()")
            p.wait_for_timeout(3000)
            h = p.content()
            print("T", sid, "jsclick", len(h), "% positive" in h, p.url[:160], flush=True)
            if "% positive" not in h:
                p.wait_for_timeout(8000)
                r = p.reload(wait_until="domcontentloaded")
                p.wait_for_timeout(3000)
                h = p.content()
                print("T", sid, "reload", r.status if r else None, len(h), "% positive" in h, flush=True)
        else:
            print("T", sid, "nolink", flush=True)
    except Exception as e:
        print("T", sid, "ERR", str(e)[:200], flush=True)
    a.READER.page.wait_for_timeout(5000)
