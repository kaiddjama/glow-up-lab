#!/usr/bin/env python3
"""Temporary test: which way of opening an Amazon.ae seller profile does not give the error page."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402

os.makedirs(sys.argv[1], exist_ok=True)
a.start_browser()
p = a.READER.page
VARIANTS = {"A_plain": "https://www.amazon.ae/sp?seller={s}",
            "B_ref": "https://www.amazon.ae/sp?ie=UTF8&seller={s}&ref_=dp_merchant_link",
            "C_en": "https://www.amazon.ae/-/en/sp?seller={s}",
            "D_orig": "https://www.amazon.ae/sp?seller={s}&language=en_AE"}
for sid in sys.argv[2:]:
    for k, u in VARIANTS.items():
        try:
            r = p.goto(u.format(s=sid), wait_until="domcontentloaded")
            p.wait_for_timeout(3000)
            h = p.content()
            print("T", sid, k, r.status if r else None, len(h), "% positive" in h, flush=True)
        except Exception as e:
            print("T", sid, k, str(e)[:80], flush=True)
        p.wait_for_timeout(3000)
