"""Deterministic API campaigns. Run from the repository root with --help."""

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from random import Random
import sys
from time import perf_counter
import traceback

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exchange.models import OrderStatus, OrderType, Side
from exchange.order_book import OrderBook


PROFILES = ("balanced", "buy-heavy", "sell-heavy", "fifo", "sparse",
            "cancel-heavy", "market-heavy", "invalid-heavy", "large", "exhaustion")
LIMIT, MARKET = OrderType.LIMIT, OrderType.MARKET
BUY, SELL = Side.BUY, Side.SELL
# Each event is the argument tuple to submit_order, or a one-element cancel tuple.
Event = tuple[str, OrderType, Side, int, int] | tuple[str]


@dataclass
class Account:
    key: str
    kind: OrderType
    side: Side
    price: int
    original: int
    sequence: int
    executed: int = 0
    cancelled: int = 0
    expired: int = 0

    @property
    def left(self) -> int:
        return self.original - self.executed - self.cancelled - self.expired

    @property
    def status(self) -> OrderStatus:
        if self.cancelled:
            return OrderStatus.CANCELLED
        if self.expired:
            return OrderStatus.EXPIRED
        return OrderStatus.RESTING if self.left else OrderStatus.FILLED


def generate(rng: Random, profile: str, index: int, accounts: dict[str, Account]) -> Event:
    """Choose from accepted records in registration order, never from a set."""
    key = f"o{index}"
    live = [a for a in accounts.values() if a.left]
    roll = rng.randrange(100)
    invalid = 58 if profile == "invalid-heavy" else 10
    if roll < invalid:
        cancelled = [a.key for a in accounts.values() if a.cancelled]
        duplicate = rng.choice(list(accounts)) if accounts else ""
        return rng.choice([
            ("unknown",), (rng.choice(cancelled) if cancelled else "unknown",),
            (duplicate, LIMIT, BUY, 101, 2), (key, LIMIT, SELL, 0, 4),
            (key, MARKET, BUY, 1, 4), (key, LIMIT, BUY, 99, False),
            ("bad id", LIMIT, SELL, 100, 2), (key, LIMIT, BUY, 99, -1),
        ])
    if live and roll < invalid + (52 if profile == "cancel-heavy" else 13):
        return (rng.choice(live).key,)

    center = 10**24 if profile == "large" else 1000
    step = 97 if profile == "sparse" else 1
    qty = rng.randint(1, 25) + (10**22 if profile == "large" else 0)
    side = BUY if rng.randrange(100) < {"buy-heavy": 82, "sell-heavy": 18}.get(profile, 50) else SELL
    if profile == "exhaustion":
        if live:
            return key, MARKET, SELL if live[0].side is BUY else BUY, 0, sum(a.left for a in live) + 1
        return key, LIMIT, side, center, qty

    market = rng.randrange(100) < (78 if profile == "market-heavy" else 20)
    if live and (market or rng.randrange(100) < 35):
        if profile not in ("buy-heavy", "sell-heavy") or market:
            side = SELL if rng.choice(live).side is BUY else BUY
    opposite = [a for a in live if a.side is not side]
    direction = 1 if side is BUY else -1
    width = 100 if profile == "sparse" else 5
    price = center - direction * step * rng.randint(1, width)
    if profile == "fifo":
        price = center - direction
        if len(live) < 5:
            market = False
        elif rng.randrange(3) == 0:
            market = True
    if opposite:
        head = min(opposite, key=lambda a: (direction * a.price, a.sequence))
        if market or (profile != "fifo" and rng.randrange(100) < 52):
            price = head.price + direction * rng.choice([0, 0, step, 3 * step])
            qty = rng.choice([1, max(1, head.left // 2), head.left, qty,
                              sum(a.left for a in opposite) + rng.randrange(2)])
        if market:
            return key, MARKET, side, 0, qty
    return key, LIMIT, side, price, qty


def valid(event: Event, accounts: dict[str, Account]) -> bool:
    key = event[0]
    if type(key) is not str or key.split() != [key]:
        return False
    if len(event) == 1:
        return key in accounts and accounts[key].left > 0
    _, kind, side, price, qty = event
    return (key not in accounts and type(kind) is OrderType and type(side) is Side
            and type(price) is int and type(qty) is int and qty > 0
            and (price > 0 if kind is LIMIT else price == 0))


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: actual={actual!r}, expected={expected!r}")


class Audit:
    """Check execution reports against original inputs and independent share balances."""

    def __init__(self):
        self.book = OrderBook()
        self.accounts: dict[str, Account] = {}
        self.counts = Counter()
        self.actual = None
        self.prior_levels = set()

    def step(self, event: Event):
        self.actual = None
        self.counts["events"] += 1
        key = event[0]
        cancel = len(event) == 1
        accepted = valid(event, self.accounts)
        if not accepted:
            before = deepcopy(vars(self.book))
            originals = self.book._orders.copy()
        try:
            self.actual = self.book.cancel_order(key) if cancel else self.book.submit_order(*event)
        except ValueError as error:
            self.actual = str(error)
            equal("expected valid event to succeed", accepted, False)
            equal("atomic rejection", vars(self.book), before)
            for name, record in originals.items():
                equal("registry identity", self.book._orders[name] is record, True)
            self.counts["reject_cancel" if cancel else "reject_submit"] += 1
            if cancel:
                if key not in self.accounts:
                    self.counts["unknown"] += 1
                elif self.accounts[key].cancelled:
                    self.counts["repeat_cancel"] += 1
            elif key in self.accounts:
                self.counts["duplicates"] += 1
        else:
            equal("expected rejection", accepted, True)
            equal("result ID", self.actual.order_id, key)
            if cancel:
                account = self.accounts[key]
                equal("cancel remainder", self.actual.cancelled_quantity, account.left)
                equal("cancel status", self.actual.status, OrderStatus.CANCELLED)
                account.cancelled = account.left
                self.counts["cancels"] += 1
            else:
                self.account_submission(event)
        self.check()
        return self.actual

    def account_submission(self, event):
        key, kind, side, price, qty = event
        incoming = Account(*event, len(self.accounts) + 1)
        # Rank pre-event liquidity by price and original sequence, independent of queues.
        sign = 1 if side is BUY else -1
        eligible = sorted(
            (a for a in self.accounts.values() if a.left and a.side is not side
             and (kind is MARKET or sign * (a.price - price) <= 0)),
            key=lambda a: (sign * a.price, a.sequence),
        )
        self.accounts[key] = incoming
        self.counts["limits" if kind is LIMIT else "markets"] += 1
        self.counts[f"{kind.name.lower()}_{side.name.lower()}"] += 1
        self.counts["buy" if side is BUY else "sell"] += 1
        self.counts["accepted_qty"] += qty
        fills = self.actual.trades
        for index, trade in enumerate(fills):
            equal("eligible liquidity", index < len(eligible) and incoming.left > 0, True)
            maker = eligible[index]
            amount = min(maker.left, incoming.left)
            equal("price-time and size", (trade.incoming_order_id, trade.resting_order_id,
                                         trade.price, trade.quantity), (key, maker.key, maker.price, amount))
            equal("positive integer execution", type(trade.quantity) is int and type(trade.price) is int
                  and trade.price > 0 and trade.quantity > 0, True)
            maker.executed += amount
            incoming.executed += amount
            self.counts["trades"] += 1
            self.counts["shares"] += amount
            self.counts["value"] += amount * maker.price
            if maker.left:
                self.counts["partial_maker"] += 1
            else:
                self.counts["filled"] += 1
                if index + 1 == len(eligible) or eligible[index + 1].price != maker.price:
                    self.counts["exhausted"] += 1
        equal("no missed fill", incoming.left == 0 or len(fills) == len(eligible), True)
        if len({trade.price for trade in fills}) > 1:
            self.counts["multi_level"] += 1
        if kind is LIMIT and any(t.price == price for t in fills):
            self.counts["exact_cross"] += 1
        if fills and incoming.left:
            self.counts["partial_incoming"] += 1
        if kind is MARKET and incoming.left:
            incoming.expired = incoming.left
            self.counts["expired"] += 1
        elif not incoming.left:
            self.counts["filled"] += 1
        else:
            level = (side, price)
            if not fills:
                self.counts["non_crossing"] += 1
            if not any(a is not incoming and a.left and (a.side, a.price) == level
                       for a in self.accounts.values()):
                if level in self.prior_levels:
                    self.counts["recreated"] += 1
                self.prior_levels.add(level)
        equal("incoming outcome", (self.actual.status, self.actual.remaining_quantity,
                                   self.actual.expired_quantity),
              (incoming.status, incoming.left, incoming.expired))

    def check(self):
        book = self.book
        records = book.orders
        equal("reserved IDs", book.seen_ids, set(self.accounts))
        equal("registry", list(records), list(self.accounts))
        equal("next sequence", book.next_arrival_sequence, len(records) + 1)
        active = set()
        executed = cancelled = expired = outstanding = 0
        for key, a in self.accounts.items():
            record = records[key]
            equal(f"identity {key}", (record.order_id, record.order_type, record.side,
                                     record.price, record.arrival_sequence),
                  (a.key, a.kind, a.side, a.price, a.sequence))
            equal(f"lifecycle {key}", (record.status, record.remaining_quantity), (a.status, a.left))
            equal(f"quantity type {key}", type(record.remaining_quantity), int)
            equal(f"conservation {key}", a.executed + a.cancelled + a.expired + record.remaining_quantity,
                  a.original)
            if a.left:
                equal("live positive limit", a.left > 0 and a.kind is LIMIT, True)
                active.add(key)
            executed += a.executed
            cancelled += a.cancelled
            expired += a.expired
            outstanding += record.remaining_quantity
        equal("two-sided execution", executed, 2 * self.counts["shares"])
        equal("global conservation", self.counts["accepted_qty"],
              2 * self.counts["shares"] + cancelled + expired + outstanding)
        queued = set()
        for side, levels, best, extreme in ((BUY, book.bids, book.best_bid(), max),
                                            (SELL, book.asks, book.best_ask(), min)):
            prices = [a.price for a in self.accounts.values() if a.left and a.side is side]
            equal("best price", best, extreme(prices, default=None))
            for price, queue in levels.items():
                equal("nonempty positive level", bool(queue) and type(price) is int and price > 0, True)
                previous = 0
                for key in queue:
                    equal("unique membership", key in queued, False)
                    queued.add(key)
                    order = records[key]
                    equal("side and level", (order.side, order.price), (side, price))
                    equal("FIFO", order.arrival_sequence > previous, True)
                    previous = order.arrival_sequence
        equal("resting membership", queued, active)
        equal("membership index", book._queued_ids, active)
        bid, ask = book.best_bid(), book.best_ask()
        equal("uncrossed", bid is None or ask is None or bid < ask, True)

def signature(error):
    frame = traceback.extract_tb(error.__traceback__)[-1]
    return type(error).__name__, frame.filename, frame.lineno, str(error).split(": actual=")[0]


def minimize(events, failure):
    """Delete chunks in deterministic order, keeping only the same failure site and check."""
    size = len(events) // 2
    while size:
        start = 0
        while start < len(events):
            candidate = events[:start] + events[start + size:]
            trial = Audit()
            try:
                for event in candidate:
                    trial.step(event)
            except Exception as error:
                if signature(error) == failure:
                    events = candidate
                    continue
            start += size
        size //= 2
    return events


def campaign(seed: int, profile: str, events: int, *, trace=False):
    """Run one independent sequence. Retain full evidence only when requested or failing."""
    rng = Random(seed)
    audit = Audit()
    prefix = []
    history = []
    for index in range(1, events + 1):
        event = generate(rng, profile, index, audit.accounts)
        prefix.append(event)
        before = (audit.book.bids, audit.book.asks, audit.book.next_arrival_sequence)
        try:
            result = audit.step(event)
        except Exception as error:
            audit.counts["violations"] += 1
            failure = signature(error)
            reduced = minimize(prefix, failure)
            raise AssertionError(
                f"seed={seed} profile={profile} event={index} input={event!r}\n"
                f"prefix={prefix!r}\npre-event bids, asks, sequence={before!r}\n"
                f"pre-event ledger={audit_previous(prefix[:-1])!r}\n"
                f"actual={audit.actual!r}\ncheck={failure}: {error}\n"
                f"reduced prefix={reduced!r}\n"
                f"python exchange/randomized_runner.py --seed {seed} --profile {profile} "
                f"--sequences 1 --events {index}"
            ) from error
        if trace:
            history.append((event, result))
    return audit, history


def audit_previous(events):
    audit = Audit()
    for event in events:
        audit.step(event)
    return audit.accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--sequences", type=int, default=10)
    parser.add_argument("--events", type=int, default=100)
    parser.add_argument("--profile", choices=("all", *PROFILES), default="all")
    args = parser.parse_args()
    if args.sequences < 1 or args.events < 1:
        parser.error("sequence and event counts must be positive")
    start = perf_counter()
    totals = Counter(violations=0)
    distribution = Counter()
    for i in range(args.sequences):
        profile = PROFILES[i % len(PROFILES)] if args.profile == "all" else args.profile
        audit, _ = campaign(args.seed + i, profile, args.events)
        distribution[profile] += 1
        totals.update(audit.counts)
    print(f"Seeds {args.seed}..{args.seed + args.sequences - 1}, {args.events} events each")
    print("Sequences:", dict(distribution))
    print("Counts:", dict(sorted(totals.items())))
    print(f"Elapsed: {perf_counter() - start:.3f}s")


if __name__ == "__main__":
    main()
