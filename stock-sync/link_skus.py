#!/usr/bin/env python3
"""21 Dec 2026 (Hoodo: "each product with its ASIN"): writes the ASIN in the SKU of the variants listed in link-skus.json
({"handle":..., "map": {"<variant option value>": "<ASIN>"}, "hold": true/false}). Only variants whose SKU is empty are
filled. hold=true adds the product tag "bloque" so the robots do not put the product on sale before a person has checked
photos and seller. MODE=write to write, anything else only lists. Report in out/link.json."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s  # noqa: E402

Q = """query($q:String!){ products(first:3, query:$q){ nodes{ id handle tags
  variants(first:100){ nodes{ id sku selectedOptions{ value } } } } } }"""
M = """mutation($p:ID!,$v:[ProductVariantsBulkInput!]!){
  productVariantsBulkUpdate(productId:$p, variants:$v){ userErrors{field message} } }"""
TAG = """mutation($id:ID!,$t:[String!]!){ tagsAdd(id:$id, tags:$t){ userErrors{field message} } }"""


def main():
    write = os.environ.get("MODE") == "write"
    plan = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "link-skus.json"), encoding="utf-8"))
    report = []
    for e in plan:
        found = [x for x in s.gql(Q, {"q": f"handle:{e['handle']}"})["products"]["nodes"] if x["handle"] == e["handle"]]
        if not found:
            report.append({"handle": e["handle"], "error": "not found"})
            continue
        p = found[0]
        vs, miss, upd = p["variants"]["nodes"], [], []
        for name, asin in e["map"].items():
            v = next((x for x in vs if any(o["value"] == name for o in x["selectedOptions"])), None)
            if not v:
                miss.append(name)
            elif not (v["sku"] or "").strip():
                upd.append({"id": v["id"], "inventoryItem": {"sku": asin}})
        r = {"handle": e["handle"], "to_write": len(upd), "missing": miss}
        if write:
            if e.get("hold") and "bloque" not in p["tags"]:  # hold first, so no robot sees a linked product before the hold
                r["tag_errors"] = s.gql(TAG, {"id": p["id"], "t": ["bloque"]})["tagsAdd"]["userErrors"]
            if upd:
                errs = s.gql(M, {"p": p["id"], "v": upd})["productVariantsBulkUpdate"]["userErrors"]
                r["errors"] = errs
        report.append(r)
        print(r, flush=True)
    os.makedirs("out", exist_ok=True)
    json.dump(report, open("out/link.json", "w"), ensure_ascii=False)


if __name__ == "__main__":
    if s.have_credentials():
        main()
