"""Add draft translations to the Sinhala, Tamil and Singlish locale files.

Usage: python scripts/add_locale_keys.py keys.json
keys.json: {"<section>": {"<key>": {"si": "...", "ta": "...", "si-Latn": "..."}}}

Locale files stay UNREVIEWED_DRAFT; a fluent reviewer must still approve them.
Existing keys are never overwritten.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOCALES = Path(__file__).resolve().parents[1] / "backend" / "resolve" / "conversation" / "locales"


def main(path: str) -> None:
    additions = json.loads(Path(path).read_text(encoding="utf-8"))
    for locale in ("si", "ta", "si-Latn"):
        file = LOCALES / f"{locale}.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        added = 0
        for section, keys in additions.items():
            target = data["sections"].setdefault(section, {})
            for key, values in keys.items():
                if key not in target:
                    target[key] = values[locale]
                    added += 1
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"{locale}: {added} keys added")


if __name__ == "__main__":
    main(sys.argv[1])
