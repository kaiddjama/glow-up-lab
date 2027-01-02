"""Replace the old delivery delay ("2 à 3 jours") with the current one ("4 à 5 jours") in product texts.

Only delivery sentences are touched (the number must sit next to "livr..."), in the search-engine description and
the product description. The old texts are written to delay-text-backup.json before any change (rollback).
MODE=dry (default) lists, MODE=write updates. Same Shopify settings as amazon_sync.py.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import amazon_sync as s  # noqa: E402

GAP = r"(?:\s|&nbsp;)*"
OLD = rf"2{GAP}(?:à|a|&agrave;|-|–){GAP}3(?={GAP}jours)"
AFTER = re.compile(rf"(livr[^.<]{{0,80}}?){OLD}", re.I)        # "Livré en 2 à 3 jours"
BEFORE = re.compile(rf"{OLD}(?={GAP}jours[^.<]{{0,30}}?livr)", re.I)  # "2 à 3 jours de livraison"
LEFT = re.compile(rf".{{0,60}}{OLD}{GAP}jours.{{0,30}}", re.I)

LIST = """query($after: String) { products(first: 100, after: $after) {
  pageInfo { hasNextPage endCursor } nodes { id handle descriptionHtml seo { title description } } } }"""
UPDATE = """mutation($p: ProductUpdateInput!) { productUpdate(product: $p) { userErrors { field message } } }"""


def fix(text):
    return BEFORE.sub("4 à 5", AFTER.sub(lambda m: m.group(1) + "4 à 5", text or ""))


def products():
    after = None
    while True:
        page = s.gql(LIST, {"after": after})["products"]
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def main():
    write = os.environ.get("MODE", "dry").strip() == "write"
    changes, backup, total = [], [], 0
    for p in products():
        total += 1
        seo = p["seo"]
        new_seo, new_html = fix(seo["description"]), fix(p["descriptionHtml"])
        upd = {"id": p["id"]}
        if new_seo != (seo["description"] or ""):
            upd["seo"] = {"title": seo["title"], "description": new_seo}
        if new_html != (p["descriptionHtml"] or ""):
            upd["descriptionHtml"] = new_html
        for text in (new_seo, new_html):
            for m in LEFT.finditer(text):
                print(f"LEFT AS IS {p['handle']}: {m.group(0)}")
        if len(upd) > 1:
            changes.append((p["handle"], upd))
            backup.append({"id": p["id"], "handle": p["handle"], "seo": seo, "descriptionHtml": p["descriptionHtml"]})
    with open("delay-text-backup.json", "w", encoding="utf-8") as f:
        json.dump(backup, f, ensure_ascii=False)
    print(f"{total} products read, {len(changes)} to change "
          f"({sum('seo' in u for _, u in changes)} search descriptions, "
          f"{sum('descriptionHtml' in u for _, u in changes)} product descriptions)")
    for handle, upd in changes[:5]:
        print("SAMPLE", handle, upd.get("seo", {}).get("description", ""))
    if not write:
        return
    failed = 0
    for handle, upd in changes:
        try:
            errors = s.gql(UPDATE, {"p": upd})["productUpdate"]["userErrors"]
        except RuntimeError as e:
            errors = str(e)
        if errors:
            failed += 1
            print(f"FAILED {handle}: {errors}")
    print(f"{len(changes) - failed} updated, {failed} failed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
