"""Brand-interleaving order for a product list (pure functions, no Shopify calls).

A product is a dict: id, brand, type, line, band (price band 0..3), pop (0 = regular, 1 = best-seller or
incontournable, 2 = both), key (stable tie-break string).

build(products)   -> full order from scratch: position by position, greedy, with look-back penalties.
insert(placed, new) -> slot new products into an existing order without moving the others.
metrics(order)    -> numbers used in the run report.
"""
import hashlib

BRAND_W = [0, 120, 80, 55, 35, 20, 10]   # penalty when the same brand is `distance` places back (index = distance)
TYPE_W = [0, 20, 12, 6]
LINE_W = [0, 25, 12, 6]                  # same product line (first two words after the brand)
BRAND_URGENCY = 100.0                    # pulls brands with many products left to be spread, not left for the tail
TYPE_URGENCY = 40.0
WIDE_BRAND_W = 5.0                       # same brand 7 to 12 places back: still a bit too close
PAGE = 24                                # the storefront shows 24 products per page: a brand appears once per page 1
POP_BONUS = 10.0                         # best-sellers come a little earlier, but never at the cost of a brand block
POP_QUOTA_W = 22.0                       # best-sellers are spread over EVERY page: pulled forward when a page is behind
POP_AHEAD_W = 12.0                       # ... and pushed back when the pages so far already hold more than their share
NOISE_W = 8.0                            # variety between weekly rebuilds (the salt changes the near-ties)
POP_NEAR_W = 6.0                         # two best-sellers side by side (insert): slightly penalised


def _noise(key, salt=""):
    return int(hashlib.sha1((salt + key).encode()).hexdigest()[:6], 16) / 0xFFFFFF  # 0..1, stable per salt


def _back_penalty(p, order, scale_gap=None):
    """Penalty of putting p right after `order` (list of products)."""
    pen = 0.0
    n = len(order)
    for k in range(1, len(BRAND_W)):
        if k > n:
            break
        q = order[n - k]
        if q["brand"] == p["brand"]:
            w = BRAND_W[k]
            if scale_gap is not None and k >= scale_gap:
                w *= 0.25  # a brand that owns most of what is left cannot be spread any wider
            pen += w
        if k < len(TYPE_W) and q["type"] == p["type"]:
            pen += TYPE_W[k]
        if k < len(LINE_W) and q["line"] and q["line"] == p["line"]:
            pen += LINE_W[k]
    for k in range(len(BRAND_W), 13):
        if k <= n and order[n - k]["brand"] == p["brand"]:
            pen += WIDE_BRAND_W
    if n < PAGE and any(q["brand"] == p["brand"] for q in order[:n]):
        pen += 25
    if n >= 1 and order[-1]["band"] == p["band"]:
        pen += 6
        if n >= 2 and order[-2]["band"] == p["band"]:
            pen += 6
    return pen


def build(products, salt=""):
    """Full order. `salt` (e.g. the ISO week) changes the near-ties so that each weekly rebuild looks different
    while staying brand-mixed and keeping best-sellers spread over every page."""
    left = sorted(products, key=lambda p: p["key"])
    order = []
    total = len(left)
    brand_left, type_left = {}, {}
    for p in left:
        brand_left[p["brand"]] = brand_left.get(p["brand"], 0) + 1
        type_left[p["type"]] = type_left.get(p["type"], 0) + 1
    pop_share = sum(1 for p in left if p["pop"]) / max(total, 1)
    pop_placed = 0
    while left:
        remaining = len(left)
        pos = total - remaining
        front = 1.0 - 0.7 * pos / max(total, 1)
        # best-sellers owed so far if they were evenly spread, with a small head start on page 1
        owed = pop_share * pos + (min(2.0, pop_share * PAGE * 0.4) if pos < PAGE else 0.0)
        gap_pop = owed - pop_placed   # > 0: the pages so far are short of best-sellers
        best, best_score = None, None
        for p in left:
            gap = remaining / brand_left[p["brand"]]
            score = (-_back_penalty(p, order, gap)
                     + BRAND_URGENCY * brand_left[p["brand"]] / remaining
                     + TYPE_URGENCY * type_left[p["type"]] / remaining
                     + POP_BONUS * p["pop"] * front / 2
                     + (POP_QUOTA_W * min(gap_pop, 2.0) if p["pop"] and gap_pop > 0 else 0.0)
                     - (POP_AHEAD_W * min(-gap_pop, 2.0) if p["pop"] and gap_pop < 0 else 0.0)
                     + NOISE_W * _noise(p["key"], salt))
            if best_score is None or score > best_score:
                best, best_score = p, score
        left.remove(best)
        order.append(best)
        pop_placed += 1 if best["pop"] else 0
        brand_left[best["brand"]] -= 1
        type_left[best["type"]] -= 1
    return order


def _slot_cost(p, order, i):
    """Cost of putting p at index i of order (looking at neighbours on both sides)."""
    cost = 0.0
    for k in range(1, len(BRAND_W)):
        for j in (i - k, i + k - 1):
            if 0 <= j < len(order):
                q = order[j]
                if q["brand"] == p["brand"]:
                    cost += BRAND_W[k]
                if k < len(TYPE_W) and q["type"] == p["type"]:
                    cost += TYPE_W[k]
                if k < len(LINE_W) and q["line"] and q["line"] == p["line"]:
                    cost += LINE_W[k]
                if k <= 3 and p["pop"] and q["pop"]:
                    cost += POP_NEAR_W
    return cost


def insert(placed, new):
    """Slot `new` products into `placed` (kept in their order). Most popular first; each goes to the cheapest
    slot, a stable hash decides between equal slots so a batch of one brand spreads over the whole list."""
    order = list(placed)
    for p in sorted(new, key=lambda p: (-p["pop"], p["key"])):
        n = len(order)
        target = _noise(p["key"])
        # popular products are spread over the whole list (a best-seller on page 9 is still found), the rarer
        # best-sellers go to the emptiest part of the list
        if p["pop"]:
            counts = [sum(1 for q in order[i:i + PAGE] if q["pop"]) for i in range(0, n, PAGE)] or [0]
            emptiest = counts.index(min(counts))
            target = (emptiest + _noise(p["key"])) * PAGE / max(n, 1)
        best_i, best = 0, None
        for i in range(n + 1):
            c = _slot_cost(p, order, i) + 3.0 * abs(i / max(n, 1) - target)
            if best is None or c < best:
                best_i, best = i, c
        order.insert(best_i, p)
    return order


def metrics(order, page=PAGE):
    """Adjacent same-brand pairs, same brand twice within 4, longest brand run, longest type run, and the
    number of different brands in the first page."""
    adj = within4 = brand_run = type_run = 0
    run_b = run_t = 0
    for i, p in enumerate(order):
        if i and order[i - 1]["brand"] == p["brand"]:
            adj += 1
            run_b += 1
        else:
            run_b = 1
        if i and order[i - 1]["type"] == p["type"]:
            run_t += 1
        else:
            run_t = 1
        brand_run, type_run = max(brand_run, run_b), max(type_run, run_t)
        if any(order[j]["brand"] == p["brand"] for j in range(max(0, i - 4), i)):
            within4 += 1
    first = order[:page]
    pop_pages = [sum(1 for p in order[i:i + page] if p["pop"]) for i in range(0, len(order), page)]
    return {"pop_per_page": pop_pages, "pages_without_best_seller": sum(1 for c in pop_pages if c == 0), "n": len(order), "adjacent_same_brand": adj, "same_brand_within_4": within4,
            "longest_brand_run": brand_run, "longest_type_run": type_run,
            "brands_on_first_page": len({p["brand"] for p in first}), "first_page_size": len(first)}
