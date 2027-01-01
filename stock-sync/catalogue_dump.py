#!/usr/bin/env python3
"""Read-only: writes the makeup products of the shop (handle, title, vendor, status, tags, variants with SKU and price) to
outdir/catalogue.jsonl, used to avoid duplicates before adding products. Usage: python3 -I catalogue_dump.py outdir"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as a  # noqa: E402

Q = """query($c:String){ products(first:50, after:$c, query:"tag:'cat:maquillage' OR tag:maquillage"){
  pageInfo{ hasNextPage endCursor }
  nodes{ handle title vendor status tags publishedAt
    variants(first:100){ nodes{ title sku price inventoryPolicy } } } } }"""

os.makedirs(sys.argv[1], exist_ok=True)
cursor, n = None, 0
with open(os.path.join(sys.argv[1], "catalogue.jsonl"), "w", encoding="utf-8") as out:
    while True:
        res = a.gql(Q, {"c": cursor})["products"]
        for p in res["nodes"]:
            p["variants"] = p["variants"]["nodes"]
            out.write(json.dumps(p, ensure_ascii=False) + "\n")
            n += 1
        if not res["pageInfo"]["hasNextPage"]:
            break
        cursor = res["pageInfo"]["endCursor"]
print(f"{n} products")
