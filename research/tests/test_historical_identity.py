"""Synthetic sessions using the frozen interval and quarantine configuration."""
import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from research.data_pipeline.historical_identity import APPROVED, SessionResolver, histories


@pytest.fixture
def config():
    return json.loads(APPROVED.read_bytes())


def observation(config, symbol, series="EQ", number=2):
    m = next(m for m in histories(config) if m["historical_symbol"] == symbol)
    return SimpleNamespace(historical_symbol=symbol, isin=m["historical_isin"], series=series,
                           source_row_number=number, source_archive="cache.zip",
                           source_archive_sha256="a" * 64, open=Decimal("1.0001"),
                           high=Decimal("3.4"), low=Decimal("0.5"), close=Decimal("2.01"),
                           volume=9007199254740993)


def session(resolver, day, *rows):
    target = date.fromisoformat(day)
    for row in rows:
        row.date = target
    archive = SimpleNamespace(target_date=target, records=[r for r in rows if r.series == "EQ"],
                              issues=[r for r in rows if r.series != "EQ"], ok=True, rejected_rows=0,
                              source_archive="cache.zip", source_archive_sha256="a" * 64)
    return {c["universe_ticker"]: c for c in resolver.session(archive).values()}


def test_rename_and_provenance(config):
    resolver = SessionResolver(config)
    for day, name in [("2022-12-02", "LTI"), ("2022-12-05", "LTIM")]:
        cell = session(resolver, day, observation(config, name))["LTM"]
        assert cell["retro"] == cell["pit"] == "resolved"
        obs, = cell["observations"]
        assert (obs["symbol"], obs["isin"]) == (name, "INE214T01019")
        assert (obs["row"], obs["archive"], obs["sha256"]) == (2, "cache.zip", "a" * 64)
        assert obs["ohlcv"] == ["1.0001", "3.4", "0.5", "2.01", 9007199254740993]
    with pytest.raises(ValueError, match="conflicting"):
        session(resolver, "2022-12-06", observation(config, "LTI"))


def test_unknown_pit(config):
    resolver = SessionResolver(config)
    prev = session(resolver, "2021-01-12", observation(config, "ADANIGAS"))["ATGL"]
    assert prev["pit"] == "resolved"
    successor = session(resolver, "2021-01-13", observation(config, "ATGL"))["ATGL"]
    assert (successor["retro"], successor["pit"]) == ("resolved", "unavailable")


def test_quarantine(config):
    resolver = SessionResolver(config)
    for group in config["quarantine"]:
        for span in group["mappings"]:
            row = observation(config, span["historical_symbol"])
            row.isin = span["historical_isin"]
            cell = session(SessionResolver(config), span["valid_from"], row)[group["universe_ticker"]]
            assert cell["retro"] == cell["pit"] == "quarantine"
            assert cell["observations"][0]["isin"] == row.isin
    assert session(resolver, "2021-01-01", observation(config, "AFFLE", "BE"))["AFFLE"]["pit"] == "quarantine"


def test_series_and_absence(config):
    resolver = SessionResolver(config)
    first = session(resolver, "2021-06-09", observation(config, "ATGL", "BE"))
    assert first["ATGL"]["pit"] == "non_eq"
    assert first["NYKAA"]["retro"] == "before"
    second = session(resolver, "2021-11-10", observation(config, "NYKAA"),
                     observation(config, "NYKAA", "BL", 3))
    assert second["NYKAA"]["pit"] == "resolved"
    assert len(second["NYKAA"]["observations"]) == 2
    assert second["ATGL"]["retro"] == "missing"


def test_duplicate_and_reuse(config):
    row = observation(config, "INFY")
    with pytest.raises(ValueError, match="Duplicate"):
        session(SessionResolver(config), "2021-01-01", row, row)
    row.isin = observation(config, "ITC").isin
    with pytest.raises(ValueError, match="conflicting"):
        session(SessionResolver(config), "2021-01-01", row)


def test_matrix(config):
    def classify():
        resolver = SessionResolver(config)
        return [session(resolver, f"2021-01-{d:02}") for d in range(1, 4)]
    cells = classify()
    assert cells == classify()
    assert sum(map(len, cells)) == 180
    assert all(c["retro"] == c["pit"] for day in cells for c in day.values())
