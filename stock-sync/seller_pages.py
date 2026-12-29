#!/usr/bin/env python3
"""Read-only: reads the Amazon.ae profile page of each seller id (rating, number of ratings, business name and address)
and prints one "SELLER {json}" line per seller in the log. Used by the authenticity check. Usage: python3 -I seller_pages.py outdir SELLER_ID..."""
import gzip
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402


def text_of(html):
    t = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", html)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


os.makedirs(sys.argv[1], exist_ok=True)
a.start_browser()
for sid in sys.argv[2:]:
    out = {"seller_id": sid}
    try:
        p = a.READER.page
        p.goto(f"https://www.amazon.ae/sp?seller={sid}&language=en_AE", wait_until="domcontentloaded")
        p.wait_for_timeout(int(random.uniform(2500, 4000)))
        html = p.content()
        with gzip.open(os.path.join(sys.argv[1], f"seller-{sid}.html.gz"), "wt", encoding="utf-8") as f:
            f.write(html)
        t = text_of(html)
        out["name"] = (re.search(r"(?:Seller|Sold) (?:Name )?[:\-]?\s*([^|]{3,60}?)\s+(?:Just Launched|\d+(?:\.\d)? out of 5|Seller Rating)", t) or [None, None])[1]
        out["business_name"] = (re.search(r"Business Name:\s*(.{3,80}?)\s+(?:Business Address|Trade Register|VAT|Phone|Customer)", t) or [None, None])[1]
        out["business_address"] = (re.search(r"Business Address:\s*(.{3,160}?)\s+(?:Customer Service|Trade Register|VAT|Phone|Detailed)", t) or [None, None])[1]
        out["pct"] = re.findall(r"(\d{1,3})\s*%\s*positive", t, re.I)[:3]
        out["ratings"] = re.findall(r"\(?([\d,]+)\s+ratings?\)?", t, re.I)[:3]
        out["stars"] = re.findall(r"(\d(?:\.\d)?) out of 5", t)[:2]
        out["just_launched"] = "Just Launched" in t
        out["text_head"] = t[:700]
        if "captcha" in t.lower()[:400]:
            out["captcha"] = True
    except Exception as e:
        out["error"] = str(e)[:120]
    print("SELLER " + json.dumps(out, ensure_ascii=False), flush=True)
    time.sleep(5 + random.uniform(0, 3))
