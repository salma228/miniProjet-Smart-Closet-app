"""Clean weather labels. Your dataset only has Sunny, Cloudy and Rainy rows
(plus the Indonesian duplicates Berawan = Cloudy and Gerimis = Rainy)."""
import os
import pandas as pd

# order matters: the first rule that matches wins
RULES = [
    ("Stormy", ("storm", "thunder", "badai", "petir")),
    ("Snowy",  ("snow", "salju")),
    ("Foggy",  ("fog", "mist", "kabut", "haze")),
    ("Rainy",  ("rain", "hujan", "gerimis", "drizzle", "shower")),
    ("Cloudy", ("cloud", "berawan", "mendung", "overcast")),
    ("Sunny",  ("sun", "cerah", "clear")),
    ("Windy",  ("wind", "angin")),
]
ORDER = ["Sunny", "Cloudy", "Rainy", "Stormy", "Snowy", "Foggy", "Windy"]

# Extra choices your dataset has no rows for. Each one reuses the outfit rows of the
# weather it points to. Set EXTRA = {} to show only the weather types that are in the data.
EXTRA = {"Stormy": "Rainy", "Snowy": "Rainy", "Foggy": "Cloudy"}


def normalize_weather(value):
    s = str(value).strip()
    low = s.lower()
    for label, keys in RULES:
        if any(k in low for k in keys):
            return label
    return s.title()


def to_dataset(label):
    """The weather name the recommender should look up in the dataset."""
    return EXTRA.get(label, label)


def get_options(csv_path):
    if not os.path.exists(csv_path):
        return ["Sunny", "Cloudy", "Rainy"]
    found = {normalize_weather(w) for w in pd.read_csv(csv_path)["Weather"].dropna().unique()}
    for extra, target in EXTRA.items():
        if target in found:
            found.add(extra)
    first = [w for w in ORDER if w in found]
    return first + sorted(found - set(first))