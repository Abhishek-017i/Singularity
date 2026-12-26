"""Small deterministic stress checks. Full-scale runs stay outside normal CI."""

import pytest

from exchange.benchmark_runner import (
    B, S, M, L, cancel_stream, check_mixed, check_structured, fifo, lifetime, mixed, summary, sweep, wide,
)


def test_continuous_mixed_accounting():
    steps = list(mixed(250, 42))
    assert steps == list(mixed(250, 42))
    totals = check_mixed(steps)
    assert totals["accepted"] == 200
    assert totals["limits"] == 150 and totals["markets"] == 50
    assert totals["partial_maker"] > 0 and totals["multi_level"] > 0
    assert totals["cancels"] == 10 and totals["open_qty"] == 0
    for label in ("invalid", "duplicate", "unknown", "repeat"):
        assert totals[label] == 10
    assert totals["accepted_qty"] == (
        2 * totals["shares"] + totals["cancelled_qty"] + totals["expired_qty"]
    )


def test_mid_cycle_checkpoint_preserves_live_orders():
    assert check_mixed(list(mixed(35, 17)))["open_qty"] > 0


@pytest.mark.parametrize("side", [B, S])
def test_fifo_head_partial_and_reuse(side):
    result = check_structured(fifo(120, side))
    assert result["shares"] == 1 + 3 * 117 + 1
    assert result["levels"] == result["active"] == 0


@pytest.mark.parametrize("side", [B, S])
def test_wide_priority_and_promotion(side):
    result = check_structured(wide(100, side))
    assert result["shares"] == 100
    assert result["active"] == result["levels"] == 0


def test_long_lived_partial_then_cancel():
    result = check_structured(lifetime(120))
    assert result["shares"] == 69 and result["active"] == 0


@pytest.mark.parametrize("levels", [1, 10])
def test_replenished_queues_and_atomic_rejections(levels):
    steps = cancel_stream(100, 40, 42, levels)
    assert sum(step.removed for step in steps) == 40
    assert sum(step.rejected for step in steps) == 4
    result = check_structured(steps)
    assert (result["levels"], result["active"]) == (levels, 100)


@pytest.mark.parametrize("levels", [1, 80])
@pytest.mark.parametrize("delta,kind,active", [(-1, M, 1), (0, M, 0), (1, M, 0), (1, L, 1)])
def test_sweep_by_maker_and_remainder(levels, delta, kind, active):
    result = check_structured(sweep(80, levels, delta, kind))
    assert result["shares"] == min(80, 80 + delta)
    assert result["active"] == result["levels"] == active


def test_nearest_rank_percentiles_use_nanoseconds_as_input():
    count, elapsed, rate, mean, p50, p95, p99, maximum = summary([1000 * i for i in range(100, 0, -1)])
    assert (count, p50, p95, p99, maximum) == (100, 50, 95, 99, 100)
    assert mean == 50.5 and elapsed == pytest.approx(0.00505)
    assert rate == pytest.approx(count / elapsed)
