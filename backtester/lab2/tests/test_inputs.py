import pytest

from backtester.lab2.inputs import InputError, load_inputs


P = "date,ticker,open,high,low,close,volume\n"
W = "date,ticker,target_weight\n"
BARS = ("2026-01-06,B,49,50,47,48,800\n"
        "2026-01-05,A,98,101,97,100,1200\n"
        "2026-01-06,A,102,111,101,110,1100\n"
        "2026-01-05,B,51,52,49,50,900\n")
TARGETS = "2026-01-05,B,0.3\n2026-01-05,A,0.4\n"


@pytest.fixture
def files(tmp_path):
    def write(prices=P+BARS, weights=W+TARGETS):
        p, w = tmp_path / "p.csv", tmp_path / "w.csv"
        p.write_text(prices, encoding="utf-8-sig")
        w.write_text(weights, encoding="utf-8-sig")
        return p, w
    return write


def test_sorted_and_joined(files):
    data = load_inputs(*files())
    assert (data.fee, data.slippage) == (.001, 0)
    assert data.tickers == ("A", "B")
    first, second = data.sessions
    assert first.day.isoformat() == "2026-01-05"
    assert first.closes == {"A": 100, "B": 50}
    assert first.weights == {"A": .4, "B": .3}
    assert second.opens == {"A": 102, "B": 49}
    assert second.weights is None
    shuffled = P + "".join(reversed(BARS.splitlines(True)))
    assert load_inputs(*files(prices=shuffled)) == data


def test_hold_and_exit_are_distinct(files):
    data = load_inputs(*files(weights=W+"2026-01-06,B,0\n2026-01-06,A,0\n"))
    assert data.sessions[0].weights is None
    assert data.sessions[1].weights == {"A": 0, "B": 0}
    assert all(s.weights is None for s in load_inputs(*files(weights=W)).sessions)


@pytest.mark.parametrize("body,error", [
    ("", "no price rows"), (BARS+BARS, "duplicate date"),
    (BARS.split("\n", 1)[1], "missing tickers"),
    (BARS+"2026-01-06,C,1,1,1,1,1\n", "unexpected tickers"),
    (BARS.replace(",49,", ",0,"), "positive"),
    (BARS.replace(",48,", ",-1,"), "positive"),
    (BARS.replace(",49,", ",nan,"), "finite"),
    (BARS.replace(",48,", ",inf,"), "finite"),
    (BARS.replace(",49,", ",,"), "numeric"),
    (BARS.replace("2026-01-06", "2026-02-29"), "YYYY-MM-DD"),
    (BARS.replace("2026-01-06", "20260106"), "YYYY-MM-DD"),
    (BARS.replace(",B,", ", ,"), "empty ticker"),
    ('"unclosed', "malformed CSV"), ("2026-01-06,A,102\n", "expected 7 fields"),
])
def test_bad_prices(files, body, error):
    with pytest.raises(InputError, match=error):
        load_inputs(*files(prices=P+body))


@pytest.mark.parametrize("body,error", [
    (TARGETS+TARGETS, "duplicate date"), ("2026-01-05,A,1\n", "missing tickers"),
    (TARGETS.replace(",A,", ",C,"), "unexpected tickers"),
    (TARGETS.replace("05,", "07,"), "no prices"),
    (TARGETS.replace("0.4", "0.9"), "total weight"),
    (TARGETS.replace("0.4", "-0.1"), "outside"),
    (TARGETS.replace("0.4", "inf"), "finite"),
    (TARGETS.replace("0.4", "NaN"), "finite"),
])
def test_bad_decisions(files, body, error):
    with pytest.raises(InputError, match=error):
        load_inputs(*files(weights=W+body))


@pytest.mark.parametrize("fee,slip", [(-1, 0), (0, -1), (1, 0), (0, 1), ("NaN", 0), (0, "inf")])
def test_rates(files, fee, slip):
    with pytest.raises(InputError):
        load_inputs(*files(), fee, slip)


def test_headers(files):
    with pytest.raises(InputError, match="missing columns target_weight"):
        load_inputs(*files(weights=W.replace("target_weight", "weight")))
    with pytest.raises(InputError, match="duplicate column"):
        load_inputs(*files(prices=P.replace("high", "low")+BARS))
    data = load_inputs(*files(weights="ticker,target_weight,date\nA,1,2026-01-05\nB,0,2026-01-05\n"), 0, ".002")
    assert data.sessions[0].weights["A"] == 1 and data.slippage == .002
