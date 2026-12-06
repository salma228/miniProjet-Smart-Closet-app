"""Picks the best-looking combination of pieces using simple colour rules."""
import itertools
import random

NEUTRALS = {"black", "white", "beige", "grey", "navy", "brown"}
ALIASES = {"gray": "grey", "cream": "beige", "ivory": "beige", "tan": "beige", "khaki": "beige",
           "silver": "grey", "off-white": "white", "offwhite": "white"}
GOOD = {frozenset(p) for p in [("pink", "purple"), ("blue", "purple"), ("blue", "green"), ("blue", "yellow")]}
CLASH = {frozenset(p) for p in [("red", "pink"), ("red", "green"), ("red", "purple"),
                                ("pink", "yellow"), ("green", "purple")]}
SOFT = {frozenset(p) for p in [("black", "brown"), ("black", "navy")]}  # allowed but not ideal

# how much each pairing matters to the overall look
WEIGHTS = {("TOP", "BOTTOM"): 3, ("OUTER", "TOP"): 2, ("OUTER", "BOTTOM"): 1,
           ("FOOTWEAR", "BOTTOM"): 1, ("HIJAB", "TOP"): 2, ("HIJAB", "OUTER"): 1,
           ("DRESS", "OUTER"): 3, ("DRESS", "FOOTWEAR"): 1, ("HIJAB", "DRESS"): 2}   # a dress replaces top + bottom
MAX_PER_CATEGORY = 8   # keeps big wardrobes fast


def norm(color):
    c = str(color).strip().lower()
    return ALIASES.get(c, c)


def pair_score(a, b):
    a, b = norm(a), norm(b)
    key = frozenset((a, b))
    if key in CLASH:
        return 0
    if key in SOFT:
        return 1
    if a == b:
        return 3 if a in NEUTRALS else 2
    if a in NEUTRALS or b in NEUTRALS:
        return 3
    return 3 if key in GOOD else 1


def outfit_score(combo):
    """combo: {category: item}. Returns (score, best_possible)."""
    score = best = 0
    for (c1, c2), w in WEIGHTS.items():
        if c1 in combo and c2 in combo:
            score += w * pair_score(combo[c1]["color"], combo[c2]["color"])
            best += w * 3
    loud = {norm(i["color"]) for i in combo.values()} - NEUTRALS
    if len(loud) > 2:                      # too many bright colours at once
        score -= 2 * (len(loud) - 2)
    return score, best


FAVORITE_BONUS = 1.5   # a favourite piece wins close calls, but never beats a colour clash
JITTER = 1.5           # a little randomness so "Try another" gives new outfits


def _level(ratio):
    return "Great" if ratio >= 0.85 else "Good" if ratio >= 0.6 else "Okay"


def best_outfits(pools, n=3):
    """Up to n different outfits, best first: [(combo, 'Great'|'Good'|'Okay'), ...]."""
    pools = {c: random.sample(v, min(len(v), MAX_PER_CATEGORY)) for c, v in pools.items() if v}
    cats = list(pools)
    if not cats:
        return []
    scored = []
    for items in itertools.product(*(pools[c] for c in cats)):
        combo = dict(zip(cats, items))
        s, best = outfit_score(combo)
        likes = sum(1 for i in combo.values() if str(i.get("favorite", "")) == "1")
        scored.append((s + FAVORITE_BONUS * likes + random.uniform(0, JITTER), s, best, combo))
    scored.sort(key=lambda row: -row[0])

    def main_piece(combo):
        return (combo.get("DRESS") or combo.get("TOP") or {}).get("item_id")

    chosen, used = [], set()
    for row in scored:                       # first: a different main piece in every outfit
        if main_piece(row[3]) not in used:
            chosen.append(row)
            used.add(main_piece(row[3]))
        if len(chosen) == n:
            break
    for row in scored:                       # then fill up with the next best combinations
        if len(chosen) == n:
            break
        if all(row[3] is not c[3] for c in chosen):
            chosen.append(row)
    chosen.sort(key=lambda row: -row[0])
    return [(row[3], _level(max(row[1], 0) / row[2] if row[2] else 1)) for row in chosen]


def best_outfit(pools):
    """The single best outfit (kept for older code)."""
    found = best_outfits(pools, 1)
    return found[0] if found else ({}, None)