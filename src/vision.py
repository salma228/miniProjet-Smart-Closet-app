"""Looks at a photo of a piece and suggests its category and type (uses the ResNet50 you trained in Colab)."""
import io
import json
import os
import numpy as np
from PIL import Image, ImageOps

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONNX_PATH = os.path.join(BASE, "models", "fashion_resnet50.onnx")
CLASSES_PATH = os.path.join(BASE, "models", "fashion_classes.json")

# DeepFashion class -> (category in the app, type). Shoes and hijabs are not in DeepFashion.
MAP = {
    "Anorak": ("OUTER", "Jackets"), "Blazer": ("TOP", "Blazers"), "Blouse": ("TOP", "Tops"),
    "Bomber": ("OUTER", "Jackets"), "Button-Down": ("TOP", "Shirts"), "Cardigan": ("OUTER", "Sweatshirts"),
    "Flannel": ("TOP", "Shirts"), "Halter": ("TOP", "Tops"), "Henley": ("TOP", "Tshirts"),
    "Hoodie": ("OUTER", "Sweatshirts"), "Jacket": ("OUTER", "Jackets"), "Jersey": ("TOP", "Tshirts"),
    "Parka": ("OUTER", "Jackets"), "Peacoat": ("OUTER", "Jackets"), "Poncho": ("OUTER", "Jackets"),
    "Sweater": ("OUTER", "Sweatshirts"), "Tank": ("TOP", "Tshirts"), "Tee": ("TOP", "Tshirts"),
    "Top": ("TOP", "Tops"), "Turtleneck": ("TOP", "Tops"),
    "Capris": ("BOTTOM", "Trousers"), "Chinos": ("BOTTOM", "Trousers"), "Culottes": ("BOTTOM", "Skirts"),
    "Cutoffs": ("BOTTOM", "Shorts"), "Gauchos": ("BOTTOM", "Trousers"), "Jeans": ("BOTTOM", "Trousers"),
    "Jeggings": ("BOTTOM", "Legging"), "Jodhpurs": ("BOTTOM", "Trousers"), "Joggers": ("BOTTOM", "Celana Olahraga"),
    "Leggings": ("BOTTOM", "Legging"), "Sarong": ("BOTTOM", "Skirts"), "Shorts": ("BOTTOM", "Shorts"),
    "Skirt": ("BOTTOM", "Skirts"), "Sweatpants": ("BOTTOM", "Celana Olahraga"), "Sweatshorts": ("BOTTOM", "Shorts"),
    "Trunks": ("BOTTOM", "Shorts"),
    "Caftan": ("DRESS", ""), "Dress": ("DRESS", ""), "Jumpsuit": ("DRESS", ""), "Kaftan": ("DRESS", ""),
    "Nightdress": ("DRESS", ""), "Onesie": ("DRESS", ""), "Robe": ("DRESS", ""), "Romper": ("DRESS", ""),
    "Shirtdress": ("DRESS", ""), "Sundress": ("DRESS", ""),
    "Cape": ("OUTER", "Jackets"), "Coat": ("OUTER", "Jackets"), "Coverup": ("OUTER", "Jackets"),
    "Kimono": ("OUTER", "Jackets"),
}

_state = None   # None = not loaded yet, False = model not available


def _load():
    global _state
    if _state is None:
        try:
            import onnxruntime as ort
            with open(CLASSES_PATH, encoding="utf-8") as f:
                info = json.load(f)
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            session = ort.InferenceSession(ONNX_PATH, opts, providers=["CPUExecutionProvider"])
            _state = (session, info["classes"], info["preprocess"])
        except Exception:
            _state = False
    return _state

def available():
    """True if the ONNX model + classes JSON loaded successfully."""
    return _load() is not False
def _prepare(img, pp):
    """The same steps the model saw while it was tested: resize, optional crop, normalize."""
    r = pp["resize"]
    if isinstance(r, list):
        img = img.resize((r[1], r[0]), Image.BILINEAR)
    else:                                              # shorter side becomes r
        w, h = img.size
        scale = r / min(w, h)
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.BILINEAR)
    if pp.get("crop"):
        c = pp["crop"]
        w, h = img.size
        left, top = (w - c) // 2, (h - c) // 2
        img = img.crop((left, top, left + c, top + c))
    arr = np.asarray(img, dtype=np.float32) / 255.0
    if pp.get("normalize"):
        arr = (arr - np.array(pp["mean"], dtype=np.float32)) / np.array(pp["std"], dtype=np.float32)
    return arr.transpose(2, 0, 1)[None].astype(np.float32)


def suggest(image_bytes):
    """Top 3 guesses as [{'category': 'DRESS', 'type': '', 'score': 0.82}, ...]; [] if unavailable."""
    state = _load()
    if not state:
        return []
    session, classes, pp = state
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
        logits = session.run(None, {"input": _prepare(img, pp)})[0][0]
    except Exception:
        return []
    e = np.exp(logits - logits.max())
    probs = e / e.sum()
    totals = {}                                        # add up classes that mean the same thing for us
    for p, name in zip(probs, classes):
        key = MAP.get(name)
        if key:
            totals[key] = totals.get(key, 0.0) + float(p)
    best = sorted(totals.items(), key=lambda kv: -kv[1])[:3]
    return [{"category": c, "type": t, "score": round(s, 3)} for (c, t), s in best if s >= 0.05]