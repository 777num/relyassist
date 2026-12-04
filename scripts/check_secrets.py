"""Fail without printing values if an owned source/example contains a provider key."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORED = {".git", ".venv", ".cache", ".relyassist", "__pycache__", ".pytest_cache", ".ruff_cache"}
KEY = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")


def main():
    failures = []
    for path in ROOT.rglob("*"):
        relative = path.relative_to(ROOT)
        if any(part in IGNORED for part in relative.parts) or path.name == ".env":
            continue
        if not path.is_file() or path.stat().st_size > 3_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeError, OSError):
            continue
        if KEY.search(text):
            failures.append(str(relative))
    if failures:
        print("Credential-like values detected; remove them from: " + ", ".join(failures))
        raise SystemExit(1)
    print("No provider key values found in owned source/example/evidence files.")


if __name__ == "__main__":
    main()
