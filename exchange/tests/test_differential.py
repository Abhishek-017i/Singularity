"""Hand-derived checks of the oracle, followed by short differential runs."""

import csv
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from exchange.tests.support.reference_book import Event, Outcome, ReferenceBook, render
from exchange.differential_runner import PROFILES, Production, campaign, cli_case


def test_worksheet_predictions():
    model = ReferenceBook()
    expected = [
        "REST A 102 4", "REST B 101 3", "REST C 101 5", "REST D 99 6",
        "FILL E B 101 3\nFILL E C 101 3", "CANCEL C 2",
        "FILL F A 102 4\nEXPIRE F 2", "REST G 99 2",
        "FILL H D 99 6\nFILL H G 99 1", "REJECT D",
    ]
    with (Path(__file__).parents[1] / "worksheet.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 10
    commands = []
    for row in rows:
        commands.append(row["input"])
        kind, key, *args = row["input"].split()
        event = Event(kind, key) if kind == "X" else Event(kind, key, args[0], int(args[1]), int(args[2]))
        model.process(event)
        model.check()
        for side, field in (("B", "bids_after"), ("S", "asks_after")):
            live = [r for r in model.active if r.event.side == side]
            live.sort(key=lambda r: r.event.price, reverse=side == "B")
            assert ("; ".join(f"{r.event.key}:{r.left}@{r.event.price}" for r in live)
                    or "EMPTY") == row[field]
        assert model.shares == int(list(row.values())[-1])
    assert (model.shares, model.value) == (17, 1707)
    assert model.open_lines() == ["OPEN G B 99 1"]
    assert render("\n".join(commands).encode()) == (
        ("\n".join(expected + model.open_lines()) + "\n").encode(), b"")


def test_hand_calculated_priority_expiration_and_cancellation():
    model = ReferenceBook()
    for key, price, amount in [("Z", 13, 4), ("A", 11, 2), ("B", 11, 5)]:
        assert model.process(Event("L", key, "S", price, amount)) == Outcome(key, "RESTING", resting=amount)
        model.check()
    assert model.process(Event("L", "Q", "B", 11, 4)) == Outcome(
        "Q", "FILLED", (("Q", "A", 11, 2), ("Q", "B", 11, 2)))
    model.check()
    assert model.process(Event("X", "B")) == Outcome("B", "CANCELLED", cancelled=3)
    assert model.process(Event("M", "Y", "B", 0, 6)) == Outcome(
        "Y", "EXPIRED", (("Y", "Z", 13, 4),), expired=2)
    assert (model.shares, model.value) == (8, 96)
    model.check()
    for event in [Event("X", "B"), Event("X", "unknown"), Event("L", "Z", "B", 8, 1),
                  Event("M", "Y", "S", 0, 1), Event("L", "bad", "B", 1, True)]:
        before = deepcopy(vars(model))
        assert model.process(event) == Outcome(event.key, "REJECT")
        assert vars(model) == before
    model.process(Event("L", "bad", "B", 7, 2))
    assert model.history[-1].sequence == 6
    model.check()


def test_hand_calculated_bid_boundary_and_remainder():
    model = ReferenceBook()
    model.process(Event("L", "a", "B", 8, 4))
    model.process(Event("L", "b", "B", 10, 2))
    assert model.process(Event("L", "c", "S", 9, 5)) == Outcome(
        "c", "RESTING", (("c", "b", 10, 2),), resting=3)
    assert model.open_lines() == ["OPEN a B 8 4", "OPEN c S 9 3"]
    model.check()


@pytest.mark.parametrize("profile", PROFILES)
def test_ci_differential(profile):
    assert campaign(200 + PROFILES.index(profile), profile, 60)["events"] == 60


@pytest.mark.parametrize("seed", [0, 1])
def test_cli_differential(seed):
    cli_case(seed, 40)


@pytest.mark.parametrize("fault,field", [
    ("wrong-price", "fills"), ("reverse-fifo", "fills"), ("wrong-size", "fills"),
    ("expire", "expired"), ("cancel", "cancelled"), ("omit", "fills"), ("state", "history"),
])
def test_detector_with_one_fault(fault, field):
    class FaultyAdapter(Production):
        def process(self, event):
            result = super().process(event)
            if fault == "state" and result.resting:
                self.book._orders[event.key].remaining_quantity += 1
            if fault == "cancel" and result.cancelled:
                return replace(result, cancelled=result.cancelled + 1)
            if fault == "expire" and result.expired:
                return replace(result, expired=result.expired + 1)
            if result.fills:
                first, *rest = result.fills
                incoming, maker, price, qty = first
                if fault == "wrong-price":
                    return replace(result, fills=((incoming, maker, price + 1, qty), *rest))
                if fault == "wrong-size":
                    return replace(result, fills=((incoming, maker, price, qty + 1), *rest))
                if fault == "omit":
                    return replace(result, fills=tuple(rest))
                if fault == "reverse-fifo" and rest and first[2] == rest[0][2]:
                    return replace(result, fills=(rest[0], first, *rest[1:]))
            return result

    with pytest.raises(AssertionError) as failure:
        campaign(42, "fifo" if fault == "reverse-fifo" else "balanced", 100, FaultyAdapter)
    message = str(failure.value)
    assert f"first difference={field}:" in message
    for label in ("prefix=", "pre reference=", "pre production=", "reference result=",
                  "production result=", "post reference=", "post production=", "reduced=", "--seed 42"):
        assert label in message
