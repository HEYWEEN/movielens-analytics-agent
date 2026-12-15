"""Paired experiments for the fourth MovieLens assignment."""

import json
from pathlib import Path

GENRES = ("Action", "Adventure", "Animation", "Comedy", "Crime", "Drama",
          "Horror", "Romance", "Sci-Fi", "Thriller")
ROOT = Path(__file__).resolve().parents[2]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")
