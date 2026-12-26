"""Breadth-first bounded API verification. Run python exchange/exhaustive_runner.py --help."""

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field, replace
from itertools import product
from pathlib import Path
import sys
from time import perf_counter
import traceback

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exchange.differential_runner import Production, RULES, compare, production_state, reference_state
from exchange.models import OrderType, Side
from exchange.tests.support.reference_book import Event, Outcome, ReferenceBook


@dataclass(frozen=True)
class Domain:
    name: str
    actions: tuple[Event, ...]
    depth: int

    def __post_init__(self):
        # Numeric equality would collapse False and 0, which are separate API calls.
        signatures = {(e.kind, e.key, e.side, type(e.price), e.price, type(e.qty), e.qty)
                      for e in self.actions}
        if self.depth < 1 or not self.actions or len(signatures) != len(self.actions):
            raise ValueError("Require a positive depth and distinct, nonempty action alphabet")
        if any(e.key == "@" for e in self.actions):
            if any(e.key in {f"o{i}" for i in range(1, self.depth + 1)} for e in self.actions):
                raise ValueError("Explicit IDs must not collide with fresh IDs")

    @property
    def expected(self):
        return sum(len(self.actions) ** i for i in range(1, self.depth + 1))

    def alphabet(self, index):
        return tuple(replace(e, key=f"o{index}") if e.key == "@" else e for e in self.actions)


def grid(ids, prices, quantities, markets, cancel=False):
    limits = [Event("L", key, side, p, q) for key, side, p, q in product(ids, "BS", prices, quantities)]
    sweeps = [Event("M", key, side, 0, q) for key, side, q in product(ids, "BS", markets)]
    return tuple(limits + sweeps + ([Event("X", key) for key in ids] if cancel else []))


BASE = Event("L", "Z", "B", 100, 1)
INVALID = (
    Event("L", "A", "B", 100, 1), Event("L", "B", "S", 100, 1), Event("X", "A"), Event("X", "B"),
    replace(BASE, side="?"), replace(BASE, kind="?"),
    *(replace(BASE, price=p) for p in (0, -1, 100.0, True)),
    *(replace(BASE, qty=q) for q in (0, -1, 1.0, False)),
    Event("M", "Z", "S", 1, 1),
)
DOMAINS = {
    "A": Domain("A", grid(("@",), (99, 100), (1, 2), (1, 2)), 4),
    "B": Domain("B", grid(("@",), (100,), (1, 2), (2,)), 5),
    "C": Domain("C", grid(("A", "B"), (100,), (1,), (2,), True), 4),
    "D": Domain("D", INVALID, 4),
    "E": Domain("E", grid(("@",), (99, 100, 101), (1,), (3,)), 5),
}


class API(Production):
    def process(self, event):
        # Preserve malformed fields: enum construction must not reject on the book's behalf.
        if event.kind not in ("L", "M", "X") or (event.kind != "X" and event.side not in ("B", "S")):
            try:
                kind = {"L": OrderType.LIMIT, "M": OrderType.MARKET}.get(event.kind, event.kind)
                side = {"B": Side.BUY, "S": Side.SELL}.get(event.side, event.side)
                return self.book.submit_order(event.key, kind, side, event.price, event.qty)
            except ValueError:
                return Outcome(event.key, "REJECT")
        return super().process(event)


@dataclass
class Report:
    domain: Domain
    counts: Counter = field(default_factory=Counter)
    depths: Counter = field(default_factory=Counter)
    peak_frontier: int = 1

    @property
    def complete(self):
        return self.counts["transitions"] == self.domain.expected

    def observe(self, event, result, prior, state, index):
        c = self.counts
        self.depths[index] += 1
        c["transitions"] += 1
        if result.status == "REJECT":
            c["reject_cancel" if event.kind == "X" else "reject_submit"] += 1
        elif event.kind == "X":
            c["cancel"] += 1
        else:
            c["submit"] += 1
        c["trades"] += len(result.fills)
        c["partial"] += sum(maker in state["membership"] for _, maker, _, _ in result.fills)
        c["partial_incoming"] += bool(result.fills and (result.resting or result.expired))
        c["expiry"] += bool(result.expired)
        c["sweeps"] += len({fill[2] for fill in result.fills}) > 1
        lost = len(prior["levels"].keys() - state["levels"].keys())
        c["exhausted"] += lost
        c["drained_by_fill"] += lost if result.fills else 0
        c["max_queue"] = max(c["max_queue"], max(map(len, state["levels"].values()), default=0))
        c["max_active"] = max(c["max_active"], len(state["membership"]))
        c["max_levels"] = max(c["max_levels"], len(state["levels"]))


def invariants(ref, state, prior, event, result):
    """Cross-check the agreed snapshot against the input log and separate accounting."""
    ref.check()
    bid, ask = state["best"]
    assert bid is None or ask is None or bid < ask, "uncrossed prices"
    history = state["history"]
    identities = [row[:5] for row in prior["history"]]
    if event.kind != "X" and result.status != "REJECT":
        identities.append((event.key, event.kind, event.side, event.price, len(identities) + 1))
    assert [row[:5] for row in history] == identities, "immutable accepted identity"
    assert len(history) == len(state["reserved"]) == state["sequence"] - 1, "reserved IDs"
    for seq, (key, kind, side, price, arrival, status, qty) in enumerate(history, 1):
        assert arrival == seq and key in state["reserved"], "arrival and reservation"
        assert type(qty) is int and status != "PENDING", "completed lifecycle"
        if status == "RESTING":
            assert kind == "L" and qty > 0, "only positive limit remainders rest"
        else:
            assert status in ("FILLED", "EXPIRED", "CANCELLED") and qty == 0, "terminal remainder"
    queues = state["levels"]
    members = []
    for (side, price), queue in queues.items():
        assert queue and price > 0, "empty or invalid level"
        assert [r[0] for r in history if r[2:4] == (side, price) and r[5] == "RESTING"] == queue, "FIFO"
        members.extend(queue)
    assert len(members) == len(set(members)), "duplicate queue membership"
    assert set(members) == state["membership"] == {r[0] for r in history if r[5] == "RESTING"}, "active IDs"


class Mismatch(AssertionError):
    def __init__(self, domain, prefix, rule, left, right, ref, prod, prior, location):
        self.prefix = prefix
        self.rule = rule
        super().__init__(
            f"FAIL domain={domain!r}\nfirst failing event={len(prefix)} input={prefix[-1]!r}\n"
            f"prefix={prefix!r}\nrule={rule}: {RULES.get(rule, 'storage and conservation invariants')}\n"
            f"reference result={left!r}\nproduction result={right!r}\n"
            f"pre states={prior!r}\nreference post={vars(ref)!r}\nproduction post={vars(prod.book)!r}\n"
            f"location={location}\nCheck the specification, both engines and adapter before attribution."
        )


def transition(domain, prefix, ref, prod, prior_ref, prior_prod):
    event = prefix[-1]
    left = right = None
    location = "exchange/differential_runner.py:compare"
    try:
        records = prod.book._orders.copy()
        left = ref.process(event)
        if left.status == "REJECT":
            before = deepcopy(vars(prod.book))
        right = prod.process(event)
        expected, actual = reference_state(ref), production_state(prod)
        rule = compare(left, right, expected, actual, prior_ref, prior_prod)
        if left.status == "REJECT":
            if (expected != prior_ref or actual != prior_prod or vars(prod.book) != before
                    or any(prod.book._orders.get(k) is not row for k, row in records.items())):
                rule = "rejection atomicity"
        if not rule:
            invariants(ref, actual, prior_prod, event, left)
    except Exception as exc:
        rule = f"{type(exc).__name__}: {exc}"
        location = traceback.format_exc()
    if rule:
        raise Mismatch(domain, prefix, rule, left, right, ref, prod, (prior_ref, prior_prod), location)
    return left, expected, actual


def explore(domain, budget=None, factory=API, visit=None):
    """Expand each nonempty prefix once, shortest first. Never merge equal states."""
    if not __debug__:
        raise RuntimeError("Invariant verification requires Python assertions enabled")
    report = Report(domain)
    root, engine = ReferenceBook(), factory()
    frontier = [((), root, engine)]
    for index in range(1, domain.depth + 1):
        following = []
        actions = domain.alphabet(index)
        for prefix, ref, prod in frontier:
            prior_ref, prior_prod = reference_state(ref), production_state(prod)
            for action in actions:
                if budget is not None and report.counts["transitions"] >= budget:
                    return report
                child_ref, child_prod = deepcopy((ref, prod))
                path = prefix + (action,)
                result, _, actual = transition(domain, path, child_ref, child_prod, prior_ref, prior_prod)
                report.observe(action, result, prior_prod, actual, index)
                if visit is not None:
                    visit(path, child_ref, child_prod)
                if index < domain.depth:
                    following.append((path, child_ref, child_prod))
        report.peak_frontier = max(report.peak_frontier, len(following))
        frontier = following
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["all", *DOMAINS], default="all")
    parser.add_argument("--depth", type=int)
    parser.add_argument("--budget", type=int, help="Maximum verified transitions per profile")
    parser.add_argument("--actions", help="Semicolon-separated API events, e.g. 'L @ B 99 1;M @ S 0 2;X A'")
    parser.add_argument("--prices", type=int, nargs="+")
    parser.add_argument("--quantities", type=int, nargs="+")
    parser.add_argument("--ids", nargs="+", help="Use @ for a fresh positional ID, or supply fixed tokens")
    args = parser.parse_args()
    if args.depth is not None and args.depth < 1 or args.budget is not None and args.budget < 0:
        parser.error("depth must be positive and budget nonnegative")
    custom = args.prices or args.quantities or args.ids
    if args.actions and custom:
        parser.error("choose either --actions or grid options")
    if args.actions or custom:
        if args.profile == "all":
            parser.error("choose a single base profile for a custom domain")
        if args.actions:
            actions = []
            for item in args.actions.split(";"):
                fields = item.split()
                if len(fields) == 2 and fields[0] == "X":
                    actions.append(Event("X", fields[1]))
                elif len(fields) == 5 and fields[0] != "X":
                    actions.append(Event(*fields[:3], int(fields[3]), int(fields[4])))
                else:
                    parser.error("expected X id or kind id side price quantity")
        else:
            ids = args.ids or ["@"]
            quantities = args.quantities or [1, 2]
            actions = grid(ids, args.prices or [99, 100], quantities, quantities, "@" not in ids)
        domains = [Domain(args.profile + "-custom", tuple(actions), args.depth or DOMAINS[args.profile].depth)]
    else:
        domains = [replace(d, depth=args.depth or d.depth) for d in DOMAINS.values()
                   if args.profile in ("all", d.name)]
    total = 0
    for domain in domains:
        start = perf_counter()
        report = explore(domain, args.budget)
        label = "PASS" if report.complete else "INCOMPLETE"
        print(domain.name, label, "alphabet", len(domain.actions), "depth", domain.depth,
              "expected", domain.expected, "actual", sum(report.depths.values()),
              dict(report.counts), "peak frontier", report.peak_frontier,
              f"{perf_counter() - start:.3f}s", flush=True)
        if not report.complete:
            return 2
        total += report.counts["transitions"]
    print("Completed transitions:", total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
