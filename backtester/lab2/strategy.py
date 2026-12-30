"""Generate Week 2 lab target weights from closing prices."""
import argparse
import csv
import sys
from collections import deque
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Iterator

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "lab2"

from .inputs import InputError, ReplayInputs, WEIGHT_FIELDS, load_inputs


def decisions(data: ReplayInputs, mode: str) -> Iterator[tuple[date, str, float]]:
    """Emit complete target vectors only when the active tickers change."""
    slot = 0.8 / len(data.tickers)
    if mode == "hold":
        for ticker in data.tickers:
            yield data.sessions[0].day, ticker, slot
        return
    if mode != "cross":
        raise ValueError(f"Unknown strategy {mode!r}")

    windows = {ticker: deque(maxlen=3) for ticker in data.tickers}
    previous = set()
    for session in data.sessions:
        active = set()
        for ticker, window in windows.items():
            window.append(Fraction(str(session.closes[ticker])))
            if len(window) == 3:
                # SMA2 > SMA3 simplifies to b + c > 2a. A tie stays in cash.
                a, b, c = window
                if b + c > 2 * a:
                    active.add(ticker)
        if active != previous:
            for ticker in data.tickers:
                yield session.day, ticker, slot if ticker in active else 0
            previous = active


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("hold", "cross"), default="hold")
    args = parser.parse_args(argv)
    try:
        data = load_inputs(args.data)
        if args.out.exists() and args.out.samefile(args.data):
            parser.error("Choose an output file different from the input prices")
        with args.out.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(WEIGHT_FIELDS)
            writer.writerows(decisions(data, args.mode))
    except (InputError, OSError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
