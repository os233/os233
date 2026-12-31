"""Rebuild the static companions for the two personal cover SVGs (stdlib only)."""

import argparse
import re
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare without writing")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent / "art"
    for theme in ("light", "dark"):
        source = (root / f"horizon-{theme}.svg").read_text(encoding="utf-8")
        static, count = re.subn(r'^  <style id="motion">.*?</style>\n', "", source, flags=re.M | re.S)
        if count != 1:
            raise SystemExit(f"{theme}: expected one motion stylesheet")
        target = root / f"horizon-static-{theme}.svg"
        if args.check:
            if not target.is_file() or target.read_text(encoding="utf-8") != static:
                raise SystemExit(f"{target.name} needs rebuilding")
        else:
            target.write_text(static, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
