"""Small CI gates for the bounded runner. Extended campaigns run separately."""

from dataclasses import replace
from itertools import product

import pytest

from exchange.exhaustive_runner import API, DOMAINS, Domain, Mismatch, explore, grid
from exchange.tests.support.reference_book import Event


@pytest.mark.parametrize("name,size,depth,total", [
    ("A", 12, 4, 22620), ("B", 6, 5, 9330), ("C", 10, 4, 11110),
    ("D", 15, 4, 54240), ("E", 8, 5, 37448),
])
def test_declared_bounds_and_every_action(name, size, depth, total):
    domain = DOMAINS[name]
    assert (len(domain.actions), domain.depth, domain.expected) == (size, depth, total)
    short = replace(domain, depth=2)
    observed = []

    def visit(path, ref, prod):
        observed.append(path)

    report = explore(short, visit=visit)
    assert report.complete
    expected = [path for length in (1, 2)
                for path in product(*(short.alphabet(i) for i in range(1, length + 1)))]
    assert observed == expected
    assert report.counts["transitions"] == size + size**2


def test_siblings_own_records_and_queues():
    domain = Domain("siblings", (Event("L", "A", "B", 10, 3), Event("X", "A")), 2)
    children = []

    def capture(path, ref, prod):
        if len(path) == 2 and path[0].kind == "L":
            children.append((ref, prod.book))

    explore(domain, visit=capture)
    (live_ref, live), (dead_ref, dead) = children
    assert live_ref.history[0] is live_ref.active[0]
    assert live_ref.history[0] is not dead_ref.history[0]
    assert live._orders["A"] is not dead._orders["A"]
    assert live._bids is not dead._bids and live._seen_ids is not dead._seen_ids
    assert list(live.bids[10]) == ["A"] and not dead.bids
    assert live.get_order("A").remaining_quantity == live_ref.history[0].left == 3
    assert dead.get_order("A").remaining_quantity == dead_ref.history[0].left == 0


@pytest.mark.parametrize("budget,actual,complete", [(0, 0, False), (5, 5, False), (6, 6, True)])
def test_budget_is_a_hard_transition_limit(budget, actual, complete):
    domain = Domain("two", grid(("@",), (10,), (1,), ()), 2)
    report = explore(domain, budget)
    assert report.complete is complete
    assert report.counts["transitions"] == actual
    assert report.domain.expected == 6


def test_no_state_merging_even_when_every_event_is_rejected():
    domain = Domain("reject", (Event("X", "a"), Event("X", "b")), 4)
    report = explore(domain)
    assert report.depths == {1: 2, 2: 4, 3: 8, 4: 16}
    assert report.counts["reject_cancel"] == 30


@pytest.mark.parametrize("fault,expected_rule,length", [
    ("price", "fills", 2), ("fifo", "fills", 3), ("reject", "rejection atomicity", 1),
])
def test_shortest_failure_replays(fault, expected_rule, length):
    class Broken(API):
        def process(self, event):
            if fault == "fifo" and event.kind == "M" and len(self.book._bids.get(10, ())) >= 2:
                self.book._bids[10].reverse()
            result = super().process(event)
            if fault == "price" and result.fills:
                incoming, maker, price, qty = result.fills[0]
                return replace(result, fills=((incoming, maker, price + 1, qty),))
            if fault == "reject" and result.status == "REJECT":
                self.book._next_arrival_sequence += 1
            return result

    domain = Domain("injected", (Event("L", "@", "B", 10, 1),
                                 Event("M", "@", "S", 0, 1), Event("X", "absent")), 4)
    with pytest.raises(Mismatch) as failure:
        explore(domain, factory=Broken)
    error = failure.value
    assert error.rule == expected_rule
    assert len(error.prefix) == length
    if length > 1:
        assert explore(replace(domain, depth=length - 1), factory=Broken).complete
    for event in error.prefix:
        assert repr(event) in str(error)
    replay = Domain("replay", domain.actions, length)
    with pytest.raises(Mismatch) as second:
        explore(replay, factory=Broken)
    assert (second.value.rule, second.value.prefix) == (error.rule, error.prefix)
    for label in ("reference result=", "production result=", "reference post=", "production post="):
        assert label in str(error)


def test_transition_statistics_for_one_price():
    # BB, SS queue two, BS and SB each exhaust the maker at equality.
    report = explore(Domain("equal", grid(("@",), (10,), (1,), ()), 2))
    assert report.counts["submit"] == 6
    assert report.counts["trades"] == report.counts["exhausted"] == 2
    assert report.counts["max_active"] == report.counts["max_queue"] == 2
    assert report.counts["max_levels"] == 1
