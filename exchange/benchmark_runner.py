"""Single-stock stress campaigns. Run from the repository root with --help.

Generation, untimed verification, latency sampling and tracing use separate books.
The extended runs are opt-in; see exchange/docs/performance.md for the protocol.
"""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
import gc
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
import sys
from time import perf_counter_ns as clock
import tracemalloc

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exchange.models import OrderStatus, OrderType, Side
from exchange.order_book import OrderBook

L, M = OrderType.LIMIT, OrderType.MARKET
B, S = Side.BUY, Side.SELL
DEPTHS = (100, 1000, 5000, 10000)
HISTORY = (1000, 10000, 50000, 100000)


@dataclass(frozen=True)
class Step:
    label: str
    args: tuple
    # Structured cases specify maker, price and quantity before execution.
    fills: tuple[tuple[str, int, int], ...] = ()
    removed: int = 0
    expired: int = 0

    @property
    def rejected(self):
        return self.label.startswith("reject")


def mixed(count, seed):
    """Randomized 25-event bursts with guaranteed overlap and bounded live depth."""
    rng = Random(seed)
    for start in range(0, count, 25):
        side, other = rng.choice([(B, S), (S, B)])
        direction = 1 if side is S else -1
        base = rng.randint(995, 1005)
        ids = [f"o{start+i}" for i in range(25)]
        batch = []
        for i in range(10):
            price = base + direction * (i // 2)
            batch.append(Step("limit", (ids[i], L, side, price, rng.randint(3, 20))))
        batch.extend([
            Step("duplicate", (ids[0], L, other, base, 1)),
            Step("invalid", (ids[11], L, side, 0, 2)),
            Step("unknown", ("unknown",)),
            Step("market", (ids[13], M, other, 0, 1)),
            Step("cancel", (ids[5],)),
            Step("repeat", (ids[5],)),
            Step("limit", (ids[16], L, other, base, rng.randint(2, 30))),
            Step("market", (ids[17], M, other, 0, rng.randint(5, 40))),
            Step("limit", (ids[18], L, side, base, rng.randint(1, 10))),
            Step("limit", (ids[19], L, other, base - direction * 2, rng.randint(1, 9))),
            Step("limit", (ids[20], L, side, base + direction * 2, rng.randint(1, 10))),
            Step("market", (ids[21], M, other, 0, 500)),
            Step("market", (ids[22], M, side, 0, 500)),
            Step("limit", (ids[23], L, side, base, 2)),
            Step("market", (ids[24], M, other, 0, 2)),
        ])
        yield from batch[:count-start]


def execute(book, args):
    return book.cancel_order(*args) if len(args) == 1 else book.submit_order(*args)


def check_mixed(steps):
    """Rank makers from original submissions. Only the local candidate list is retired."""
    from exchange.randomized_runner import Audit, valid
    from exchange.differential_runner import Production, neutral, ReferenceBook, production_state, reference_state

    audit = Audit()
    history = {}
    oracle, adapter = ReferenceBook(), Production()
    coverage = Counter()
    for i, step in enumerate(steps, 1):
        event = step.args
        key = event[0]
        if i <= 1000:
            raw = neutral(event)
            assert oracle.process(raw) == adapter.process(raw), i
            assert reference_state(oracle) == production_state(adapter), i
            oracle.check()
            coverage["differential"] += 1

        accepted = valid(event, audit.accounts) and key not in history
        try:
            result = execute(audit.book, event)
        except ValueError:
            assert not accepted, (i, event)
            coverage[step.label] += 1
        else:
            assert accepted and key == result.order_id, (i, event)
            audit.actual = result
            if len(event) == 1:
                row = audit.accounts[key]
                assert result.cancelled_quantity == row.left
                row.cancelled = row.left
                audit.counts["cancels"] += 1
            else:
                audit.account_submission(event)
                coverage[result.status.name] += 1
                coverage["partial_maker"] += sum(audit.accounts[t.resting_order_id].left > 0
                                                for t in result.trades)
        if i % 25 == 0 or i == len(steps):
            if i % 25 == 0:
                assert not audit.book.bids and not audit.book.asks
                assert all(not a.left for a in audit.accounts.values())
            offset = len(history)
            for a in audit.accounts.values():
                a.sequence += offset
            history.update(audit.accounts)
            audit.accounts = {}
            if i % 25000 == 0 or i == len(steps):
                audit.accounts = history
                audit.check()
                audit.accounts = {}
                coverage["checks"] += 1
    coverage.update(audit.counts)
    coverage["accepted"] = len(history)
    coverage["cancelled_qty"] = sum(a.cancelled for a in history.values())
    coverage["expired_qty"] = sum(a.expired for a in history.values())
    coverage["open_qty"] = sum(a.left for a in history.values())
    assert coverage["accepted_qty"] == (2 * coverage["shares"] + coverage["cancelled_qty"]
                                        + coverage["expired_qty"] + coverage["open_qty"])
    return coverage


def fifo(n, side):
    """Start with n identical makers. Cancel a partial head and two interior priorities."""
    other = S if side is B else B
    keys = [f"m{i}" for i in range(n)]
    steps = [Step("rest", (k, L, side, 100, 3)) for k in keys]
    steps.append(Step("partial", ("take", M, other, 0, 1), (("m0", 100, 1),)))
    for label, at in (("middle", len(keys)//2), ("tail", -1), ("head", 0)):
        key = keys.pop(at)
        steps.append(Step(label, (key,), removed=2 if key == "m0" else 3))
    steps.append(Step("drain", ("drain", M, other, 0, 3 * len(keys)),
                      tuple((k, 100, 3) for k in keys)))
    steps.append(Step("recreate", ("new", L, side, 100, 1)))
    steps.append(Step("last", ("end", M, other, 0, 1), (("new", 100, 1),)))
    return steps


def wide(n, side):
    """Drain in price order after deleting and restoring an interior price."""
    other = S if side is B else B
    prices = list(range(100, 100+n))
    if side is B:
        prices.reverse()
    steps = [Step("rest", (str(p), L, side, p, 1)) for p in reversed(prices)]
    steps.append(Step("promote", ("take", M, other, 0, 1), ((str(prices[0]), prices[0], 1),)))
    middle = prices[n//2]
    steps.append(Step("interior", (str(middle),), removed=1))
    for key in ("second", "third"):
        steps.append(Step("recreate", (key, L, side, middle, 1)))
        if key == "second":
            steps.append(Step("cancel", (key,), removed=1))
    makers = tuple(("third" if p == middle else str(p), p, 1) for p in prices[1:])
    steps.append(Step("sweep", ("finish", M, other, 0, n - 1), makers))
    return steps


def lifetime(n):
    steps = [Step("rest", ("old", L, B, 99, 7)),
             Step("partial", ("early", M, S, 0, 2), (("old", 99, 2),))]
    for i in range(n // 2):
        steps.append(Step("paired", (f"a{i}", L, S, 101, 1)))
        steps.append(Step("paired", (f"b{i}", L, B, 101, 1), ((f"a{i}", 101, 1),)))
    steps.extend([Step("later", ("later", L, B, 99, 4)),
                  Step("partial", ("sell", M, S, 0, 3), (("old", 99, 3),)),
                  Step("cancel", ("old",), removed=2),
                  Step("last", ("done", M, S, 0, 4), (("later", 99, 4),))])
    return steps


def cancel_stream(depth, count, seed, levels=1):
    """Restore depth after each measured deletion, keeping target selection untimed."""
    rng = Random(seed)
    queues = [[] for _ in range(levels)]
    steps = []
    for i in range(depth):
        queues[i % levels].append(f"m{i}")
        steps.append(Step("setup", (f"m{i}", L, B, 100 + i % levels, 1)))
    for i in range(count):
        level = rng.randrange(levels)
        queue = queues[level]
        position = ("head", "middle", "tail", "random")[i % 4]
        at = {"head": 0, "middle": len(queue)//2, "tail": -1, "random": rng.randrange(len(queue))}[position]
        key = queue.pop(at)
        steps.append(Step(position, (key,), removed=1))
        if i in (0, count - 1):
            steps.extend([Step("reject_repeat", (key,)), Step("reject_unknown", ("unknown",))])
        queue.append(f"r{i}")
        steps.append(Step("replace", (f"r{i}", L, B, 100 + level, 1)))
    return steps


def sweep(n, levels, extra, kind):
    steps = [Step("setup", (f"m{i}", L, S, 100 + i % levels, 1)) for i in range(n)]
    fills = tuple((f"m{i}", 100 + i % levels, 1) for i in range(min(n, n + extra)))
    price = 0 if kind is M else 100 + levels
    steps.append(Step("sweep", ("s", kind, B, price, n + extra), fills,
                      expired=max(extra, 0) if kind is M else 0))
    return steps


def check_structured(steps):
    """Hand-planned fills, independent per-ID quantities and full final storage audit."""
    from exchange.randomized_runner import Account, Audit

    audit = Audit()
    book = audit.book
    for step in steps:
        key = step.args[0]
        if step.rejected:
            before = deepcopy(vars(book))
            records = book._orders.copy()
            try:
                book.cancel_order(key)
            except ValueError:
                assert before == vars(book)
                assert all(book._orders[k] is v for k, v in records.items())
                continue
            raise AssertionError(f"unexpected cancellation: {key}")

        result = execute(book, step.args)
        assert result.order_id == key
        if step.removed:
            account = audit.accounts[key]
            assert result.cancelled_quantity == account.left == step.removed
            assert result.status is OrderStatus.CANCELLED
            account.cancelled = step.removed
        else:
            row = Account(*step.args, len(audit.accounts) + 1)
            audit.accounts[key] = row
            audit.counts["accepted_qty"] += row.original
            assert len(result.trades) == len(step.fills)
            for trade, (maker, price, qty) in zip(result.trades, step.fills):
                assert (trade.incoming_order_id, trade.resting_order_id, trade.price, trade.quantity) == (
                    key, maker, price, qty)
                resting = audit.accounts[maker]
                assert resting.left >= qty > 0 and resting.price == price
                resting.executed += qty
                row.executed += qty
                audit.counts["shares"] += qty
            row.expired = step.expired
            assert (result.remaining_quantity, result.expired_quantity, result.status) == (
                row.left, step.expired, row.status)
        if step.label in ("partial", "drain", "promote", "sweep", "recreate", "last", "later"):
            audit.check()
        if step.label == "later":
            assert list(book.bids[99]) == ["old", "later"]
            assert book.get_order("old").remaining_quantity == 5
            assert book.get_order("old").arrival_sequence == 1
            assert book.get_order('old').side is B and book.get_order('old').price == 99
            assert book.get_order('later').arrival_sequence == len(steps) - 3
        if step.label == "drain":
            assert not book.bids and not book.asks
        if step.label == "promote":
            assert len(book.bids or book.asks) == len(audit.accounts) - 2
    audit.check()
    return {"events": len(steps), "orders": len(audit.accounts), "shares": audit.counts["shares"],
            "active": len(book._queued_ids), "levels": len(book._bids) + len(book._asks)}


def summary(samples):
    """Nearest-rank percentiles of nanosecond samples; report in microseconds."""
    values = sorted(samples)
    n = len(values)
    elapsed = sum(values)
    return [n, elapsed / 1e9, n * 1e9 / elapsed, elapsed / (n * 1000),
            *(values[ceil(p * n / 100) - 1] / 1000 for p in (50, 95, 99, 100))]


def time_events(steps):
    """Sample API calls alone, retaining a result through the end timestamp."""
    samples = defaultdict(list)
    book = OrderBook()
    started = clock()
    for step in steps:
        args = step.args
        op = book.cancel_order if len(args) == 1 else book.submit_order
        start = clock()
        try:
            result = op(*args)
        except ValueError:
            duration = clock() - start
            if not (step.rejected or step.label in ("unknown", "repeat", "invalid", "duplicate")):
                raise
        else:
            duration = clock() - start
            del result
        samples[step.label].append(duration)
    wall = clock() - started
    samples["all"] = [ns for group in samples.values() for ns in group]
    samples["loop_wall"] = [wall]
    return samples


def probe(fn, count):
    samples = []
    for _ in range(count):
        start = clock()
        value = fn()
        samples.append(clock() - start)
        del value
    return samples


def prices(n, side, attempts):
    """Use the opposite price scan on every non-crossing insertion."""
    book = OrderBook()
    for i in range(n):
        book.submit_order(f"p{i}", L, side, 100 + i, 1)
    lookup = book.best_bid if side is B else book.best_ask
    price = 101 + n if side is B else 99
    other = S if side is B else B
    assert lookup() == (99 + n if side is B else 100)
    samples = {"best": probe(lookup, attempts)}
    orders = [(f"i{i}", L, other, price, 1) for i in range(attempts)]
    calls = []
    for args in orders:
        start = clock()
        result = book.submit_order(*args)
        calls.append(clock() - start)
        assert result.remaining_quantity == 1
    samples["opposite_limit"] = calls
    return samples


def populate(n, period):
    book = OrderBook()
    for i in range(n):
        if period and i % period == 0:
            book.submit_order(f"id{i}", L, B, 100 + (i // period) % 10, 1)
        else:
            book.submit_order(f"id{i}", M, B, 0, 1)
    return book


def snapshots(n):
    book = populate(n, 10)

    def open_lines():
        return [f"OPEN {r.order_id} {r.side.value} {r.price} {r.remaining_quantity}"
                for r in book.orders.values() if r.status is OrderStatus.RESTING]

    return {"lookup": probe(lambda: book.get_order("id0"), 500),
            "depth": probe(lambda: book.bids, 20),
            "reserved": probe(lambda: book.seen_ids, 5),
            "registry": probe(lambda: book.orders, 3),
            "OPEN": probe(open_lines, 3)}


def memory(n, period):
    """Start tracing after imports. Sample live book before allocating any snapshots."""
    gc.collect()
    tracemalloc.start()
    try:
        baseline = tracemalloc.get_traced_memory()[0]
        book = populate(n, period)
        gc.collect()
        retained, peak = tracemalloc.get_traced_memory()
        active = len(book._queued_ids)
        levels = len(book._bids)
        assert len(book._orders) == len(book._seen_ids) == n
        assert active == ((n + period - 1) // period if period else 0)
        snapshot = book.orders
        copied = tracemalloc.get_traced_memory()[0] - retained
        del snapshot
        del book
        gc.collect()
        residual = tracemalloc.get_traced_memory()[0] - baseline
        return [n, active, n - active, levels, retained - baseline, peak - baseline,
                copied, residual, tracemalloc.get_tracemalloc_memory()]
    finally:
        tracemalloc.stop()


def temporary_memory(n, event_count, seed):
    """Separate generated inputs and retained trade results from the persistent book."""
    gc.collect()
    tracemalloc.start()
    try:
        start = tracemalloc.get_traced_memory()[0]
        steps = list(mixed(event_count, seed))
        inputs = tracemalloc.get_traced_memory()[0] - start
        del steps
        gc.collect()
        book = populate(n, 1)
        tracemalloc.reset_peak()
        result = book.submit_order("sweep", M, S, 0, n)
        assert len(result.trades) == n
        live, high = tracemalloc.get_traced_memory()
        del result
        gc.collect()
        after = tracemalloc.get_traced_memory()[0]
        return {"n": n, "events": event_count, "inputs": inputs, "result": live - after,
                "transient_peak_above_final": high - after}
    finally:
        tracemalloc.stop()


def timing(sample, repetitions, warmup):
    """Each invocation constructs an independent book for the same prebuilt plan."""
    if tracemalloc.is_tracing():
        raise RuntimeError("disable tracing for timings")
    for _ in range(warmup):
        sample()
    results = defaultdict(list)
    for _ in range(repetitions):
        gc.collect()
        for name, values in sample().items():
            results[name].append(summary(values))
    return dict(results)


def suite(args):
    start = clock()
    output = {"config": vars(args), "python": sys.version, "platform": platform.platform(),
              "gc": gc.isenabled(), "cases": {}, "memory": []}
    cases = output["cases"]

    def measured(label, sample, checked=None):
        cases[label] = {"verified": checked, "timings": timing(sample, args.repetitions, args.warmup)}
        print(label, "completed", file=sys.stderr, flush=True)

    def run(label, plan):
        checked = check_structured(plan)
        measured(label, lambda: time_events(plan), checked)

    if args.workload in ("all", "mixed"):
        steps = list(mixed(args.events, args.seed))
        checked = check_mixed(steps)
        measured("mixed", lambda: time_events(steps), checked)
        del steps
    if args.workload in ("all", "life"):
        run("life", lifetime(max(10000, args.depth)))
    for n in args.depths or DEPTHS:
        for side in (B, S):
            if args.workload in ("all", "fifo"):
                run(f"fifo-{side.value}-{n}", fifo(n, side))
            if args.workload in ("all", "wide"):
                run(f"wide-{side.value}-{n}", wide(n, side))
                measured(f"lookup-{side.value}-{n}", lambda: prices(n, side, 200))
        if args.workload in ("all", "cancel"):
            run(f"cancel-{n}", cancel_stream(n, args.cancels, args.seed))
    if args.workload in ("all", "cancel"):
        run("distributed", cancel_stream(args.depth, args.depth, args.seed, 100))
    if args.workload in ("all", "sweep"):
        for levels in (1, args.depth):
            for delta, kind in [(-1, M), (0, M), (1, M), (1, L)]:
                run(f"sweep-{levels}-{kind.value}-{delta}", sweep(args.depth, levels, delta, kind))
    if args.workload in ("all", "history"):
        for n in HISTORY:
            measured(f"history-{n}", lambda: snapshots(n))
    if args.workload in ("all", "memory"):
        for n in HISTORY:
            for period in (0, 10, 1):
                output["memory"].append(memory(n, period))
        output["temp"] = temporary_memory(args.depth, args.events, args.seed)
    output["seconds"] = (clock() - start) / 1e9
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload", choices=("all", "mixed", "fifo", "wide", "cancel",
                                               "life", "sweep", "history", "memory"), default="all")
    parser.add_argument("--events", type=int, default=100000, help="Mixed stream length")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--depth", type=int, default=10000, help="Sweep, distributed cancel and memory probe size")
    parser.add_argument("--depths", nargs="+", type=int, help="FIFO, wide and cancellation sizes")
    parser.add_argument("--cancels", type=int, default=2500, help="Successful deletes per fixed depth")
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if min(args.events, args.repetitions, args.cancels) < 1 or args.warmup < 0 or args.depth < 100:
        parser.error("positive counts, nonnegative warmup and depth >= 100 required")
    if args.depths and min(args.depths) < 4:
        parser.error("FIFO and price grids require at least four makers")
    if not __debug__:
        parser.error("correctness assertions must be enabled")
    print(json.dumps(suite(args), indent=2))


if __name__ == "__main__":
    main()
