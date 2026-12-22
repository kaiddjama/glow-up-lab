#!/usr/bin/env python3
"""Read-only (21 Dec 2026): the link between every variant of the shop and its Amazon.ae ASIN. Writes out/asins.json:
every non-archived product with, per variant, its title, options, sku, price, policy and the ASIN it is read with
(own sku, or the product reference when the product has a single variant). Changes nothing."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s  # noqa: E402
import suppliers  # noqa: E402

Q = """query($after:String){ products(first:40, after:$after, query:"-status:archived"){
  pageInfo{hasNextPage endCursor}
  nodes{ id handle title status tags vendor isGiftCard createdAt descriptionHtml
    ref: metafield(namespace:"internal", key:"supplier_ref"){value}
    spreadr: metafield(namespace:"global", key:"spreadr-asin"){value}
    options{ name values }
    variants(first:100){ nodes{ id title sku price inventoryPolicy selectedOptions{ name value }
      image{ url }
      st: metafield(namespace:"supplier", key:"sync_state"){value}
      fb: metafield(namespace:"supplier", key:"fallback"){value} } } } } }"""


def main():
    out, after = [], None
    while True:
        d = s.gql(Q, {"after": after})["products"]
        for p in d["nodes"]:
            if p["isGiftCard"] or s.is_manual(p):
                continue
            ref = (p.get("ref") or {}).get("value") or ""
            sp = (p.get("spreadr") or {}).get("value") or ""
            vs = p["variants"]["nodes"]
            rec = {"handle": p["handle"], "title": p["title"], "status": p["status"], "vendor": p["vendor"],
                   "tags": p["tags"], "desc": p.get("descriptionHtml") or "", "ref": ref, "spreadr": sp, "options": p["options"], "variants": []}
            for v in vs:
                m = s.ASIN_RE.search(v.get("sku") or "")
                other = suppliers.is_other_source(v.get("sku"))
                asin = m.group(1) if m else None
                via = "sku" if asin else None
                if not asin and not other and len(vs) == 1:
                    for src in (sp, ref):
                        mm = s.ASIN_RE.search(src or "")
                        if mm:
                            asin, via = mm.group(1), "product-ref"
                            break
                rec["variants"].append({"id": v["id"], "title": v["title"], "sku": v["sku"], "price": v["price"],
                                        "policy": v["inventoryPolicy"], "options": v["selectedOptions"],
                                        "asin": asin, "via": via, "other": other, "image": (v.get("image") or {}).get("url"),
                                        "state": (v.get("st") or {}).get("value"), "fallback": (v.get("fb") or {}).get("value")})
            out.append(rec)
        if not d["pageInfo"]["hasNextPage"]:
            break
        after = d["pageInfo"]["endCursor"]
    os.makedirs("out", exist_ok=True)
    json.dump(out, open("out/asins.json", "w"), ensure_ascii=False)
    print(len(out), "products,", sum(len(p["variants"]) for p in out), "variants")


if __name__ == "__main__":
    if s.have_credentials():
        main()
