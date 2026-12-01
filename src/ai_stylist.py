# src/ai_stylist.py

# The types of clothes under each category
TYPES = {
    "TOP": ["T-Shirt", "Shirt", "Blouse", "Sweater", "Kurta"],
    "BOTTOM": ["Jeans", "Trousers", "Skirt", "Shorts", "Leggings"],
    "OUTER": ["Jacket", "Coat", "Blazer", "Cardigan"],
    "FOOTWEAR": ["Sneakers", "Boots", "Sandals", "Formal Shoes"],
    "HIJAB": ["Hijab", "Shawl", "Khimar"]
}

# Labels for the UI
TYPE_LABELS = {
    "TOP": "Tops",
    "BOTTOM": "Bottoms",
    "OUTER": "Outerwear",
    "FOOTWEAR": "Footwear",
    "HIJAB": "Hijabs"
}

# The occasions (You can translate these if you want)
OCCASION_LABELS = {
    "casual": "Casual / Everyday",
    "formal": "Formal / Work",
    "sport": "Sport / Active",
    "party": "Party / Event"
}

# Used to validate if the user picked a correct occasion
DATASET_ACTIVITY = ["casual", "formal", "sport", "party"]