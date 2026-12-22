#!/usr/bin/env python3
"""Writes internal.amazon_links (exact Amazon.ae link of every ordered variant) on the open, not yet fulfilled orders.
Same text as order_check writes for new orders. Nothing else is touched."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s  # noqa: E402
import order_check as oc  # noqa: E402

Q = """query($after:String){ orders(first:20, after:$after, query:"status:open AND fulfillment_status:unfulfilled", sortKey:CREATED_AT, reverse:true){
  pageInfo{hasNextPage endCursor}
  nodes{ id name lineItems(first:50){ nodes{ title variantTitle sku quantity
    variant{ id sku product{ isGiftCard tags variantsCount{ count }
      ref: metafield(namespace:"internal", key:"supplier_ref"){ value }
      spreadr: metafield(namespace:"global", key:"spreadr-asin"){ value } } } } } } } }"""


def main():
    after, done = None, 0
    while True:
        d = s.gql(Q, {"after": after})["orders"]
        for o in d["nodes"]:
            text = oc.links_text(o["lineItems"]["nodes"])
            if not text:
                continue
            errs = s.gql(s.META_M, {"m": [s.field(o["id"], "amazon_links", "multi_line_text_field", text, "internal")]}
                         )["metafieldsSet"]["userErrors"]
            print(o["name"], errs or "ok", "| sans ASIN:", text.count("PAS D'ASIN"), flush=True)
            done += not errs
        if not d["pageInfo"]["hasNextPage"]:
            break
        after = d["pageInfo"]["endCursor"]
    print(done, "orders written")


if __name__ == "__main__":
    if s.have_credentials():
        main()
