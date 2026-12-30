#!/usr/bin/env python3
"""Gives every shade its own photo that names it (29 Dec 2026: a customer ordered the wrong concealer shade).

  python3 -I shade_photos.py PLAN.json outdir          DRY_RUN=1 writes the new pictures to outdir and changes nothing.

PLAN.json: {"products": [{"handle": "...", "variants": [
    {"sku": "B0...",            the variant (or "id": the variant gid when it has no SKU)
     "url": "https://...",      new source picture (brand packshot); absent = the variant's current photo
     "urls": ["...", "..."],    or several pictures side by side (closed pack + swatch); an item can be
                                {"url": ..., "crop": [...] or "circle": [x, y, r], "h": 0.45}
     "label": "330 Pecan",      text written under the product; "" = the source picture already names the shade
     "rename": "330 Pecan",     optional new option value
     "crop": [0, 0, 0.6, 1]}    optional, fractions of the source picture to keep
]}]}

The new picture is a 1600 px pure-white square: the real packshot, and under it the shade name in small letters. Nothing is
generated or recoloured. The old photo is detached from the variant and removed from the product page, never deleted: it
stays in Shopify Files, and outdir/rollback.jsonl keeps the old and new media ids. Running twice changes nothing.
"""
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I does not add the script folder
import amazon_sync as s  # noqa: E402
import amz_create as c  # noqa: E402

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SIZE = 1600
PREFIX = "teinte2-"  # file name of the pictures made here: how a second run knows the variant is done
LABEL_SIZE = 62  # Hoodo, 29 Dec: smaller than the first batch (120)

PRODUCT_Q = """query($q:String!){ products(first:2, query:$q){ nodes{ id handle title
  options{ id name optionValues{ id name } }
  media(first:250){ nodes{ id alt status ... on MediaImage { image{ url } } } }
  variants(first:250){ nodes{ id sku title selectedOptions{ name value }
    media(first:5){ nodes{ id ... on MediaImage { image{ url } } } } } } } } }"""
MEDIA_Q = """query($id:ID!){ product(id:$id){ media(first:250){ nodes{ id alt status } } } }"""  # 100 is too few for a long range
DETACH_M = """mutation($p:ID!,$m:[ProductVariantDetachMediaInput!]!){ productVariantDetachMedia(productId:$p, variantMedia:$m){
  userErrors{ field message } } }"""
REORDER_M = """mutation($p:ID!,$m:[MoveInput!]!){ productReorderMedia(id:$p, moves:$m){ mediaUserErrors{ field message } } }"""
UNLINK_M = """mutation($f:[FileUpdateInput!]!){ fileUpdate(files:$f){ userErrors{ field message } } }"""


def font(size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default(size=size)


def whiten_backdrop(im):
    """Makes an off-white background pure white, only where it touches the edges. Whitening every near-white pixel
    erased parts of white and clear products (30 Dec 2026, same method as amz_create.white_square)."""
    from PIL import Image, ImageChops, ImageDraw
    r, g, b = im.split()
    darkest = ImageChops.darker(ImageChops.darker(r, g), b)
    w, h = im.size
    corners = [darkest.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    backdrop = min((v for v in corners if v >= 245), default=255)
    if backdrop < 255:  # a pure white background is left exactly as it is
        framed = Image.new("L", (w + 2, h + 2), 255)
        framed.paste(darkest.point(lambda v: 255 if v >= backdrop - 1 else 0), (1, 1))
        ImageDraw.floodfill(framed, (0, 0), 128)
        im.paste((255, 255, 255), mask=framed.crop((1, 1, w + 1, h + 1)).point(lambda v: 255 if v == 128 else 0))


def compose(raw, label, crop=None):
    """Source picture -> 1600 px white square: the product trimmed of its empty margins, the shade name under it."""
    from PIL import Image, ImageChops, ImageDraw
    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    flat = Image.new("RGB", im.size, (255, 255, 255))
    flat.paste(im, mask=im.getchannel("A"))
    whiten_backdrop(flat)
    if crop:  # fractions of the source: [left, top, right, bottom], to leave out an icon or a badge beside the product
        flat = flat.crop((int(crop[0] * flat.width), int(crop[1] * flat.height), int(crop[2] * flat.width), int(crop[3] * flat.height)))
    diff = ImageChops.difference(flat, Image.new("RGB", flat.size, (255, 255, 255))).convert("L")
    box = diff.point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:
        flat = flat.crop((max(box[0] - 8, 0), max(box[1] - 8, 0), min(box[2] + 8, flat.width), min(box[3] + 8, flat.height)))
    area_h = 1360 if label else 1480
    k = min(1480 / flat.width, area_h / flat.height, 3.0)
    flat = flat.resize((max(round(flat.width * k), 1), max(round(flat.height * k), 1)), Image.LANCZOS)
    canvas = Image.new("RGB", (SIZE, SIZE), (255, 255, 255))
    canvas.paste(flat, ((SIZE - flat.width) // 2, 60 + (area_h - flat.height) // 2))
    if label:
        d = ImageDraw.Draw(canvas)
        size = LABEL_SIZE
        while size > 30 and d.textlength(label, font=font(size)) > 1480:
            size -= 4
        d.text((SIZE // 2, 1490), label, font=font(size), fill=(20, 20, 20), anchor="mm")
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=92)
    return out.getvalue()


def side_by_side(raws, shapes=None):
    """Several source pictures -> one white picture, left to right. Each is trimmed and scaled to the same height, or to
    the part of that height its shape asks for ({"h": 0.45}: a colour swatch beside the product). {"circle": [x, y, r]}
    (fractions of the source width, height, width) keeps a round sample of the real product colour."""
    from PIL import Image, ImageDraw
    parts = []
    for raw, shape in zip(raws, shapes or [{}] * len(raws)):
        if shape.get("circle"):
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            x, y, r = shape["circle"][0] * im.width, shape["circle"][1] * im.height, shape["circle"][2] * im.width
            im = im.crop((round(x - r), round(y - r), round(x + r), round(y + r))).resize((600, 600), Image.LANCZOS)
            mask = Image.new("L", (2400, 2400), 0)
            ImageDraw.Draw(mask).ellipse((8, 8, 2392, 2392), fill=255)
            dot = Image.new("RGB", (600, 600), (255, 255, 255))
            dot.paste(im, mask=mask.resize((600, 600), Image.LANCZOS))
            im = dot
        else:
            im = Image.open(io.BytesIO(compose(raw, "", shape.get("crop")))).convert("RGB")
            box = im.point(lambda v: 255 if v < 247 else 0).convert("L").point(lambda v: 255 if v else 0).getbbox()
            im = im.crop(box) if box else im
        h = round(1000 * shape.get("h", 1.0))
        parts.append(im.resize((max(round(im.width * h / im.height), 1), h), Image.LANCZOS))
    canvas = Image.new("RGB", (sum(p.width for p in parts) + 80 * (len(parts) - 1), 1000), (255, 255, 255))
    x = 0
    for p in parts:
        canvas.paste(p, (x, (1000 - p.height) // 2))
        x += p.width + 80
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue()


def source(src):
    """One url, or a list of urls and {"url": ..., shape keys} -> the source picture."""
    if not isinstance(src, list):
        return c.download(src)
    shapes = [u if isinstance(u, dict) else {"url": u} for u in src]
    return side_by_side([c.download(u["url"]) for u in shapes], shapes)


def find_variant(prod, v):
    for n in prod["variants"]["nodes"]:
        if (v.get("id") and n["id"] == v["id"]) or (v.get("sku") and n["sku"] == v["sku"]):
            return n
    return None


def url_of(media):
    return ((media or {}).get("image") or {}).get("url") or ""


def key_of(n):
    return n["sku"] or n["id"].rsplit("/", 1)[-1]


def wait_ready(pid, before, alts):
    new = {}
    for _ in range(80):
        nodes = s.gql(MEDIA_Q, {"id": pid})["product"]["media"]["nodes"]
        new = {m["alt"]: m for m in nodes if m["id"] not in before}
        if all(a in new and new[a]["status"] in ("READY", "FAILED") for a in alts):
            break
        time.sleep(4)
    return new


def rename(prod, wanted, log):
    """wanted: {variant id: new value}. Option values are renamed one call per option."""
    errors = 0
    for o in prod["options"]:
        ids = {x["name"]: x["id"] for x in o["optionValues"]}
        upd = {}
        for n in prod["variants"]["nodes"]:
            new = wanted.get(n["id"])
            old = next((x["value"] for x in n["selectedOptions"] if x["name"] == o["name"]), None)
            if new and old and new != old and len(prod["options"]) == 1:
                if new in ids or new in (upd.values()):  # two variants of one shade would reject the whole call
                    print(f"  name already used, not renamed: {old} -> {new}")
                    continue
                upd[ids[old]] = new
                log({"handle": prod["handle"], "variant": n["id"], "old_name": old, "new_name": new})
        if upd:
            errs = s.gql(c.OPTION_M, {"p": prod["id"], "o": {"id": o["id"]},
                                      "u": [{"id": k, "name": v} for k, v in upd.items()]})["productOptionUpdate"]["userErrors"]
            if errs:
                errors += 1
                print("  rename error:", errs)
            else:
                print(f"  renamed {len(upd)} shades")
    return errors


def product(entry, outdir, dry, log):
    nodes = s.gql(PRODUCT_Q, {"q": f"handle:{entry['handle']}"})["products"]["nodes"]
    prod = next((n for n in nodes if n["handle"] == entry["handle"]), None)
    if not prod:
        print("product not found:", entry["handle"])
        return 1
    print(prod["handle"])
    errors, todo, renames = 0, [], {}
    for v in entry["variants"]:
        n = find_variant(prod, v)
        if not n:
            print("  variant not found:", v.get("sku") or v.get("id"))
            errors += 1
            continue
        if v.get("rename"):
            renames[n["id"]] = v["rename"]
        if "label" not in v and "url" not in v and "urls" not in v:
            continue
        old = (n["media"]["nodes"] or [None])[0]
        if PREFIX + key_of(n) in url_of(old) and not v.get("redo"):  # "redo": make again a picture already made
            continue
        src = v.get("urls") or v.get("url") or url_of(old)
        if not src:
            print("  no source picture:", n["title"])
            errors += 1
            continue
        try:
            data = compose(source(src), v.get("label", ""), v.get("crop"))
        except (RuntimeError, OSError) as e:
            print("  picture error:", n["title"], e)
            errors += 1
            continue
        name = f"{PREFIX}{key_of(n)}.jpg"
        if dry:
            with open(os.path.join(outdir, f"{prod['handle'][:60]}__{name}"), "wb") as f:
                f.write(data)
        todo.append((v, n, old, name, data))
    if dry:
        print(f"  DRY RUN: {len(todo)} pictures, {len(renames)} names")
        return errors
    used = {m["id"] for n in prod["variants"]["nodes"] for m in n["media"]["nodes"]}
    orphans = [m["id"] for m in prod["media"]["nodes"] if "/teinte" in url_of(m) and m["id"] not in used]
    if orphans:  # pictures uploaded by a run that stopped before linking them: off the page, kept in Files
        errs = s.gql(UNLINK_M, {"f": [{"id": i, "referencesToRemove": [prod["id"]]} for i in orphans]})["fileUpdate"]["userErrors"]
        if errs:
            print("  old picture removal error:", errs)
        print(f"  {len(orphans)} unlinked pictures removed")
        prod["media"]["nodes"] = [m for m in prod["media"]["nodes"] if m["id"] not in orphans]
    if todo:
        media, alts = [], []
        for v, n, old, name, data in todo:
            alt = f"{prod['title']} - {v.get('rename') or v.get('label') or n['title']}"
            alts.append(alt)
            media.append({"originalSource": c.upload(data, name), "alt": alt, "mediaContentType": "IMAGE"})
        before = {m["id"] for m in prod["media"]["nodes"]}
        errs = s.gql(c.UPDATE_M, {"i": {"id": prod["id"]}, "m": media})["productUpdate"]["userErrors"]
        if errs:
            print("  upload error:", errs)
            return errors + 1
        new = wait_ready(prod["id"], before, alts)
        detach, append, order, gone = [], [], [m["id"] for m in prod["media"]["nodes"]], set()
        for (v, n, old, name, data), alt in zip(todo, alts):
            m = new.get(alt)
            if not m or m["status"] != "READY":
                errors += 1
                print("  picture not ready:", n["title"], m and m["status"])
                continue
            if old:
                detach.append({"variantId": n["id"], "mediaIds": [old["id"]]})
                gone.add(old["id"])
            append.append({"variantId": n["id"], "mediaIds": [m["id"]]})
            if old and old["id"] in order:
                order[order.index(old["id"])] = m["id"]
            else:
                order.append(m["id"])
            log({"handle": prod["handle"], "product": prod["id"], "variant": n["id"], "title": n["title"],
                 "old_media": old and old["id"], "old_url": url_of(old), "new_media": m["id"]})
        if detach:
            errs = s.gql(DETACH_M, {"p": prod["id"], "m": detach})["productVariantDetachMedia"]["userErrors"]
            if errs:
                print("  detach error:", errs)
                return errors + 1
        if append:
            errs = s.gql(c.APPEND_M, {"p": prod["id"], "m": append})["productVariantAppendMedia"]["userErrors"]
            if errs:
                print("  link error:", errs)
                return errors + 1
        added = {x["mediaIds"][0] for x in append}
        moves = [{"id": i, "newPosition": str(k)} for k, i in enumerate(order) if i in added]
        if moves:
            errs = s.gql(REORDER_M, {"p": prod["id"], "m": moves})["productReorderMedia"]["mediaUserErrors"]
            if errs:
                print("  order error:", errs)
        # an old picture still shown by a variant that was not changed stays on the page
        changed = {x["variantId"] for x in append}
        for n in prod["variants"]["nodes"]:
            if n["id"] not in changed:
                gone -= {m["id"] for m in n["media"]["nodes"]}
        if gone:
            errs = s.gql(UNLINK_M, {"f": [{"id": i, "referencesToRemove": [prod["id"]]} for i in gone]})["fileUpdate"]["userErrors"]
            if errs:
                print("  old picture removal error:", errs)
        print(f"  {len(append)} new pictures")
    return errors + (rename(prod, renames, log) if renames else 0)


def main():
    plan = json.load(open(sys.argv[1], encoding="utf-8"))
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    dry = os.environ.get("DRY_RUN") == "1"
    only = {h for h in os.environ.get("ONLY_HANDLES", "").split(",") if h}
    errors = 0
    with open(os.path.join(outdir, "rollback.jsonl"), "a", encoding="utf-8") as out:
        def log(rec):
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
        for entry in plan["products"]:
            if only and entry["handle"] not in only:
                continue
            try:
                errors += product(entry, outdir, dry, log)
            except Exception as e:  # noqa: BLE001  one product in error does not stop the others
                errors += 1
                print("  error:", entry["handle"], type(e).__name__, str(e)[:300])
    print("errors:", errors)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
