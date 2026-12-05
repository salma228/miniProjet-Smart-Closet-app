"""Train the outfit AI.  Run from the project folder:   python src/train_model.py"""
import os
import sys
import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier, export_text

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weather_labels

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(BASE, "data", "processed", "weather_en.csv")
OUT_DIR = os.path.join(BASE, "models")
FEATURES = ["Gender", "Weather", "Temperature", "Activity"]     # what the AI looks at
TARGETS = ["Topwear", "Bottomwear", "Outerwear", "Footwear"]    # what the AI predicts


def make_pipeline(depth=10):
    # Text columns are turned into 0/1 columns. Temperature is already a number, so it passes through.
    prep = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), ["Gender", "Weather", "Activity"])],
        remainder="passthrough",
    )
    return Pipeline([
        ("prep", prep),
        ("tree", DecisionTreeClassifier(max_depth=depth, min_samples_leaf=2, random_state=42)),
    ])


def main():
    # keep_default_na=False: otherwise pandas turns the text "None" (no outerwear) into a missing value
    df = pd.read_csv(CSV, keep_default_na=False, na_values=[""])
    df["Weather"] = df["Weather"].map(weather_labels.normalize_weather)   # Berawan -> Cloudy, etc.
    df = df.dropna(subset=FEATURES + TARGETS)
    for c in ["Gender", "Activity"] + TARGETS:
        df[c] = df[c].astype(str).str.strip()
    X, y = df[FEATURES], df[TARGETS]
    print(f"Training data: {len(df)} rows | weather types: {sorted(df['Weather'].unique())}")

    # Hold back 20% of the rows. The AI never sees them while learning, so they give an honest score.
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42)
    pred = make_pipeline().fit(Xtr, ytr).predict(Xte)
    acc = {}
    print("\nTested on 20% of the data the AI never saw while learning:")
    for i, t in enumerate(TARGETS):
        a = accuracy_score(yte[t], pred[:, i])
        guess = yte[t].value_counts(normalize=True).iloc[0]   # score of always guessing the most common answer
        acc[t] = round(float(a), 3)
        print(f"  {t:<11} accuracy {a:6.1%}   (just guessing the most common answer: {guess:6.1%})")
    if min(acc.values()) > 0.95:
        print("\nNote: accuracy this high usually means the dataset was generated from fixed rules.")

    # Final model: trained on all the rows, then saved for the app to use.
    os.makedirs(OUT_DIR, exist_ok=True)
    joblib.dump({"pipeline": make_pipeline().fit(X, y), "targets": TARGETS, "accuracy": acc},
                os.path.join(OUT_DIR, "outfit_model.joblib"))

    # A tiny tree for outerwear only, saved as text so you can read the rules it learned.
    small = make_pipeline(depth=3).fit(X, y["Outerwear"])
    rules = export_text(small.named_steps["tree"],
                        feature_names=list(small.named_steps["prep"].get_feature_names_out()))
    with open(os.path.join(OUT_DIR, "rules_outerwear.txt"), "w", encoding="utf-8") as f:
        f.write(rules)
    print("\nHow the AI decides about outerwear (simplified):\n" + rules)
    print("Saved models/outfit_model.joblib")


if __name__ == "__main__":
    main()