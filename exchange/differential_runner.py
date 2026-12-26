"""Phase 1B.4.4 test runner. From the repository root:

python exchange/differential_runner.py --fixtures research/labs/week1/Guide02
python exchange/differential_runner.py --seeds 2000 --events 100
python exchange/differential_runner.py --seed 2000 --seeds 20 --events 1000
python exchange/differential_runner.py --cli-files 100
"""

import argparse
from collections import Counter
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import traceback

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exchange.models import OrderType, Side
from exchange.order_book import OrderBook
from exchange.randomized_runner import PROFILES, generate
from exchange.tests.support.reference_book import Event, Outcome, ReferenceBook, render

CLI = Path(__file__).with_name("book.py")


class ScenarioRow:
    """Read-only view of an oracle record for the existing scenario generator."""

    def __init__(self, record):
        self.record = record
        self.key = record.event.key
        self.side = Side(record.event.side)
        self.price = record.event.price
        self.sequence = record.sequence

    @property
    def left(self):
        return self.record.left

    @property
    def cancelled(self):
        return self.record.cancelled


def neutral(raw):
    if len(raw) == 1:
        return Event("X", raw[0])
    key, kind, side, price, qty = raw
    return Event(kind.value, key, side.value, price, qty)


class Production:
    """Adapt public API responses and count actual fills, including their value."""

    def __init__(self):
        self.book = OrderBook()
        self.shares = self.value = 0

    def process(self, event):
        try:
            if event.kind == "X":
                result = self.book.cancel_order(event.key)
                return Outcome(result.order_id, result.status.value, cancelled=result.cancelled_quantity)
            result = self.book.submit_order(event.key, OrderType(event.kind), Side(event.side),
                                            event.price, event.qty)
        except ValueError:
            return Outcome(event.key, "REJECT")
        fills = tuple((t.incoming_order_id, t.resting_order_id, t.price, t.quantity)
                      for t in result.trades)
        for _, _, price, amount in fills:
            self.shares += amount
            self.value += price * amount
        return Outcome(result.order_id, result.status.value, fills,
                       result.remaining_quantity, result.expired_quantity)


def reference_state(ref):
    queues = {}
    for row in ref.active:
        queues.setdefault((row.event.side, row.event.price), []).append(row.event.key)
    return {
        "history": [(r.event.key, r.event.kind, r.event.side, r.event.price,
                     r.sequence, r.status, r.left) for r in ref.history],
        "reserved": frozenset(r.event.key for r in ref.history),
        "sequence": len(ref.history) + 1,
        "levels": queues,
        "membership": frozenset(r.event.key for r in ref.active),
        "best": (max((r.event.price for r in ref.active if r.event.side == "B"), default=None),
                 min((r.event.price for r in ref.active if r.event.side == "S"), default=None)),
        "totals": (ref.shares, ref.value),
        "OPEN": ref.open_lines(),
    }


def production_state(engine):
    book = engine.book
    records = book.orders
    return {
        "history": [(r.order_id, r.order_type.value, r.side.value, r.price, r.arrival_sequence,
                     r.status.value, r.remaining_quantity) for r in records.values()],
        "reserved": book.seen_ids,
        "sequence": book.next_arrival_sequence,
        "levels": {(side, p): list(q) for side, levels in (("B", book.bids), ("S", book.asks))
                   for p, q in levels.items()},
        "membership": frozenset(book._queued_ids),
        "best": (book.best_bid(), book.best_ask()),
        "totals": (engine.shares, engine.value),
        "OPEN": [f"OPEN {key} {r.side.value} {r.price} {r.remaining_quantity}"
                 for key, r in records.items() if r.status.value == "RESTING"],
    }


RULES = {
    "status": "accepted/rejected outcome and final lifecycle",
    "key": "event ID must be preserved",
    "fills": "price-time priority, maker price and minimum outstanding quantity",
    "resting": "only outstanding limit shares rest",
    "expired": "all unmatched market shares expire",
    "cancelled": "remove the live remainder only",
    "history": "stable identity, arrival sequence, lifecycle and share conservation",
    "reserved": "accepted IDs remain reserved",
    "sequence": "only accepted orders consume sequences",
    "levels": "exact side, price and FIFO membership with no empty queues",
    "membership": "each live ID occurs exactly once",
    "best": "highest bid and lowest ask",
    "totals": "single-count shares and resting-price notional",
    "OPEN": "live orders in original acceptance order",
    "rejection atomicity": "rejections must leave both histories and queues unchanged",
}


def compare(left, right, expected, actual, prior_ref, prior_prod):
    for field in ("status", "key", "fills", "resting", "expired", "cancelled"):
        if getattr(left, field) != getattr(right, field):
            return field
    for field in expected:
        if expected[field] != actual[field]:
            return field
    if left.status == "REJECT" and (expected != prior_ref or actual != prior_prod):
        return "rejection atomicity"
    return None


def reduce_prefix(events, field, factory):
    """Try chunk deletion on the fixed input, retaining the first differing field."""
    width = len(events) // 2
    while width:
        start = 0
        while start < len(events):
            candidate = events[:start] + events[start + width:]
            ref, prod = ReferenceBook(), factory()
            expected, actual = reference_state(ref), production_state(prod)
            for i, event in enumerate(candidate, 1):
                try:
                    prior_ref, prior_prod = expected, actual
                    left = ref.process(event)
                    right = prod.process(event)
                    expected, actual = reference_state(ref), production_state(prod)
                    difference = compare(left, right, expected, actual, prior_ref, prior_prod)
                    ref.check()
                except Exception as exc:
                    difference = f"{type(exc).__name__}: {exc}"
                if difference:
                    if difference == field and event == events[-1]:
                        events = candidate[:i]
                        start = -width
                    break
            start += width
        width //= 2
    return events


def campaign(seed, profile, events, factory=Production):
    rng = Random(seed)
    ref, prod = ReferenceBook(), factory()
    accounts = {}
    stats = Counter()
    prefix = []
    expected, actual = reference_state(ref), production_state(prod)
    visited = set()
    for index in range(1, events + 1):
        event = neutral(generate(rng, profile, index, accounts))
        prefix.append(event)
        prior_ref, prior_prod = expected, actual
        left = right = None
        location = f"{__file__}:compare"
        try:
            left = ref.process(event)
            right = prod.process(event)
            expected, actual = reference_state(ref), production_state(prod)
            field = compare(left, right, expected, actual, prior_ref, prior_prod)
            ref.check()
        except Exception as exc:
            location = traceback.format_exc()
            field = f"{type(exc).__name__}: {exc}"
            expected, actual = vars(ref), vars(prod.book)
        if field:
            smaller = reduce_prefix(prefix, field, factory)
            raise AssertionError(
                f"seed={seed} profile={profile} event={index} input={event!r}\n"
                f"prefix={prefix!r}\npre reference={prior_ref!r}\npre production={prior_prod!r}\n"
                f"reference result={left!r}\nproduction result={right!r}\n"
                f"first difference={field}: {RULES.get(field, 'event must complete atomically')}\n"
                f"post reference={expected!r}\npost production={actual!r}\n"
                f"location={location}\nreduced={smaller!r}\nReview both engines and adapter before attribution.\n"
                f"python exchange/differential_runner.py --seed {seed} --profile {profile} "
                f"--seeds 1 --events {index}"
            )
        stats["events"] += 1
        if left.status == "REJECT":
            stats["reject_cancel" if event.kind == "X" else "reject_submit"] += 1
            if event.kind == "X" and event.key in accounts and accounts[event.key].cancelled:
                stats["repeat_cancel"] += 1
            if event.kind != "X" and event.key in accounts:
                stats["duplicates"] += 1
        elif event.kind == "X":
            stats["cancel"] += 1
        else:
            accounts[event.key] = ScenarioRow(ref.history[-1])
            stats[event.kind + event.side] += 1
            stats["trades"] += len(left.fills)
            stats["expired"] += bool(left.expired)
            stats["partial_incoming"] += bool(left.fills and (left.expired or left.resting))
            stats["multi_level"] += len({fill[2] for fill in left.fills}) > 1
            stats["exact_limit"] += event.kind == "L" and any(t[2] == event.price for t in left.fills)
        removed = prior_ref["levels"].keys() - expected["levels"].keys()
        created = expected["levels"].keys() - prior_ref["levels"].keys()
        stats["exhausted_by_fill"] += len(removed) if left.fills else 0
        stats["recreated"] += len(created & visited)
        visited.update(created)
        stats["max_fifo"] = max(stats["max_fifo"], max(map(len, expected["levels"].values()), default=0))
    stats["shares"] = ref.shares
    stats["value"] = ref.value
    stats["filled"] = sum(r.status == "FILLED" for r in ref.history)
    stats["oldest_open_age"] = max((len(ref.history) - r.sequence for r in ref.active), default=0)
    return stats


def verify_reference(root):
    for folder in [root] + [root / "tests" / case for case in
                            ("empty", "no_cross", "fifo", "levels", "cancel", "sweep")]:
        output, diagnostics = render((folder / "orders.txt").read_bytes())
        expected = (folder / "expected.txt").read_bytes()
        if output != expected or diagnostics:
            raise AssertionError(f"{folder}: expected={expected!r}, actual={output!r}, stderr={diagnostics!r}")
        print(f"Oracle PASS {folder.name}: byte-identical")


def cli_input(seed, events):
    rng = Random(seed)
    # Guaranteed diagnostic and recovery cases precede a varied trading stream.
    rows = ["", "X", "L a B 98 3", "L a S 98 1", "X unknown", "X a", "X a",
            "Z z", "L z B 99", "M z Q 0 1", "L z S 2.5 3", "M z B 0 1e6",
            "L z S 100 4", "M m B 0 2", "L x B 99 1", "X x extra", "L g B 98 3"]
    for i in range(events):
        key = f"k{i}"
        previous = f"k{rng.randrange(i + 1)}"
        side = rng.choice(["B", "S"])
        price = rng.randrange(96, 105)
        qty = rng.randrange(1, 16)
        rows.append(rng.choice([
            f"L {key} {side} {price} {qty}", f"L {key} {side} 100 {qty}",
            f"M {key} {side} 0 {qty}", f"X {previous}", f"L {previous} {side} 100 1",
            f"L {key} {side} 0 {qty}", f"M {key} {side} 0 -1", f"L {key} S １２ 2",
            f"X {key} extra", "L", "", f"Q {key}", f"L {key} b 99 1",
        ]))
    data = bytearray()
    for n, row in enumerate(rows):
        sep = rng.choice([" ", "   ", "\t"])
        data.extend(sep.join(row.split()).encode())
        if n < len(rows) - 1 or seed % 2:
            data.extend(b"\r\n" if (n + seed) % 2 else b"\n")
    return bytes(data)


def streams(path, data):
    path.write_bytes(data)
    run = subprocess.run([sys.executable, str(CLI), str(path)], capture_output=True)
    return (*render(data), 0), (run.stdout, run.stderr, run.returncode)


def cli_case(seed, events):
    data = cli_input(seed, events)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "orders.txt"
        expected, actual = streams(path, data)
        if expected == actual:
            return
        # Reproduce with exact line terminators. EOF OPEN lines expose each
        # process's active state without instrumentation of the production CLI.
        rows = data.splitlines(keepends=True)
        previous = (b"", b"", 0)
        for index, row in enumerate(rows, 1):
            prefix = b"".join(rows[:index])
            left, right = streams(path, prefix)
            if left != right:
                break
            previous = left
        else:
            raise AssertionError(f"Non-repeatable CLI failure {seed=} {data=!r} {expected=!r} {actual=!r}")
        field = next(name for name, x, y in zip(("stdout", "stderr", "exit"), left, right) if x != y)
        raise AssertionError(
            f"CLI seed={seed} profile=mixed event={index} input={row!r} prefix={prefix!r}\n"
            f"pre-event both={previous!r}\npost reference={left!r}\npost production={right!r}\n"
            f"first difference={field}: raw event/OPEN bytes, diagnostics and exit must match {CLI}\n"
            f"full input={data!r}\nexpected={expected!r}\nactual={actual!r}\n"
            f"python exchange/differential_runner.py --seed {seed} --cli-files 1 --events {events}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--events", type=int, default=100)
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--profile", choices=("all", *PROFILES), default="all")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cli-files", type=int)
    mode.add_argument("--fixtures", type=Path)
    args = parser.parse_args()
    if min(args.events, args.seeds) < 1 or (args.cli_files is not None and args.cli_files < 1):
        parser.error("counts must be positive")
    start = perf_counter()
    if args.fixtures:
        verify_reference(args.fixtures)
    elif args.cli_files:
        for seed in range(args.seed, args.seed + args.cli_files):
            cli_case(seed, args.events)
        print(f"{args.cli_files} files, {args.cli_files * (args.events + 17)} rows, "
              f"first seed {args.seed}, zero raw stream or exit discrepancies")
    else:
        counts = Counter()
        profiles = Counter()
        for seed in range(args.seed, args.seed + args.seeds):
            profile = PROFILES[seed % len(PROFILES)] if args.profile == "all" else args.profile
            stats = campaign(seed, profile, args.events)
            for key in ("max_fifo", "oldest_open_age"):
                counts[key] = max(counts[key], stats.pop(key))
            profiles[profile] += 1
            counts.update(stats)
        print(f"Seeds {args.seed}..{args.seed + args.seeds - 1}, zero discrepancies")
        print(dict(profiles))
        print(dict(sorted(counts.items())))
    print(f"Elapsed {perf_counter() - start:.3f}s")


if __name__ == "__main__":
    main()
