"""The AI part: a decision-tree model (trained by train_model.py) predicts the STYLE of each piece
(e.g. Shirts + Trousers + Boots) from the weather, temperature and occasion."""
import os
import pandas as pd

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.path.join(BASE, "models", "outfit_model.joblib")
GENDER = "Female"   # the model also learned male outfits; this app is built for women

# (key shown in the app, label) and the matching Activity value in your dataset
OCCASION_LABELS = [("casual", "Casual"), ("work", "Work"), ("sport", "Sport"), ("event", "Event"), ("walk", "Walk")]
DATASET_ACTIVITY = {"casual": "Santai", "work": "Bekerja", "sport": "Olahraga", "event": "Kondangan", "walk": "Berjalan"}

# piece types, using the same words as the dataset so predictions match directly
TYPES = {
    "TOP": ["Tshirts", "Shirts", "Tops", "Blazers"],
    "BOTTOM": ["Trousers", "Skirts", "Shorts", "Legging", "Celana Olahraga"],
    "OUTER": ["Jackets", "Sweatshirts"],
    "FOOTWEAR": ["Casual Shoes", "Sandals", "Boots", "Formal Shoes", "Sepatu Hak"],
    "DRESS": [],
    "HIJAB": [],
}
TYPE_LABELS = {"Tshirts": "T-shirt", "Shirts": "Shirt", "Tops": "Blouse", "Blazers": "Blazer",
               "Trousers": "Trousers", "Skirts": "Skirt", "Shorts": "Shorts", "Legging": "Leggings",
               "Celana Olahraga": "Sweatpants", "Jackets": "Jacket", "Sweatshirts": "Sweatshirt",
               "Casual Shoes": "Casual shoes", "Sandals": "Sandals", "Boots": "Boots",
               "Formal Shoes": "Formal shoes", "Sepatu Hak": "High heels"}

# for pieces added without a type: guess it from the name (first match wins)
GUESS = {
    "TOP": [("t-shirt", "Tshirts"), ("tshirt", "Tshirts"), ("blazer", "Blazers"), ("shirt", "Shirts"),
            ("chemise", "Shirts"), ("blouse", "Tops"), ("top", "Tops")],
    "BOTTOM": [("skirt", "Skirts"), ("jupe", "Skirts"), ("short", "Shorts"), ("legging", "Legging"),
               ("jogger", "Celana Olahraga"), ("sweatpant", "Celana Olahraga"), ("jogging", "Celana Olahraga"),
               ("trouser", "Trousers"), ("pant", "Trousers"), ("jean", "Trousers")],
    "OUTER": [("sweat", "Sweatshirts"), ("hoodie", "Sweatshirts"), ("cardigan", "Sweatshirts"),
              ("jacket", "Jackets"), ("coat", "Jackets"), ("veste", "Jackets"), ("manteau", "Jackets"),
              ("blazer", "Jackets")],
    "FOOTWEAR": [("boot", "Boots"), ("botte", "Boots"), ("sandal", "Sandals"), ("heel", "Sepatu Hak"),
                 ("talon", "Sepatu Hak"), ("formal", "Formal Shoes"), ("loafer", "Formal Shoes"),
                 ("sneaker", "Casual Shoes"), ("trainer", "Casual Shoes"), ("shoe", "Casual Shoes")],
}


def item_type(item, category):
    t = str(item.get("type") or "").strip()
    if t and t.lower() != "nan":
        return t
    name = str(item.get("name", "")).lower()
    for keyword, label in GUESS.get(category, []):
        if keyword in name:
            return label
    return ""


_bundle = None


def _load():
    global _bundle
    if _bundle is None:
        import joblib
        _bundle = joblib.load(MODEL_PATH)
    return _bundle


def predict_spec(weather, temp, occasion):
    """Returns ({'TOP': 'Shirts', 'BOTTOM': ..., 'OUTER': 'None', 'FOOTWEAR': ...}, confidence %) or None
    when the model isn't available (the app then falls back to the old rule-based logic)."""
    try:
        bundle = _load()
        X = pd.DataFrame([{"Gender": GENDER, "Weather": weather, "Temperature": float(temp),
                           "Activity": DATASET_ACTIVITY.get(occasion, "Santai")}])
        pipe = bundle["pipeline"]
        pred = pipe.predict(X)[0]
        proba = pipe.predict_proba(X)
        confidence = sum(float(p[0].max()) for p in proba) / len(proba)
    except Exception:
        return None
    spec = dict(zip(["TOP", "BOTTOM", "OUTER", "FOOTWEAR"], [str(p) for p in pred]))
    return spec, round(confidence * 100)


def describe(spec):
    """Display labels of the predicted pieces, e.g. ['Shirt', 'Trousers', 'Boots']."""
    return [TYPE_LABELS.get(spec[c], spec[c]) for c in ["TOP", "BOTTOM", "OUTER", "FOOTWEAR"]
            if spec.get(c) and spec[c] != "None"]