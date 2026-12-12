import os
import random
import pandas as pd
import database
import ai_stylist
import color_match
import outfit as ai_outfit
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


def _pool(closet_df, category, recently_worn_ids, temp_band=None):
    """The pieces of one category that can be worn, or None if there are none."""
    items = closet_df[(closet_df["category"] == category) & (closet_df["blocked"] != "1")]   # hidden pieces are skipped
    if items.empty:
        return None
        
    # --- Weather filter for cold/mild days ---
    if category == "FOOTWEAR" and temp_band in ("Cold", "Mild"):
        # Keywords that indicate summer footwear
        cold_bad_words = ["sandal", "flip flop", "flip-flop", "slipper", "open toe", "open-toe", "slide"]
        
        # Check both the 'name' and 'type' columns for these words
        def is_warm_shoe(row):
            name = str(row.get('name', '')).lower()
            item_type = str(row.get('type', '')).lower()
            return not any(word in name or word in item_type for word in cold_bad_words)
            
        filtered_items = items[items.apply(is_warm_shoe, axis=1)]
        
        # If the user ONLY has sandals, we fall back to showing them anyway so the app doesn't break
        if not filtered_items.empty:
            items = filtered_items
    # -----------------------------------------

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

    # dress (one piece) or top + bottom (two pieces)? with 3 options we can offer both
    dress_pool = _pool(closet_df, "DRESS", recently_worn_ids, temp_band)
    has_separates = _pool(closet_df, "TOP", recently_worn_ids, temp_band) and _pool(closet_df, "BOTTOM", recently_worn_ids, temp_band)
    
    if dress_pool and has_separates:
        n_dress = round(3 * DRESS_CHANCE.get(occasion, 0.35))
    else:
        n_dress = 3 if dress_pool else 0
    use_dress, use_sep = n_dress > 0, n_dress < 3

    extra = ["OUTER"] if ((spec["OUTER"] != "None") if spec else (rec_outer != "None")) or temp_band == "Cold" else []
    required_sep = ["TOP", "BOTTOM", "FOOTWEAR"] + extra
    required_dress = ["DRESS", "FOOTWEAR"] + extra
    hijab_pool = _pool(closet_df, "HIJAB", recently_worn_ids, temp_band)

    def build(required):
        pools, missing = {}, []
        for category in required:
            pool = _pool(closet_df, category, recently_worn_ids, temp_band)
            if pool is None:
                missing.append(category)
            else:
                pools[category] = _prefer_type(pool, category, spec.get(category)) if spec else pool
        if hijab_pool:
            pools["HIJAB"] = hijab_pool
        return pools, missing

    pools_sep, missing_sep = build(required_sep)
    pools_dress, missing_dress = build(required_dress)
    missing_categories = missing_dress if not use_sep else missing_sep

    # Use the AI to rank the outfits!
    sep_opts = ai_outfit.rank_outfits(pools_sep, 3) if use_sep else []
    dress_opts = ai_outfit.rank_outfits(pools_dress, 3) if use_dress else []
    
    picked = dress_opts[:n_dress] + sep_opts[:3 - n_dress]
    for more in dress_opts[n_dress:] + sep_opts[3 - n_dress:]:        # fill up if one side had fewer
        if len(picked) < 3:
            picked.append(more)
            
    if DRESS_CHANCE.get(occasion, 0.35) < 0.5:                          # show separates first
        picked.sort(key=lambda o: "DRESS" in o[0])
    picked.sort(key=lambda o: ("Great", "Good", "Okay").index(o[1]))    # then the best matches first

    options = []
    for combo, level in picked:
        is_dress = "DRESS" in combo
        required = required_dress if is_dress else required_sep
        outfit = {c: combo.get(c) for c in required}
        outfit["HIJAB"] = combo.get("HIJAB")
        ai_info = None
        if spec:
            shown = dict(spec, TOP="Dress", BOTTOM="None") if is_dress else spec
            ai_info = {"items": ai_stylist.describe(shown), "confidence": ai[1]}
        options.append({"outfit": outfit, "match": level, "ai": ai_info})
        
    if not options:                                                     # nothing wearable: show what is missing
        options = [{"outfit": {c: None for c in (required_dress if not use_sep else required_sep)},
                    "match": None, "ai": None}]

    response = {
        "weather": weather_input, "temperature": temp_input, "options": options,
        "outfit": options[0]["outfit"], "match": options[0]["match"], "ai": options[0]["ai"],
        "missing_categories": missing_categories, "messages": [],
    }
    for missing in missing_categories:
        response["messages"].append(f"I didn't find a {missing.lower()} in your closet. Do you want to add one or continue without it?")
    if "OUTER" in missing_categories and temp_band == "Cold":
        response["messages"].append(f"Friendly reminder: It's {temp_input}°C outside and you have no outerwear. You might feel cold!")
    return response