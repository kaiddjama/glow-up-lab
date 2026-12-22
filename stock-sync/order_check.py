#!/usr/bin/env python3
"""Checks on Amazon.ae, right after an order arrives, that every item ordered can still be bought there.

  python3 -I order_check.py list    counts the recent orders not checked yet (also to $GITHUB_OUTPUT: count)
  python3 -I order_check.py check   reads the Amazon.ae page of every item of those orders (browser set to Dubai; items with a
                                    SKU "MEDX-..." are read on medxpharmacy.com instead, stock at least MEDX_MIN_QTY, and
                                    items with a SKU "PSAE-..." on padelshop.ae, which must say available):
                                    - all items sellable: the order gets the tag amazon-ok
                                    - an item not sellable (or with no ASIN): the page is read a second time first (a
                                      serious verdict is checked twice); then the order gets the tag amazon-ko, the
                                      variant goes to Épuisé, and alert.md describes it for the owner with what the page
                                      showed (seller, stock, every delivery date). When the reason is about STOCK (out
                                      of stock, tiny stock, listing removed or replaced) the variant stays Épuisé for
                                      COOL_HOURS: the robot may still read it "available" while it is not. When it is
                                      about the DATE, the next stock check decides (no cool-down): order #1048 hid six
                                      good variants for a day on an evening date
                                    - the same rule as the stock check decides, evening slack included (the item was on
                                      sale when the customer ordered it)
                                    - an Amazon.ae item that cannot be bought there but can at its second source
                                      (supplier.fallback): the order is fine, alert.md says where to buy it (tag source-2)
                                    - more units ordered than Amazon.ae shows or allows per order: tag amazon-qte, a
                                      line in alert.md, nothing hidden
                                    - since 2 Dec, an item sold from the list of all the offers (its page has no
                                      ordinary featured offer, see amazon_sync.from_list): the order is fine, tag
                                      amazon-liste and a line in alert.md with the link of that list
                                    - since 15 Nov, the PRICE: when Amazon.ae now asks clearly more than the price the
                                      customer paid was computed on (the formula on today's Amazon.ae price is above the
                                      price paid by more than ORDER_PRICE_GAP and by 100 Fdj at least), tag amazon-prix
                                      and a line in alert.md with both amounts, nothing hidden. What Amazon.ae asked for
                                      every item when the order arrived is kept on the order (metafield
                                      internal.amazon_prices), so the margin of an order is computed on real costs
                                    - a page that could not be read: the order is left alone and tried again at the next
                                      run, until it is ORDER_MAX_AGE_H old (then amazon-incertain)
An order stays in the list until it carries one of these tags, for WINDOW_H hours: a check that was down for a night
catches up by itself. One order that cannot be handled never stops the others.
Needs the app scopes read_orders and write_orders. DRY_RUN=1 reports only.
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I does not add the script folder
import amazon_sync as s  # noqa: E402
import medx  # noqa: E402
import padelshop  # noqa: E402
import suppliers  # noqa: E402

WINDOW_H = 72  # orders newer than this and not tagged yet are looked at
ORDER_MAX_AGE_H = 2  # an order whose pages still cannot be read after this long is tagged amazon-incertain
COOL_HOURS = 24  # a variant an order proved unavailable is not put back on sale by the sync before this long

Q = """query($q:String!,$after:String){ orders(first:20, after:$after, query:$q, sortKey:CREATED_AT){
  pageInfo{hasNextPage endCursor}
  nodes{ id name createdAt tags
  lineItems(first:50){ nodes{ title variantTitle sku quantity
    originalUnitPriceSet{ shopMoney{ amount } }
    variant{ id sku inventoryPolicy
      inventoryItem{ measurement{ weight{ value unit } } }
      state: metafield(namespace:"supplier", key:"sync_state"){value}
      fallback: metafield(namespace:"supplier", key:"fallback"){value}
      product{ id handle vendor isGiftCard tags
        ref: metafield(namespace:"internal", key:"supplier_ref"){value}
        weight: metafield(namespace:"internal", key:"weight_g"){value}
        spreadr: metafield(namespace:"global", key:"spreadr-asin"){value}
        variantsCount{ count } } } } } } } }"""
TAGS_ADD_ORDER_M = """mutation($id:ID!,$t:[String!]!){tagsAdd(id:$id, tags:$t){userErrors{field message}}}"""


def recent_orders():
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=WINDOW_H)).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = f"created_at:>={since} -tag:amazon-ok -tag:amazon-ko -tag:amazon-incertain -status:cancelled"
    orders, after = [], None
    while True:
        data = s.gql(Q, {"q": q, "after": after})["orders"]
        orders += data["nodes"]
        if not data["pageInfo"]["hasNextPage"]:
            return orders
        after = data["pageInfo"]["endCursor"]


def asin_of(item):
    v = item.get("variant")
    if not v:
        return None
    for sku in (item.get("sku"), v.get("sku")):  # the line keeps the SKU of the order day; an older line may have none
        m = s.ASIN_RE.search(sku or "")
        if m:
            return m.group(1)
    p = v["product"]
    if p["variantsCount"]["count"] == 1:
        for src in (p.get("spreadr"), p.get("ref")):
            m = src and s.ASIN_RE.search(src["value"])
            if m:
                return m.group(1)
    return None


def links_text(items):
    """What to put in the Amazon.ae cart, one line per article with the exact link of the ordered variant (its ASIN), so
    that nobody (person or agent) has to search by name. Kept on the order (metafield internal.amazon_links)."""
    lines = []
    for it in items:
        product = (it.get("variant") or {}).get("product") or {}
        if product.get("isGiftCard"):
            continue
        label = it["title"] + (f" - {it['variantTitle']}" if it.get("variantTitle") else "")
        head = f"{it.get('quantity') or 1} x {label}"
        asin = asin_of(it)
        if s.is_manual(product):
            lines.append(f"{head} : source manuelle, pas sur Amazon.ae")
        elif suppliers.is_other_source(it.get("sku")):
            lines.append(f"{head} : autre fournisseur ({it.get('sku')})")
        elif asin:
            lines.append(f"{head} : https://www.amazon.ae/dp/{asin}")
        else:
            lines.append(f"{head} : PAS D'ASIN, ne pas deviner, demander")
    return "\n".join(lines)


def seen(pg):
    """What the page showed, so the owner can compare with her own account without asking."""
    bits = [f"vendeur {pg['seller']}" if pg.get("seller") else "",
            "expédié par Amazon" if pg.get("amazonShips") else "",
            f"dates affichées : {pg['promises']}" if pg.get("promises") else ""]
    bits = [b for b in bits if b]
    return f" [lu à {pg['hour']} h à Dubaï : {' ; '.join(bits)}]" if bits and pg.get("hour") is not None else ""


def why_not(pg):
    """(in French, for the owner: why this Amazon.ae page cannot be bought now; is the reason about stock?).
    A stock reason keeps the variant Épuisé for COOL_HOURS; a date reason is left to the next stock check."""
    if pg.get("gone"):
        return "fiche supprimée sur Amazon.ae", True
    if pg.get("redirect"):
        return f"Amazon.ae affiche maintenant un autre article ({pg['redirect']}) à cette adresse", True
    if pg.get("amazonNow"):
        # same decision as out of stock (no ordinary offer to order), but the owner is told what the page really shows
        return ("plus d'offre ordinaire sur Amazon.ae, l'article n'est proposé qu'en Amazon Now (livraison en quelques "
                "minutes à Dubaï, panier à part)" + seen(pg)), True
    if not pg.get("inStock"):
        return "pas en stock sur Amazon.ae" + seen(pg), True
    if s.low_stock(pg):
        return (f"stock très faible sur Amazon.ae ({pg['stockLeft']} restant(s)) : l'offre peut passer à un vendeur lent, "
                "vérifie le délai sur ton compte et achète vite" + seen(pg)), True
    if pg.get("sourceDays") is None:
        return "en stock mais sans date de livraison pour Dubaï" + seen(pg), False
    return (f"livraison trop lente ({pg.get('deliveryText')}, soit {pg['sourceDays']} jours jusqu'à Dubaï) : "
            "vérifie sur ton compte, la variante revient seule en vente si le délai redevient bon" + seen(pg)), False


def list_note(pg, asin):
    """Where to buy an item whose page has no ordinary featured offer: the owner sees "No featured offers available" or
    the Amazon Now box on the page, and the offers we count on are in its list of all the offers."""
    return ("la page Amazon.ae n'a pas d'offre ordinaire mise en avant : ouvre la liste de toutes les offres "
            f"(https://www.amazon.ae/gp/offer-listing/{asin}) et prends l'offre neuve « Fulfilled by Amazon.ae » la moins "
            f"chère ({pg['fromList']} offres valables, prix compté {s.cost_of(pg):.2f} AED, "
            f"{pg.get('deliveryText') or 'date à vérifier'})" + seen(pg))


def quantity_note(pg, wanted):
    """A warning when more units were ordered than Amazon.ae shows in stock or allows in one order, else None."""
    left, most = pg.get("stockLeft"), pg.get("maxQty")
    if left is not None and wanted > left:
        return f"{wanted} commandés, {left} restant(s) sur Amazon.ae"
    if most is not None and wanted > most:
        return f"{wanted} commandés, Amazon.ae en laisse acheter {most} par commande"
    return None


def price_note(it, pg, costs=None):
    """A warning when Amazon.ae now asks clearly more than the price the customer paid was computed on, else None.
    costs (a list) receives what Amazon.ae asks for this item right now, kept on the order by main().
    Orders #1048, #1050, #1055, #1061 (11-13 Nov): NYX items ordered while Amazon.ae showed 11 to 22 AED, at 28 to 42 AED
    a few hours later. The stock check no longer follows a price down at once (amazon_sync.guard_price); this is the
    second layer, at the moment the money is at stake."""
    if pg.get("aed") is None:
        return None
    v = it.get("variant") or {}
    qty = it.get("quantity") or 1
    cost = s.cost_of(pg)
    try:
        paid = float(((it.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount"))
    except (TypeError, ValueError):
        paid = None
    if costs is not None:
        costs.append({"sku": it.get("sku") or "", "asin": asin_of(it), "qty": qty, "paid": paid, "aed": round(cost, 2)})
    if not paid or not s.AED_TO_FDJ or not s.MARGIN_CUSTOMS:
        return None
    grams = s.grams_of(v.get("product") or {}, v)
    today = s.formula(cost, grams)
    if today - paid < max(100.0, s.ORDER_PRICE_GAP * paid):
        return None
    used = max(0.0, (paid / (s.AED_TO_FDJ * s.PRICE_UPLIFT) - grams / 1000 * s.SHIPPING_AED_PER_KG) / s.MARGIN_CUSTOMS)
    extra = int(round((cost - used) * s.AED_TO_FDJ * s.PRICE_UPLIFT * qty / 50.0)) * 50
    return (f"prix : Amazon.ae demande maintenant {cost:.2f} AED, alors que le prix payé par la cliente ({paid:.0f} Fdj) "
            f"était calculé sur environ {used:.2f} AED. Cela fait environ {extra} Fdj de plus à l'achat pour {qty} "
            f"unité(s), hors douane : vérifie le prix sur ton compte avant d'acheter" + seen(pg))


def other_source(pages, ref):
    """(page, module, display name) of a MEDX-/PSAE- reference, read once per run."""
    mod, slug, name = suppliers.module_of(ref)
    if not mod:
        return None, None, None
    if ref not in pages:
        pages[ref] = mod.fetch(slug)
    return pages[ref], mod, name


def check_item(it, amazon_page_of, other_pages, costs=None):
    """("ok" | "ko" | "unknown", reason or None, notes, cool). notes = [(tag, text)] to tell the owner without blocking;
    cool = the variant must stay Épuisé for COOL_HOURS (a stock reason). amazon_page_of(asin, again=False) reads a page
    (again=True: a fresh reading). costs (a list) receives today's Amazon.ae price of the item (price_note)."""
    for mod, name in ((medx, "MedX"), (padelshop, "PadelShop.ae")):
        if mod.slug_of(it.get("sku")):
            pg, _, _ = other_source(other_pages, it["sku"].strip())
            if pg.get("error"):
                return "unknown", None, [], False
            if mod.sellable(pg, True):
                return "ok", None, [], False
            if pg.get("gone"):
                return "ko", f"fiche retirée chez {name}", [], False
            if mod is medx:
                return "ko", (f"stock MedX insuffisant ({pg['qty']} restant)" if pg["publish"] else "fiche MedX non publiée"), [], False
            return "ko", f"plus disponible chez {name}", [], False
    asin = asin_of(it)
    if not asin:
        return "ko", "pas de code ASIN, impossible à vérifier", [], False
    pg = amazon_page_of(asin)
    # not read: also, for a variant sold from the list of all the offers, when that list did not come this time
    listed = bool(s.read_state((it.get("variant") or {}).get("state")).get("list"))
    if s.unread(pg, listed):
        return "unknown", None, [], False
    ext = s.EXT_TAG in {x.lower() for x in ((it.get("variant") or {}).get("product") or {}).get("tags") or []}
    pg, ok = s.offer_for(pg, True, ext)  # the item was on sale when it was ordered: same rule as the stock check
    if not ok:  # a serious verdict is checked twice: a second, fresh reading
        again = amazon_page_of(asin, True)
        if not s.unread(again, listed):
            pg, ok = s.offer_for(again, True, ext)
    if ok:
        note, dear = quantity_note(pg, it.get("quantity") or 1), None
        try:  # the price comparison is an extra: it never turns a checked order into an unchecked one
            dear = price_note(it, pg, costs)
        except Exception as e:
            print(f"::warning::price not compared ({type(e).__name__}: {str(e)[:120]})")
        where = [("amazon-liste", list_note(pg, asin))] if pg.get("fromList") else []
        return "ok", None, where + ([("amazon-qte", note)] if note else []) + ([("amazon-prix", dear)] if dear else []), False
    why, cool = why_not(pg)
    ref = ((it["variant"].get("fallback") or {}).get("value") or "").strip()
    if ref:  # Amazon.ae cannot sell it: is the second source able to?
        other, mod, name = other_source(other_pages, ref)
        if mod and other.get("error"):
            return "unknown", None, [], False
        if mod and mod.sellable(other, True):
            return "ok", None, [("source-2", f"à acheter chez {name} ({ref}) : {why}")], False
    return "ko", why, [], cool


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "list"
    if not s.have_credentials():
        return
    try:
        orders = recent_orders()
    except RuntimeError as e:
        if "ACCESS_DENIED" not in str(e):
            raise
        # The Shopify app has no read_orders scope: this used to be a quiet warning; without it no order is checked at all.
        sys.exit("ALERTE: the Shopify app lacks the read_orders / write_orders access scopes: no order can be checked. "
                 "Add them to the app and approve the update.")
    if mode == "list":
        print(f"{len(orders)} recent orders to check.")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"count={len(orders)}\n")
        return
    dry = os.environ.get("DRY_RUN") == "1"
    now = dt.datetime.now(dt.timezone.utc)
    pages, other_pages, alerts, problems = {}, {}, [], 0
    browser = {"tried": False}

    def page_of(asin, again=False):
        if again and s.READER and not pages.get(asin, {}).get("error"):
            time.sleep(6)
            pages.pop(asin, None)
        if asin not in pages:
            if not browser["tried"]:  # started only when an Amazon.ae item has to be read
                browser["tried"] = True
                try:
                    s.start_browser()
                except SystemExit as e:
                    print(e)
            if not s.READER:
                pages[asin] = {"error": "browser not started"}
            else:
                try:
                    pages[asin] = s.read_page(asin)
                except Exception as e:  # LocationLost, timeouts...
                    pages[asin] = {"error": type(e).__name__}
        return pages[asin]

    try:
        for o in orders:
            try:
                bad, unknown, notes, costs = [], [], [], []
                for it in o["lineItems"]["nodes"]:
                    if (it.get("variant") or {}).get("product", {}).get("isGiftCard"):
                        continue  # gift card: nothing to buy
                    label = f"{it['title']}" + (f" ({it['variantTitle']})" if it.get("variantTitle") else "")
                    if s.is_manual(((it.get("variant") or {}).get("product")) or {}):
                        notes.append(("source-manuelle", f"{label} : source manuelle (Talabat), à commander à la main"))
                        continue  # no Amazon.ae page to check
                    if not it.get("variant"):
                        bad.append((it, label, "article sans fiche dans la boutique (supprimée ?), impossible à vérifier", False))
                        continue
                    verdict, why, extra, cool_it = check_item(it, page_of, other_pages, costs)
                    notes += [(tag, f"{label} : {text}") for tag, text in extra]
                    if verdict == "ko":
                        bad.append((it, label, why, cool_it))
                    elif verdict == "unknown":
                        unknown.append(label)
                age_h = s.hours_since(o["createdAt"], now)
                if bad:
                    tag = "amazon-ko"
                elif unknown and age_h < ORDER_MAX_AGE_H:
                    print(f"{o['name']}: {len(unknown)} page(s) not read, will try again.")
                    continue
                elif unknown:
                    tag = "amazon-incertain"
                else:
                    tag = "amazon-ok"
                print(f"{o['name']}: {tag}")
                for it, label, why, _ in bad:
                    print(f"  indisponible: {label} - {why}")
                    alerts.append(f"- Commande {o['name']}: **{label}** : {why}")
                if tag == "amazon-incertain":
                    alerts.append(f"- Commande {o['name']}: pages illisibles pour {', '.join(unknown)} : à vérifier à la main")
                for _, text in notes:
                    print(f"  note: {text}")
                    alerts.append(f"- Commande {o['name']}: {text}")
                if costs:
                    print(f"  Amazon.ae prices when checked: {json.dumps(costs, ensure_ascii=False)}")
                if dry:
                    continue
                tags = [tag] + sorted({t for t, _ in notes})
                errs = s.gql(TAGS_ADD_ORDER_M, {"id": o["id"], "t": tags})["tagsAdd"]["userErrors"]
                if errs:
                    problems += 1
                    print("tag error:", errs)
                try:  # never a reason to fail the order check
                    text = links_text(o["lineItems"]["nodes"])
                    if text:
                        errs = s.gql(s.META_M, {"m": [s.field(o["id"], "amazon_links", "multi_line_text_field", text, "internal")]}
                                     )["metafieldsSet"]["userErrors"]
                        if errs:
                            print("links error:", errs)
                except Exception as e:
                    print(f"links error: {type(e).__name__}: {str(e)[:150]}")
                by_product, cool = {}, []
                until = s.iso(now + dt.timedelta(hours=COOL_HOURS))
                for it, _, _, cool_it in bad:
                    v = it.get("variant")
                    if not v:
                        continue
                    if v["inventoryPolicy"] == "CONTINUE":
                        by_product.setdefault(v["product"]["id"], []).append({"id": v["id"], "inventoryPolicy": "DENY"})
                    if cool_it and asin_of(it) and not suppliers.is_other_source(it.get("sku")):
                        state = {**s.read_state(v.get("state")), "cool": until}
                        state.pop("src", None)
                        state.pop("src_t", None)
                        cool.append(s.field(v["id"], "sync_state", "json", json.dumps(state, separators=(",", ":"))))
                for pid, ups in by_product.items():
                    errs = s.gql(s.PRICES_M, {"p": pid, "v": s.one_per_variant(ups)})["productVariantsBulkUpdate"]["userErrors"]
                    if errs:
                        problems += 1
                        print("variant error:", errs)
                if cool:
                    errs = s.gql(s.META_M, {"m": cool})["metafieldsSet"]["userErrors"]
                    if errs:
                        print("cool-down error:", errs)
                if costs:  # what every item costs on Amazon.ae now, kept on the order: its margin is known for good.
                    try:   # Last step and on its own: a note for later sums, never a reason to fail the order check
                        kept = json.dumps({"t": s.iso(now), "lines": costs}, separators=(",", ":"), ensure_ascii=False)
                        errs = s.gql(s.META_M, {"m": [s.field(o["id"], "amazon_prices", "json", kept, "internal")]}
                                     )["metafieldsSet"]["userErrors"]
                        if errs:
                            print("price note error:", errs)
                    except Exception as e:
                        print(f"price note error: {type(e).__name__}: {str(e)[:150]}")
            except Exception as e:  # one order that cannot be handled must not stop the others
                problems += 1
                print(f"::warning::{o.get('name')}: not checked ({type(e).__name__}: {str(e)[:150]}), tried again at the next run")
    finally:
        if s.READER:
            s.READER.close()
    if alerts:
        with open("alert.md", "w") as f:
            f.write("Commandes à regarder (Amazon.ae, MedX ou PadelShop.ae) :\n\n" + "\n".join(alerts) + "\n")
        print("\n".join(alerts))
    if problems and not dry:
        sys.exit(f"ALERTE: {problems} order(s) could not be checked or tagged completely; see the log.")


if __name__ == "__main__":
    main()
