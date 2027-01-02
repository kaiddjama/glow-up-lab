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
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_page as ap  # noqa: E402

FAKE = re.compile(r"fake|counterfeit|not original|not authentic|not genuine|knock[- ]?off|imitation|scam|tamper|expired|"
                  r"used before|already used|watered|diluted|discontinued version|old version|not real|replica|"
                  r"مقلد|مزيف|غير اصلي|غير أصلي|تقليد|مغشوش", re.I)


def text_of(h):
    t = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", h)
    t = re.sub(r"<[^>]+>", " ", t)
    return H.unescape(re.sub(r"\s+", " ", t).strip())


def read(path):
    with gzip.open(path, "rt", errors="ignore") as f:
        return f.read()


def offer_sellers(h):
    """Third-party sellers of the list of all the offers (page without a featured offer): [(id, name)], and True when
    Amazon itself is one of the sellers."""
    out, amazon = [], False
    for block in ap.LIST_OFFER_RE.split(h)[1:]:
        block = block[:ap.SEGMENT_MAX]
        if 'name="submit.addToCart"' not in block:
            continue
        name = re.split(r"\s+Seller rating\b|\s+\(\d", ap._list_line(block, "aod-offer-soldBy")[1])[0].strip()
        i = block.find('id="aod-offer-soldBy"')
        m = re.search(r"seller=([A-Z0-9]{8,16})", block[i:i + 3000]) if i >= 0 else None
        if re.match(r"amazon(\.[a-z.]+| us| uk| germany| global)?\b", name, re.I):
            amazon = True
        elif m and m.group(1) not in [x[0] for x in out]:
            out.append((m.group(1), name))
    return out, amazon


def offer_lists(dirs):
    return {f.split("/")[-1].split(".")[0]: offer_sellers(read(f))
            for d in dirs for f in glob.glob(d.rstrip("/") + "/*.aod.html.gz")}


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


def history(paths):
    """Seller facts of earlier sweeps (verdicts.json files, oldest first), by seller name: used when Amazon.ae refuses the
    profile page today."""
    out = {}
    for f in paths:
        with open(f) as fh:
            for a, x in json.load(fh).items():
                if x.get("seller_pct") is not None:
                    out[x["seller"]] = {"pct": x["seller_pct"], "fake": x.get("fake_feedback") or [],
                                        "business": x.get("seller_business"), "from": x.get("seller_from") or f[-15:-5]}
    return out


def verdict(pf, sf):
    if not pf["seller"] or re.match(r"Amazon( |\.|$)", pf["seller"][1]):
        return "OK", ["sold by Amazon"]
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
    for a, (others, amazon) in offer_lists(pdirs).items():
        if a in facts and not facts[a]["seller"] and others and not amazon:
            facts[a]["others"] = others
    if cmd == "ids":
        print(" ".join(sorted({f["seller"][0] for f in facts.values() if f["seller"]} |
                              {i for f in facts.values() for i, _ in f.get("others", [])})))
        sys.exit(0)
    sellers = {}
    for d in sdirs:
        for f in glob.glob(d.rstrip("/") + "/seller-*.html.gz"):
            sf = seller_facts(read(f))
            if sf["pct"] is not None or sf["just_launched"] or sf["name"]:  # an error page is "not read", never "ok"
                sellers[f.split("seller-")[-1].split(".")[0]] = sf
    old = history(os.environ.get("PREVIOUS", "").split())
    for pf in facts.values():
        for sid, name in ([pf["seller"]] if pf["seller"] else []) + pf.get("others", []):
            if sid not in sellers and name in old:
                sellers[sid] = old[name]
    out = {}
    for a, pf in facts.items():
        if pf.get("others"):  # no featured offer: judge every third-party seller of the list; HIDE only if all are HIDE
            each = [(verdict(dict(pf, seller=s_), sellers.get(s_[0])), s_) for s_ in pf["others"]]
            vs = [x[0][0] for x in each]
            worst = next((x for k in ("HIDE", "WATCH", "OK") for x in each if x[0][0] == k))
            (v, why), pf["seller"] = worst
            why = ["no featured offer: " + ", ".join(f"{n} {r[0]}" for r, (_, n) in each)[:200]] + why
            if v == "HIDE" and set(vs) != {"HIDE"}:
                v = "WATCH"
            sf = sellers.get(pf["seller"][0])
        else:
            sf = sellers.get(pf["seller"][0]) if pf["seller"] else None
            v, why = verdict(pf, sf)
        out[a] = {"verdict": v, "why": why, "seller": pf["seller"][1] if pf["seller"] else "Amazon.ae",
                  "ratings": pf["ratings"], "title": pf["title"], "seller_pct": sf and sf["pct"], "seller_business": sf and sf["business"],
                  "fake_feedback": sf["fake"] if sf else [],
                  "seller_id": pf["seller"][0] if pf["seller"] else None, "seller_from": sf and sf.get("from"), "no_featured": bool(pf.get("others"))}
    print(json.dumps(out, ensure_ascii=False, indent=1))
