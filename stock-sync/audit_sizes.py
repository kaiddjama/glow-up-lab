#!/usr/bin/env python3
"""22 Dec 2026 (Hoodo: the missing-ASIN problem must not exist anywhere): read-only report of the two faults that kept the
NOW Solutions oils hidden and under-priced.
  unlinked: a variant with no ASIN the stock robot can read (no ASIN in the SKU, and the product reference only counts when
            there is a single variant). Such a variant is never read: it stays hidden, or on sale without any control.
  weight:   a product with several variants of different weights that also has a product weight (internal.weight_g). The
            product weight wins (grams_of), so every size is priced with the same weight.
Writes nothing to Shopify. Report in out/sizes.json."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I does not add the script folder
import amazon_sync as s  # noqa: E402
import suppliers  # noqa: E402

Q = """query($after:String){ products(first:40, after:$after, query:"-status:archived"){
  pageInfo{hasNextPage endCursor}
  nodes{ id handle title status tags isGiftCard options{ name }
    ref: metafield(namespace:"internal", key:"supplier_ref"){value}
    spreadr: metafield(namespace:"global", key:"spreadr-asin"){value}
    weight: metafield(namespace:"internal", key:"weight_g"){value}
    variants(first:100){ nodes{ id title sku price inventoryPolicy availableForSale
      vref: metafield(namespace:"internal", key:"supplier_ref"){value}
      vweight: metafield(namespace:"internal", key:"weight_g"){value}
      inventoryItem{ measurement{ weight{ value unit } } } } } } } }"""
UNITS = {"GRAMS": 1, "KILOGRAMS": 1000, "POUNDS": 453.6, "OUNCES": 28.35}


def own_grams(v):
    w = ((v.get("inventoryItem") or {}).get("measurement") or {}).get("weight") or {}
    return round(float(w.get("value") or 0) * UNITS.get(w.get("unit"), 0))


def main():
    unlinked, weight, orphans, total, after = [], [], [], 0, None
    while True:
        d = s.gql(Q, {"after": after})["products"]
        for p in d["nodes"]:
            total += 1
            vs = p["variants"]["nodes"]
            if p["isGiftCard"] or s.is_manual(p):
                continue
            base = {"id": p["id"], "handle": p["handle"], "title": p["title"], "status": p["status"],
                    "options": [o["name"] for o in p["options"]], "tags": p["tags"], "n": len(vs),
                    "ref": (p.get("ref") or {}).get("value"), "spreadr": (p.get("spreadr") or {}).get("value"),
                    "weight": (p.get("weight") or {}).get("value")}
            rows = [{"id": v["id"], "title": v["title"], "sku": v["sku"], "price": v["price"], "policy": v["inventoryPolicy"],
                     "forSale": v["availableForSale"], "vref": (v.get("vref") or {}).get("value"),
                     "vweight": (v.get("vweight") or {}).get("value"), "grams": own_grams(v)} for v in vs]
            if p["status"] == "DRAFT" and not {s.PARK_TAG, s.OUT_TAG} & {t.lower() for t in p["tags"]} \
                    and any(s.ASIN_RE.search(r["sku"] or "") for r in rows):
                orphans.append({**base, "variants": rows})  # no robot ever reads it: it can never come back
            product_asin = any(src and s.ASIN_RE.search(src) for src in (base["spreadr"], base["ref"]))
            lost = [r for r in rows if not suppliers.is_other_source(r["sku"]) and not s.ASIN_RE.search(r["sku"] or "")
                    and not (len(vs) == 1 and product_asin)]
            if lost:
                unlinked.append({**base, "variants": rows, "lost": [r["id"] for r in lost]})
            grams = [r["grams"] for r in rows if r["grams"]]
            if len(vs) > 1 and base["weight"] and grams and max(grams) - min(grams) >= 30:
                weight.append({**base, "variants": rows})
        if not d["pageInfo"]["hasNextPage"]:
            break
        after = d["pageInfo"]["endCursor"]
    os.makedirs("out", exist_ok=True)
    json.dump({"products": total, "unlinked": unlinked, "weight": weight, "orphans": orphans}, open("out/sizes.json", "w"), ensure_ascii=False)
    print(f"{total} products read; {len(unlinked)} with a variant the robot cannot read "
          f"({sum(len(p['lost']) for p in unlinked)} variants); {len(weight)} with one weight for several sizes; {len(orphans)} drafts no robot reads")


if __name__ == "__main__":
    if s.have_credentials():
        main()
