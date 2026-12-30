#!/usr/bin/env python3
"""Authenticity check, offline part (reads nothing from the network, writes nothing to the shop).

Inputs: folders holding the files the browser-probe workflow saved in its artifacts
  - mode=dump    -> <ASIN>.html.gz   (product pages)
  - mode=sellers -> seller-<ID>.html.gz (seller profile pages: stars, % positive, business name, latest feedback)
Usage:
  python3 -I authenticity_report.py ids  PAGES_DIR...            # prints the seller ids to read (mode=sellers)
  python3 -I authenticity_report.py check PAGES_DIR... -- SELLERS_DIR...   # prints the verdict of every ASIN, JSON on stdout

Verdicts (reversible: the shop hides with the tag bloque:<asin> + variant Epuisé, never deletes):
  HIDE   seller feedback < 50 % positive AND a recent feedback talks about a fake / expired / different item,
         or 2 or more such feedbacks, or a third-party offer on a product with 2 ratings or fewer.
         A wrong-item or late delivery complaint is NOT an authenticity signal (only fake / expired / used / old version words count)
  WATCH  seller feedback < 50 % positive (no fake mention), or 1 such feedback, or < 70 % positive: the owner decides
  OK     sold by Amazon.ae, or a seller that passes the above
Only 5 or 6 latest seller feedbacks are visible to a guest, so this is a signal, never a proof."""
import glob
import gzip
import html as H
import json
import re
import sys

FAKE = re.compile(r"fake|counterfeit|not original|not authentic|not genuine|knock[- ]?off|imitation|scam|tamper|expired|"
                  r"used before|already used|watered|diluted|discontinued version|old version|not real|replica|"
                  r"مقلد|مزيف|غير اصلي|غير أصلي|تقليد|مغشوش", re.I)

# Sellers that are the brand's own store, checked on the brand's official site: never hidden on buyer feedback alone.
BRAND_SELLERS = {"A2H6Y1SVE56G9E": "VT Cosmetics UAE, linked as the official UAE store on globalvt-cosmetics.com (29 Dec 2026)"}


def text_of(h):
    t = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", h)
    t = re.sub(r"<[^>]+>", " ", t)
    return H.unescape(re.sub(r"\s+", " ", t).strip())


def read(path):
    with gzip.open(path, "rt", errors="ignore") as f:
        return f.read()


def pages(dirs):
    for d in dirs:
        for f in glob.glob(d.rstrip("/") + "/*.html.gz"):
            name = f.split("/")[-1]
            if name.startswith("seller-") or name.endswith(".aod.html.gz"):
                continue
            yield name.split(".")[0], read(f)


def page_facts(h):
    m = re.search(r'href="[^"]*seller=([A-Z0-9]+)[^"]*"[^>]*id="sellerProfileTriggerId"[^>]*>\s*([^<]+?)\s*<', h)
    seller = (m.group(1), H.unescape(m.group(2))) if m else None  # None = sold by Amazon.ae itself (no seller link)
    m = re.search(r'id="acrCustomerReviewText"[^>]*>\s*\(?([\d,.]+)', h)
    n = int(m.group(1).replace(",", "").split(".")[0]) if m else None
    t = re.search(r'id="productTitle"[^>]*>\s*([^<]+)', h)
    return {"seller": seller, "ratings": n, "title": H.unescape(t.group(1).strip())[:80] if t else None}


def seller_facts(h):
    t = text_of(h)
    d = {}
    m = re.search(r"Seller Profile: (.+?) Skip to", t)
    d["name"] = m.group(1) if m else None
    m = re.search(r"(\d(?:\.\d)?) out of 5 stars\s+(\d+)% positive", t)
    d["stars"], d["pct"] = (float(m.group(1)), int(m.group(2))) if m else (None, None)
    m = re.search(r"in the last 12 months \(([\d,]+) ratings\)", t)
    d["n"] = int(m.group(1).replace(",", "")) if m else None
    m = re.search(r"Business Name:\s*(.{3,70}?)\s+(?:Business Address|Phone|Trade|VAT|Customer|Shipping)", t)
    d["business"] = m.group(1) if m else None
    i = t.find("FILTERED BY")
    fb = t[i:] if i > 0 else ""
    j = fb.find("Return & refund policies")
    fb = fb[:j] if j > 0 else fb
    items = [x for x in re.split(r"(?=\b\d out of 5 stars\b)", fb)[1:] if not x.startswith("0 out")]
    d["fake"] = [x.strip()[:150] for x in items if FAKE.search(x)][:4]
    d["just_launched"] = "Just Launched" in t
    return d


def verdict(pf, sf):
    if not pf["seller"]:
        return "OK", ["sold by Amazon.ae"]
    if pf["seller"][0] in BRAND_SELLERS:
        return "OK", [BRAND_SELLERS[pf["seller"][0]]]
    why = []
    n_fake = len(sf["fake"]) if sf else 0
    pct = sf["pct"] if sf else None
    if sf is None or pct is None:
        why.append("seller profile not read")
    if pct is not None and pct < 50:
        why.append(f"seller {pct}% positive")
    if n_fake:
        why.append(f"{n_fake} recent seller feedback(s) about a fake/expired/different item")
    low_ratings = pf["ratings"] is not None and pf["ratings"] <= 2
    if low_ratings:
        why.append(f"product has only {pf['ratings']} rating(s) and a third-party seller")
    if (pct is not None and pct < 50 and n_fake) or n_fake >= 2 or low_ratings:
        return "HIDE", why
    if (pct is not None and pct < 70) or n_fake or sf is None:
        return "WATCH", why
    return "OK", why or ["seller ok"]


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if "--" in args:
        k = args.index("--")
        pdirs, sdirs = args[:k], args[k + 1:]
    else:
        pdirs, sdirs = args, []
    facts = {a: page_facts(h) for a, h in pages(pdirs)}
    if cmd == "ids":
        print(" ".join(sorted({f["seller"][0] for f in facts.values() if f["seller"]})))
        sys.exit(0)
    sellers = {}
    for d in sdirs:
        for f in glob.glob(d.rstrip("/") + "/seller-*.html.gz"):
            sellers[f.split("seller-")[-1].split(".")[0]] = seller_facts(read(f))
    out = {}
    for a, pf in facts.items():
        sf = sellers.get(pf["seller"][0]) if pf["seller"] else None
        v, why = verdict(pf, sf)
        out[a] = {"verdict": v, "why": why, "seller": pf["seller"][1] if pf["seller"] else "Amazon.ae",
                  "ratings": pf["ratings"], "title": pf["title"], "seller_pct": sf and sf["pct"], "seller_business": sf and sf["business"],
                  "fake_feedback": sf["fake"] if sf else []}
    print(json.dumps(out, ensure_ascii=False, indent=1))
