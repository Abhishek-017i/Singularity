# Contract 2 v1.0 Compliance & Traceability Summary (Task 2.2)

- **Builder:** Saksham | **Independent Validator:** Aryan (pending review)
- **Authoritative Spec:** `Singularity_Contract_Spec.pdf` v1.0
- **Core Reuse:** Unmodified Week 1 `exchange/order_book.py` & `exchange/models.py` (imported from `543ff61`).
- **Practice Separation:** Week 2 practice `Lab02` server lives separately in `exchange/lab2_practice/exchange.py` (port `8765`); never mixed with production `exchange/main.py`.

## Requirement Traceability

| Spec Section | Requirement | Implementation | Test Evidence |
|---|---|---|---|
| §2 | TCP, UTF-8 no BOM, `<= 4096 B` incl. `\n`, integer paise, tick `{1,5,10}` | `contract2_protocol.py` (`LineFramer`, `parse_client_message`) | `test_contract2_protocol.py` |
| §3–§4 | Exact `new_order`, `cancel`, `reset` input & `ack`, `fill`, `cancelled`, `book_update`, `error` output | `contract2_protocol.py` builders, `contract2_adapter.py` | `test_contract2_adapter.py` |
| §5 | Ordering: `ack` → dual `fill` (incoming, resting) → `cancelled` → broadcast `book_update` | `contract2_adapter.py`, `exchange/main.py` | `test_contract2_tcp.py` (`ME-01`, multi-fill) |
| §6 | `book_update` top-5 aggregated levels, `seq`, `last_trade`, broadcast to all clients | `contract2_adapter.py::_snapshot`, `exchange/main.py::_dispatch_events_locked` | `test_contract2_adapter.py`, `test_contract2_tcp.py` |
| §7 | Rejection precedence (`bad_side → bad_qty → bad_price → off_tick → duplicate_client_id`; cancel `unknown_order → already_filled → already_cancelled → not_owner`) | `contract2_protocol.py`, `contract2_adapter.py` | `ME-26` tests + 10,000-req differential oracle |
| §8 | Malformed classification, oversized discard through `\n`, `RecursionError` guard | `contract2_protocol.py` | `test_contract2_protocol.py`, `test_contract2_compliance.py` |
| §9 | Atomic `reset` (`seq=0`, no `ack`, tick persistence, clears book/IDs/`last_trade`) | `contract2_adapter.py::_handle_reset` | `test_contract2_adapter.py`, `test_contract2_tcp.py` |
| §10 | `>= 4` concurrent connections, self-trade, disconnect keeps resting orders, `< 2 s` reply | `exchange/main.py` (`BoundedOutboundQueue`, non-blocking lock discipline) | `test_contract2_compliance.py` (8 clients, `max=24.39 ms`, blocked-writer, 5.1s idle) |

## Ready-to-Paste PR Description (for Aryan)

- Replaces the guessed-protocol `exchange/main.py` with a strict Contract 2 v1.0 TCP server wrapping the unmodified, signed-off Week 1 `exchange/order_book.py`.
- Preserves retired guessed-protocol test verbatim at `tests/legacy/legacy_exchange_tcp_aecdced.py`.
- Adds separate `exchange/lab2_practice/exchange.py` for `W2Guide02/verify.py`.
- Zero changes to `order_book.py`, `models.py`, `strategy/`, `backtester/`, `Dockerfile`, or `horizon.yaml`.
