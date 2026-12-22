#!/usr/bin/env python3
"""21 Dec 2026 (Hoodo: "each product with its ASIN"): writes the ASIN in the SKU of every variant that has none and whose
product has a single variant, from the same product reference the stock robots already read it from (global.spreadr-asin,
then internal.supplier_ref). The robots read the SKU first, so they keep reading the same ASIN. Only empty SKUs are filled;
nothing else is touched. MODE=write to write, anything else only lists. Report in out/skus.json."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s  # noqa: E402
import suppliers  # noqa: E402

Q = """query($after:String){ products(first:40, after:$after, query:"-status:archived"){
  pageInfo{hasNextPage endCursor}
  nodes{ id handle status tags isGiftCard
    ref: metafield(namespace:"internal", key:"supplier_ref"){value}
    spreadr: metafield(namespace:"global", key:"spreadr-asin"){value}
    variants(first:100){ nodes{ id sku inventoryPolicy
      st: metafield(namespace:"supplier", key:"sync_state"){value} } } } } }"""
M = """mutation($p:ID!,$v:[ProductVariantsBulkInput!]!){
  productVariantsBulkUpdate(productId:$p, variants:$v){ userErrors{field message} } }"""


def main():
    write = os.environ.get("MODE") == "write"
    todo, skipped, after = [], [], None
    while True:
        d = s.gql(Q, {"after": after})["products"]
        for p in d["nodes"]:
            vs = p["variants"]["nodes"]
            if p["isGiftCard"] or s.is_manual(p) or len(vs) != 1:
                continue
            v = vs[0]
            if (v.get("sku") or "").strip() or suppliers.is_other_source(v.get("sku")):
                continue
            asin = None
            for src in (p.get("spreadr"), p.get("ref")):
                m = src and s.ASIN_RE.search(src["value"])
                if m:
                    asin = m.group(1)
                    break
            why = ""
            try:
                why = json.loads((v.get("st") or {}).get("value") or "{}").get("why") or ""
            except ValueError:
                pass
            if not asin:
                skipped.append({"handle": p["handle"], "why": "no ASIN in the product reference"})
            elif why in ("autre-article", "fiche-supprimee"):
                skipped.append({"handle": p["handle"], "asin": asin, "why": why})
            else:
                todo.append({"handle": p["handle"], "productId": p["id"], "variantId": v["id"], "asin": asin,
                             "status": p["status"]})
        if not d["pageInfo"]["hasNextPage"]:
            break
        after = d["pageInfo"]["endCursor"]
    done, failed = 0, []
    for t in todo:
        if not write:
            continue
        errs = s.gql(M, {"p": t["productId"], "v": [{"id": t["variantId"], "inventoryItem": {"sku": t["asin"]}}]}
                     )["productVariantsBulkUpdate"]["userErrors"]
        if errs:
            failed.append({"handle": t["handle"], "errors": errs})
        else:
            done += 1
    os.makedirs("out", exist_ok=True)
    json.dump({"write": write, "todo": todo, "skipped": skipped, "written": done, "failed": failed},
              open("out/skus.json", "w"), ensure_ascii=False)
    print(f"{len(todo)} variants to fill, {len(skipped)} skipped, {done} written, {len(failed)} failed (write={write})")


if __name__ == "__main__":
    if s.have_credentials():
        main()
