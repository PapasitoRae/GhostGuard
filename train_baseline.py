# train_baseline.py
# Trains a simple text model and saves scam_detector.joblib in the project root.

import os
import sys
import json
import traceback
from typing import Optional

import pandas as pd
import joblib

from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline


# ---------- Config ----------
# Put your CSV (Kaggle fake job postings) in the project root with one of these names:
CANDIDATE_CSVS = [
    "fake_job_postings.csv",   # common Kaggle name
    "emscad.csv",              # alternate
    "jobs.csv",                # fallback name if you renamed it
]
TARGET_COLUMN = "fraudulent"   # Kaggle column: 0 = real, 1 = fake
TEXT_COLS = ["title", "description"]  # will be concatenated


def find_csv_path(cli_arg: Optional[str] = None) -> str:
    """
    Choose a CSV to load:
      1) If the user passed a path: python train_baseline.py <path.csv>
      2) Otherwise, pick the first existing file from CANDIDATE_CSVS
    """
    if cli_arg:
        path = os.path.abspath(cli_arg)
        if os.path.exists(path):
            return path
        raise FileNotFoundError(f"CSV not found at CLI path: {path}")

    here = os.getcwd()
    for name in CANDIDATE_CSVS:
        path = os.path.join(here, name)
        if os.path.exists(path):
            return path

    raise FileNotFoundError(
        "Could not find a dataset CSV. Put one of these in your project folder:\n"
        + "\n".join(f"  - {n}" for n in CANDIDATE_CSVS)
        + "\nOr run: python train_baseline.py <your_csv_path>"
    )


def load_dataset(csv_path: str) -> pd.DataFrame:
    print(f"\n[1/6] Loading dataset from: {csv_path}")
    try:
        df = pd.read_csv(csv_path, encoding="utf-8", low_memory=False)
    except UnicodeDecodeError:
        # Try Windows-1252 as a fallback if utf-8 fails
        df = pd.read_csv(csv_path, encoding="cp1252", low_memory=False)

    print(f"    Columns: {list(df.columns)}")
    if TARGET_COLUMN not in df.columns:
        raise ValueError(
            f"Expected target column '{TARGET_COLUMN}' not found. "
            f"Columns present: {list(df.columns)}"
        )

    # Ensure required text columns exist (create empty if missing)
    for c in TEXT_COLS:
        if c not in df.columns:
            print(f"    WARNING: Column '{c}' not found. Creating empty column.")
            df[c] = ""

    # Keep only what we need + target
    keep_cols = TEXT_COLS + [TARGET_COLUMN]
    df = df[keep_cols].copy()

    # Drop rows with missing target
    df = df.dropna(subset=[TARGET_COLUMN])

    return df


def build_text_series(df: pd.DataFrame) -> pd.Series:
    print("[2/6] Preparing text features (title + description)")
    text = pd.Series([""] * len(df), index=df.index)
    for c in TEXT_COLS:
        text = (text + " " + df[c].fillna("").astype(str))
    text = text.str.lower()
    return text


def train_and_save(text: pd.Series, y: pd.Series, out_path: str = "scam_detector.joblib"):
    print("[3/6] Train/test split (80/20, stratified)")
    X_tr, X_te, y_tr, y_te = train_test_split(
        text, y.astype(int), test_size=0.2, random_state=42, stratify=y.astype(int)
    )

    print("[4/6] Building pipeline: TfidfVectorizer + LogisticRegression")
    pipe = Pipeline(
        steps=[
            ("tfidf", TfidfVectorizer(min_df=3, ngram_range=(1, 2))),
            ("clf", LogisticRegression(max_iter=300, class_weight="balanced")),
        ]
    )

    print("[5/6] Fitting model...")
    pipe.fit(X_tr, y_tr)

    acc = pipe.score(X_te, y_te)
    print(f"    Test accuracy: {acc:.3f}")

    print(f"[6/6] Saving model to: {os.path.abspath(out_path)}")
    joblib.dump(pipe, out_path)

    # Save a tiny manifest next to the model (handy for debugging)
    manifest = {
        "model_path": os.path.abspath(out_path),
        "test_accuracy": float(acc),
        "vectorizer": "TfidfVectorizer(min_df=3, ngram_range=(1,2))",
        "classifier": "LogisticRegression(max_iter=300, class_weight='balanced')",
        "text_columns": TEXT_COLS,
        "target_column": TARGET_COLUMN,
    }
    with open("scam_detector.manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"    Wrote manifest: {os.path.abspath('scam_detector.manifest.json')}")


def main():
    try:
        csv_arg = sys.argv[1] if len(sys.argv) > 1 else None
        csv_path = find_csv_path(csv_arg)
        df = load_dataset(csv_path)
        print(f"    Rows: {len(df):,}")

        text = build_text_series(df)
        y = df[TARGET_COLUMN]

        train_and_save(text, y, out_path="scam_detector.joblib")
        print("\n✅ Done! You can now start your API:\n"
              "   uvicorn app:app --reload --port 9000\n")
    except Exception as e:
        print("\n❌ Training failed.")
        print("Reason:", str(e))
        print("\nTraceback:")
        traceback.print_exc()
        print("\nTips:")
        print("  - Make sure the CSV is in the project folder and includes a 'fraudulent' column (0 or 1).")
        print("  - Or run with an explicit path: python train_baseline.py C:\\path\\to\\your.csv")
        sys.exit(1)


if __name__ == "__main__":
    main()
