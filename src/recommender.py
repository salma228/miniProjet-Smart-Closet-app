import os
import pandas as pd
import database
import color_match
import weather_labels

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
weather_csv = os.path.join(base_dir, "data", "processed", "weather_en.csv")


def _records(df, warning=None):
    out = df.to_dict("records")
    for item in out:
        item["warning"] = warning
    return out


def get_outfit_recommendation(email, weather_input, temp_input):
    if not os.path.exists(weather_csv):
        return {"error": "Weather dataset not found."}
    weather_df = pd.read_csv(weather_csv)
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

    required_categories = ["TOP", "BOTTOM", "FOOTWEAR"]
    if rec_outer != "None" or temp_band == "Cold":
        required_categories.append("OUTER")

    recently_worn_ids = database.get_items_worn_last_3_days(email)

    pools, missing_categories = {}, []
    for category in required_categories:
        cat_items = closet_df[closet_df["category"] == category]
        if cat_items.empty:
            missing_categories.append(category)
            continue
        if category in ["OUTER", "FOOTWEAR"]:
            pools[category] = _records(cat_items)
        else:
            fresh = cat_items[~cat_items["item_id"].isin(recently_worn_ids)]
            if not fresh.empty:
                pools[category] = _records(fresh)
            else:   # everything was worn in the last 3 days
                pools[category] = _records(cat_items, "⚠️ You wore this recently (within 3 days)")

    hijab_items = closet_df[closet_df["category"] == "HIJAB"]
    if not hijab_items.empty:
        pools["HIJAB"] = _records(hijab_items)

    chosen, match = color_match.best_outfit(pools)

    final_outfit = {c: chosen.get(c) for c in required_categories}
    final_outfit["HIJAB"] = chosen.get("HIJAB")

    response = {
        "weather": weather_input, "temperature": temp_input, "match": match,
        "outfit": final_outfit, "missing_categories": missing_categories, "messages": [],
    }
    for missing in missing_categories:
        response["messages"].append(f"I didn't find a {missing.lower()} in your closet. Do you want to add one or continue without it?")
    if "OUTER" in missing_categories and temp_band == "Cold":
        response["messages"].append(f"Friendly reminder: It's {temp_input}°C outside and you have no outerwear. You might feel cold!")
    return response