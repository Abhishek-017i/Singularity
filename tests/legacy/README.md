# Retired Historical TCP Tests

`legacy_exchange_tcp_aecdced.py` was originally `tests/test_exchange_tcp.py` at
commit `aecdcedf8bc7a77cf961a5f99c31a45d476ec931` (`origin/exchange/main`, PR #7).

It was retired (preserved here as historical evidence, renamed so pytest does
not collect obsolete expectations) because it validated an **invented guessed
wire protocol** (`order_id: str`, `float` prices, missing `seq`, single combined
`fill`, no `book_update` broadcast) created before `Singularity_Contract_Spec.pdf`
v1.0 was available.

Authoritative Contract 2 v1.0 tests live in:
- `tests/test_contract2_protocol.py`
- `tests/test_contract2_adapter.py`
- `tests/test_contract2_tcp.py`
