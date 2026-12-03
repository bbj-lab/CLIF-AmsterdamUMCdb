"""Convert AmsterdamUMCdb v1.0.2 legacy CSVs from Windows-1252 to UTF-8, in place.

Why: the legacy CSVs store non-ASCII characters (µ, ë, ï, é, ...) as single
Windows-1252 bytes, but the pipeline reads CSVs as UTF-8 ("utf8-lossy"). Without
conversion those characters become U+FFFD, e.g. dose unit "µg" -> "�g" and
"Geïntubeerd" -> "Ge�ntubeerd".

Each file's non-ASCII byte runs are classified first:
  - no non-ASCII bytes           -> plain ASCII, nothing to do
  - all runs are valid UTF-8     -> already UTF-8, skipped (safe to re-run)
  - no run is valid UTF-8        -> Windows-1252, converted
  - a mix of both                -> refused (converting would corrupt the UTF-8 part)
The original file is moved to <input_dir>/original_cp1252/ and is never overwritten.

numericitems.csv is not converted by default: the pipeline reads only its numeric
columns, so converting 80 GB would cost time and disk space for no benefit.

Usage:
    uv run python scripts/convert_to_utf8.py AmesDB --dry-run   # report only
    uv run python scripts/convert_to_utf8.py AmesDB
"""

import argparse
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

DEFAULT_FILES = [
    "drugitems.csv",
    "listitems.csv",
    "freetextitems.csv",
    "procedureorderitems.csv",
    "processitems.csv",
]
BACKUP_DIRNAME = "original_cp1252"
CHUNK = 64 << 20  # bytes read at a time
NON_ASCII_RUN = re.compile(rb"[\x80-\xff]+")
TRAILING_NON_ASCII = re.compile(rb"[\x80-\xff]+$")
CP1252_UNDEFINED = {
    0x81,
    0x8D,
    0x8F,
    0x90,
    0x9D,
}  # bytes with no Windows-1252 character


def classify(path: Path) -> dict:
    """Count non-ASCII runs that are / are not valid UTF-8, without splitting runs
    across chunks."""
    stats = {"valid_utf8": 0, "not_utf8": 0, "undefined_cp1252": 0, "chars": Counter()}

    def scan(data: bytes) -> None:
        for run in NON_ASCII_RUN.findall(data):
            try:
                run.decode("utf-8")
                stats["valid_utf8"] += 1
            except UnicodeDecodeError:
                stats["not_utf8"] += 1
                stats["undefined_cp1252"] += sum(b in CP1252_UNDEFINED for b in run)
                stats["chars"].update(run.decode("cp1252", errors="replace"))

    carry = b""
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            data = carry + chunk
            tail = TRAILING_NON_ASCII.search(data)
            if tail:  # keep a trailing non-ASCII run for the next chunk
                carry, data = data[tail.start() :], data[: tail.start()]
            else:
                carry = b""
            scan(data)
    scan(carry)
    return stats


def convert(path: Path, backup: Path) -> int:
    """Write a UTF-8 copy, then move the original to `backup` and the copy to `path`."""
    tmp = path.with_name(path.name + ".utf8.tmp")
    with open(path, "rb") as src, open(tmp, "wb") as dst:
        # Windows-1252 is single-byte, so chunk boundaries can't split a character.
        while chunk := src.read(CHUNK):
            dst.write(chunk.decode("cp1252").encode("utf-8"))
    backup.parent.mkdir(exist_ok=True)
    shutil.move(str(path), str(backup))
    tmp.replace(path)
    return path.stat().st_size


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "input_dir", type=Path, help="folder with the AmsterdamUMCdb CSVs (e.g. AmesDB)"
    )
    parser.add_argument(
        "--files", nargs="*", default=DEFAULT_FILES, help="CSV file names to convert"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="classify files without changing anything",
    )
    args = parser.parse_args()

    failed = False
    for name in args.files:
        path = args.input_dir / name
        if not path.is_file():
            print(f"{name}: not found, skipped")
            continue
        s = classify(path)
        top = ", ".join(f"{c!r}×{n:,}" for c, n in s["chars"].most_common(8))
        if s["not_utf8"] == 0:
            state = "already UTF-8" if s["valid_utf8"] else "plain ASCII"
            print(f"{name}: {state}, nothing to do")
            continue
        if s["valid_utf8"]:
            print(
                f"{name}: REFUSED - mixed encoding ({s['valid_utf8']:,} UTF-8 runs, "
                f"{s['not_utf8']:,} non-UTF-8 runs)"
            )
            failed = True
            continue
        if s["undefined_cp1252"]:
            print(
                f"{name}: REFUSED - {s['undefined_cp1252']:,} bytes have no "
                "Windows-1252 meaning"
            )
            failed = True
            continue
        backup = args.input_dir / BACKUP_DIRNAME / name
        if backup.exists():
            print(f"{name}: REFUSED - backup {backup} already exists")
            failed = True
            continue
        if args.dry_run:
            print(f"{name}: would convert {s['not_utf8']:,} Windows-1252 runs ({top})")
            continue
        before = path.stat().st_size
        after = convert(path, backup)
        print(
            f"{name}: converted {s['not_utf8']:,} runs ({top}); "
            f"{before:,} -> {after:,} bytes; original kept at {backup}"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
