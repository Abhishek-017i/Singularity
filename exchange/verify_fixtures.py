"""Run with Python and an explicit Guide02 directory, separately from pytest."""

import argparse
import subprocess
import sys
from pathlib import Path


CASES = ("empty", "no_cross", "fifo", "levels", "cancel", "sweep")
CLI = Path(__file__).with_name("book.py")


def verify(folder: Path) -> bool:
    """Compare bytes, tolerating only CRLF versus LF line terminators."""
    source = folder / "orders.txt"
    target = folder / "expected.txt"
    missing = [path for path in (source, target) if not path.is_file()]
    if missing:
        for path in missing:
            print(f"FAIL missing file: {path}", file=sys.stderr)
        return False

    expected = target.read_bytes()
    process = subprocess.run([sys.executable, str(CLI), str(source)], capture_output=True)
    actual = process.stdout
    if process.returncode or process.stderr:
        print(f"FAIL {folder}: exit={process.returncode}, stderr={process.stderr!r}", file=sys.stderr)
        return False

    if expected == actual:
        print(f"PASS {folder}: byte-identical")
        return True
    # Split only on LF and retain the final empty element to detect missing newlines.
    left = expected.replace(b"\r\n", b"\n").split(b"\n")
    right = actual.replace(b"\r\n", b"\n").split(b"\n")
    if left == right:
        print(f"PASS {folder}: line endings differ only")
        return True

    first = next((i for i, pair in enumerate(zip(left, right), 1) if pair[0] != pair[1]),
                 min(len(left), len(right)) + 1)
    print(f"FAIL {folder}: first difference at line {first}\n"
          f"expected={expected!r}\nactual={actual!r}", file=sys.stderr)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory containing orders.txt, expected.txt and tests/")
    root = parser.parse_args().root
    folders = [root] + [root / "tests" / name for name in CASES]
    results = [verify(folder) for folder in folders]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
