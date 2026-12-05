import os
import random
import pandas as pd
import database
import ai_stylist
import color_match
import weather_labels

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
weather_csv = os.path.join(base_dir, "data", "processed", "weather_en.csv")

RECENT_WARNING = "⚠️ You wore this recently (within 3 days)"
# how likely a dress is chosen (when the wardrobe has one) instead of a top + bottom
DRESS_CHANCE = {"event": 0.8, "work": 0.35, "casual": 0.35, "walk": 0.35, "sport": 0.0}


def _records(df, warning=None):
    out = df.to_dict("records")
    for item in out:
        item["warning"] = warning
    return out


def _pool(closet_df, category, recently_worn_ids):
    """The pieces of one category that can be worn, or None if there are none."""
    items = closet_df[closet_df["category"] == category]
    if items.empty:
        return None
    if category in ("OUTER", "FOOTWEAR", "HIJAB"):
        return _records(items)
    fresh = items[~items["item_id"].isin(recently_worn_ids)]
    if not fresh.empty:
        return _records(fresh)
    return _records(items, RECENT_WARNING)      # everything was worn in the last 3 days


def _prefer_type(pool, category, wanted):
    """Keep the pieces whose type matches what the AI predicted (if the closet has any)."""
    if not wanted or wanted == "None":
        return pool
    typed = [it for it in pool if ai_stylist.item_type(it, category) == wanted]
    return typed or pool


def get_outfit_recommendation(email, weather_input, temp_input, occasion="casual"):
    if not os.path.exists(weather_csv):
        return {"error": "Weather dataset not found."}
    # keep_default_na=False: otherwise pandas turns the text "None" (no outerwear) into a missing value
    weather_df = pd.read_csv(weather_csv, keep_default_na=False, na_values=[""])
    weather_df["Weather"] = weather_df["Weather"].map(weather_labels.normalize_weather)

    closet_df = database.get_closet(email)
    if closet_df.empty:
        return {"error": "Your closet is empty! Please add some clothes first."}

    temp_band = "Hot" if temp_input > 25 else ("Mild" if temp_input >= 15 else "Cold")

    subset = weather_df[weather_df["Weather"] == weather_input]
    if temp_band == "Hot":
        subset = subset[subset["Temperature"] > 25]
    elif temp_band == "Cold":
        subset = subset[subset["Temperature"] < 15]
    else:
        subset = subset[(subset["Temperature"] >= 15) & (subset["Temperature"] <= 25)]
    if subset.empty:
        subset = weather_df[weather_df["Weather"] == weather_input]

    rec_outer = subset["Outerwear"].mode().iloc[0] if not subset["Outerwear"].mode().empty else "None"

    ai = ai_stylist.predict_spec(weather_input, temp_input, occasion)   # None if no model yet
    spec = ai[0] if ai else None

    recently_worn_ids = database.get_items_worn_last_3_days(email)

    # dress (one piece) or top + bottom (two pieces)?
    dress_pool = _pool(closet_df, "DRESS", recently_worn_ids)
    has_separates = _pool(closet_df, "TOP", recently_worn_ids) and _pool(closet_df, "BOTTOM", recently_worn_ids)
    use_dress = bool(dress_pool) and (not has_separates or random.random() < DRESS_CHANCE.get(occasion, 0.35))

    required_categories = ["DRESS", "FOOTWEAR"] if use_dress else ["TOP", "BOTTOM", "FOOTWEAR"]
    needs_outer = (spec["OUTER"] != "None") if spec else (rec_outer != "None")
    if needs_outer or temp_band == "Cold":
        required_categories.append("OUTER")

    pools, missing_categories = {}, []
    for category in required_categories:
        pool = _pool(closet_df, category, recently_worn_ids)
        if pool is None:
            missing_categories.append(category)
        else:
            pools[category] = pool

    if spec:
        for category in list(pools):
            pools[category] = _prefer_type(pools[category], category, spec.get(category))

    hijab_pool = _pool(closet_df, "HIJAB", recently_worn_ids)
    if hijab_pool:
        pools["HIJAB"] = hijab_pool

    chosen, match = color_match.best_outfit(pools)

    final_outfit = {c: chosen.get(c) for c in required_categories}
    final_outfit["HIJAB"] = chosen.get("HIJAB")

    ai_info = None
    if spec:
        shown = dict(spec, TOP="Dress", BOTTOM="None") if use_dress else spec
        ai_info = {"items": ai_stylist.describe(shown), "confidence": ai[1]}

    response = {
        "weather": weather_input, "temperature": temp_input, "match": match, "ai": ai_info,
        "outfit": final_outfit, "missing_categories": missing_categories, "messages": [],
    }
    for missing in missing_categories:
        response["messages"].append(f"I didn't find a {missing.lower()} in your closet. Do you want to add one or continue without it?")
    if "OUTER" in missing_categories and temp_band == "Cold":
        response["messages"].append(f"Friendly reminder: It's {temp_input}°C outside and you have no outerwear. You might feel cold!")
    return response