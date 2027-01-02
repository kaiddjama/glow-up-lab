import json, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s
import suppliers
Q = """query($after:String){ products(first:50, after:$after, query:"status:active"){
  pageInfo{hasNextPage endCursor}
  nodes{ id handle title tags
    ref: metafield(namespace:"internal", key:"supplier_ref"){value}
    variants(first:100){ nodes{ id sku inventoryPolicy } } } } }"""
out, after = [], None
while True:
    d = s.gql(Q, {"after": after})["products"]
    out += d["nodes"]
    if not d["pageInfo"]["hasNextPage"]:
        break
    after = d["pageInfo"]["endCursor"]
rows, asins = [], []
for p in out:
    if any(t == "source-manuelle" for t in p["tags"]):
        continue
    found = set()
    for v in p["variants"]["nodes"]:
        sku = v.get("sku") or ""
        if sku.startswith(("MEDX-", "PSAE-")):
            continue
        m = s.ASIN_RE.search(sku)
        if m:
            found.add(m.group(1))
    if len(p["variants"]["nodes"]) == 1 and p.get("ref"):
        m = s.ASIN_RE.search(p["ref"]["value"])
        if m:
            found.add(m.group(1))
    for a in sorted(found):
        asins.append(a)
    rows.append({"id": p["id"], "handle": p["handle"], "title": p["title"], "tags": p["tags"],
                 "variants": [{"id": v["id"], "sku": v["sku"], "policy": v["inventoryPolicy"]} for v in p["variants"]["nodes"]],
                 "asins": sorted(found)})
os.makedirs("out", exist_ok=True)
open("out/asins.txt", "w").write("\n".join(sorted(set(asins))) + "\n")
json.dump(rows, open("out/products.json", "w"))
print(len(out), "active products;", len(set(asins)), "distinct ASINs")
