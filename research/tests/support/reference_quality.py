"""Independent stdlib-only reference oracle for research/data_pipeline/quality.py."""

from __future__ import annotations

from datetime import date
from decimal import Decimal


def ref_validate_ohlcv(
    trading_date: object,
    symbol: object,
    provenance: object,
    op: object,
    hi: object,
    lo: object,
    cl: object,
    vol: object,
) -> bool:
    if type(trading_date) is not date:
        return False
    if not isinstance(symbol, str) or not symbol.strip():
        return False
    if not isinstance(provenance, str) or not provenance.strip():
        return False
    for px in (op, hi, lo, cl):
        if type(px) is not Decimal or not px.is_finite() or px <= 0:
            return False
    if hi < lo or hi < op or hi < cl or lo > op or lo > cl:  # type: ignore[operator]
        return False
    if type(vol) is not int or vol < 0:
        return False
    return True


def ref_return(prev_close: Decimal, close: Decimal) -> Decimal:
    return (close - prev_close) / prev_close
