"""CI-sized deterministic campaigns and metamorphic checks on the public API."""

from dataclasses import replace
from pathlib import Path
from random import Random
import subprocess
import sys

import pytest

from exchange.models import CancellationResult
from exchange.order_book import OrderBook
from exchange.randomized_runner import Audit, BUY, SELL, LIMIT, MARKET, PROFILES, campaign


@pytest.mark.parametrize("profile", PROFILES)
def test_repeatable_campaign(profile):
    first, trace = campaign(42, profile, 60, trace=True)
    second, repeated = campaign(42, profile, 60, trace=True)
    assert trace == repeated
    assert first.counts == second.counts
    assert vars(first.book) == vars(second.book)
    assert first.accounts == second.accounts


def transform(event, rename, scale, offset):
    key = rename(event[0])
    if len(event) == 1:
        return (key,)
    _, kind, side, price, qty = event
    # Keep invalid placeholders invalid, including bool quantities and zero limits.
    if kind is LIMIT and price > 0:
        price += offset
    if type(qty) is int:
        qty *= scale
    return key, kind, side, price, qty


@pytest.mark.parametrize("profile", ["balanced", "fifo", "market-heavy", "cancel-heavy", "large"])
@pytest.mark.parametrize("prefix,scale,offset", [("new-", 1, 0), ("", 7, 0), ("", 1, 137)])
def test_equivalent_workloads(profile, prefix, scale, offset):
    original, history = campaign(83, profile, 80, trace=True)
    transformed = Audit()

    def rename(key):
        return prefix + key if key else key

    for index, (event, expected) in enumerate(history, 1):
        changed = transform(event, rename, scale, offset)
        actual = transformed.step(changed)
        if isinstance(expected, str):
            assert isinstance(actual, str), (profile, index, event)
            continue
        if isinstance(expected, CancellationResult):
            assert actual == replace(expected, order_id=rename(expected.order_id),
                                     cancelled_quantity=expected.cancelled_quantity * scale)
            continue
        trades = tuple(
            replace(t, incoming_order_id=rename(t.incoming_order_id),
                    resting_order_id=rename(t.resting_order_id),
                    price=t.price + offset, quantity=t.quantity * scale)
            for t in expected.trades
        )
        assert actual == replace(expected, order_id=rename(expected.order_id), trades=trades,
                                 remaining_quantity=expected.remaining_quantity * scale,
                                 expired_quantity=expected.expired_quantity * scale), (profile, index, event)
    for key, order in original.book.orders.items():
        assert transformed.book.get_order(rename(key)) == replace(
            order, order_id=rename(key), price=order.price + offset if order.order_type is LIMIT else 0,
            remaining_quantity=order.remaining_quantity * scale,
        )
    assert transformed.counts["value"] == scale * (
        original.counts["value"] + offset * original.counts["shares"]
    )


@pytest.mark.parametrize("profile", ["balanced", "exhaustion", "sparse"])
def test_rejected_insertions_do_not_perturb_subsequent_results(profile):
    original, history = campaign(51, profile, 70, trace=True)
    replay = Audit()
    for index, (event, expected) in enumerate(history):
        if index % 5 == 0:
            assert isinstance(replay.step(("missing",)), str)
            assert isinstance(replay.step((event[0], LIMIT, BUY, 0, 1)), str)
        assert replay.step(event) == expected
    assert vars(replay.book) == vars(original.book)


@pytest.mark.parametrize("side,other", [(BUY, SELL), (SELL, BUY)])
@pytest.mark.parametrize("take", [1, 3, 5, 8, 10, 13])
def test_consecutive_split_preserves_aggregate_depth(side, other, take):
    def consume(parts):
        audit = Audit()
        audit.step(("prior", LIMIT, side, 100, 2))
        for i, qty in enumerate(parts):
            audit.step((f"part{i}", LIMIT, side, 100, qty))
        audit.step(("tail", LIMIT, side, 100, 2))
        result = audit.step(("sweep", MARKET, other, 0, take))
        return (sum(t.quantity for t in result.trades),
                sum(t.quantity * t.price for t in result.trades),
                result.expired_quantity,
                sum(a.left for a in audit.accounts.values()),
                audit.accounts["prior"].left, audit.accounts["tail"].left)
    assert consume([7]) == consume([1, 3, 3])


def test_blank_lines_preserve_raw_stdout(tmp_path):
    _, history = campaign(17, "balanced", 50, trace=True)
    rows = []
    for event, _ in history:
        if len(event) == 1:
            rows.append(f"X {event[0]}")
        else:
            key, kind, side, price, qty = event
            rows.append(f"{kind.value} {key} {side.value} {price} {qty}")
    script = Path(__file__).resolve().parents[1] / "book.py"
    path = tmp_path / "orders.txt"

    def output(data):
        path.write_bytes(data.encode())
        run = subprocess.run([sys.executable, str(script), str(path)], check=True, capture_output=True)
        assert run.stderr == b"" and run.stdout
        return run.stdout

    rng = Random(7)
    padded = "".join("\n" * rng.randint(1, 3) + row + "\n" for row in rows)
    assert output("\n".join(rows)) == output(padded)


def test_injected_bad_execution_is_reported_and_reduced(monkeypatch):
    """A test-only fault proves the oracle observes prices and retains failure evidence."""
    original = OrderBook.submit_order

    def wrong_price(self, *args):
        result = original(self, *args)
        if result.trades:
            first, *rest = result.trades
            return replace(result, trades=(replace(first, price=first.price + 1), *rest))
        return result

    monkeypatch.setattr(OrderBook, "submit_order", wrong_price)
    with pytest.raises(AssertionError) as failure:
        campaign(42, "exhaustion", 30)
    message = str(failure.value)
    for part in ("price-time and size", "expected=", "actual=", "pre-event ledger",
                 "prefix=", "reduced prefix=", "--seed 42 --profile exhaustion", "event="):
        assert part in message
    reduced = message.split("reduced prefix=")[1].splitlines()[0]
    assert reduced.count("OrderType.") == 2
