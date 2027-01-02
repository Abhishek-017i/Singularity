"""Transport-independent stateful Contract 2 v1.0 adapter around OrderBook.

Wraps the validated Week 1 ``exchange.order_book.OrderBook`` without modifying
its matching core and without performing any socket I/O. Every logical request
returns an ordered tuple of ``OutboundEvent`` objects: targeted replies first,
followed by exactly one broadcast ``book_update`` (``target_conn=None``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from exchange.contract2_protocol import (
    CancelRequest,
    LineFrame,
    MalformedError,
    NewOrderRequest,
    ResetRequest,
    build_ack_cancel_accepted,
    build_ack_cancel_rejected,
    build_ack_new_order_accepted,
    build_ack_new_order_rejected,
    build_book_update,
    build_cancelled_market_unfilled,
    build_error_malformed,
    build_fill,
    parse_client_message,
    validate_new_order,
)
from exchange.models import OrderStatus, OrderType, Side
from exchange.order_book import OrderBook


TOP_LEVELS = 5
DEFAULT_TICK = 1


@dataclass(frozen=True)
class OutboundEvent:
    """One protocol message destined for a specific connection or broadcast."""

    target_conn: int | None  # None means broadcast to all active connections
    payload: dict[str, Any]

    @property
    def is_broadcast(self) -> bool:
        return self.target_conn is None


@dataclass(frozen=True)
class _OrderMeta:
    order_id: int
    conn_id: int
    client_id: str
    side: str  # "buy" or "sell"
    order_type: str  # "limit" or "market"


class Contract2Adapter:
    """Stateful Contract 2 v1.0 protocol adapter delegating matching to OrderBook."""

    def __init__(self, tick: int = DEFAULT_TICK) -> None:
        if type(tick) is not int or tick not in (1, 5, 10):
            raise ValueError(f"invalid initial tick: {tick!r}")
        self._tick: int = tick
        self._book: OrderBook = OrderBook()
        self._seq: int = 0
        self._next_order_id: int = 1
        self._next_trade_id: int = 1
        self._next_conn_id: int = 0
        self._last_trade: int | None = None
        self._active_conns: set[int] = set()
        self._used_client_ids: dict[int, set[str]] = {}
        self._orders: dict[int, _OrderMeta] = {}
        self._running_remaining: dict[int, int] = {}

    @property
    def tick(self) -> int:
        return self._tick

    @property
    def seq(self) -> int:
        return self._seq

    @property
    def last_trade(self) -> int | None:
        return self._last_trade

    @property
    def active_connections(self) -> frozenset[int]:
        return frozenset(self._active_conns)

    # --- Connection lifecycle (no unsolicited book_update) ---

    def register_connection(self) -> int:
        conn_id = self._next_conn_id
        self._next_conn_id += 1
        self._active_conns.add(conn_id)
        self._used_client_ids[conn_id] = set()
        return conn_id

    def disconnect_connection(self, conn_id: int) -> None:
        """Mark connection closed; resting orders stay live until reset."""
        self._active_conns.discard(conn_id)
        self._used_client_ids.pop(conn_id, None)

    # --- Main request entrypoints ---

    def handle_frame(self, conn_id: int, frame: LineFrame) -> tuple[OutboundEvent, ...]:
        """Parse one complete LF-terminated frame and process it atomically."""
        parsed = parse_client_message(frame)
        return self.handle_parsed(conn_id, parsed)

    def handle_parsed(self, conn_id: int, parsed: Any) -> tuple[OutboundEvent, ...]:
        if isinstance(parsed, MalformedError):
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_error_malformed()),
                OutboundEvent(None, self._snapshot()),
            )
        if isinstance(parsed, ResetRequest):
            return self._handle_reset(parsed)
        if isinstance(parsed, NewOrderRequest):
            return self._handle_new_order(conn_id, parsed)
        if isinstance(parsed, CancelRequest):
            return self._handle_cancel(conn_id, parsed)
        # Defensive fallback for unexpected input type
        self._seq += 1
        return (
            OutboundEvent(conn_id, build_error_malformed()),
            OutboundEvent(None, self._snapshot()),
        )

    # --- Handlers ---

    def _handle_reset(self, req: ResetRequest) -> tuple[OutboundEvent, ...]:
        if req.tick is not None:
            self._tick = req.tick
        self._book = OrderBook()
        self._orders.clear()
        self._running_remaining.clear()
        self._used_client_ids = {cid: set() for cid in self._active_conns}
        self._last_trade = None
        self._seq = 0
        self._next_order_id = 1
        self._next_trade_id = 1
        return (OutboundEvent(None, self._snapshot()),)

    def _handle_new_order(self, conn_id: int, req: NewOrderRequest) -> tuple[OutboundEvent, ...]:
        used = self._used_client_ids.setdefault(conn_id, set())
        reason = validate_new_order(req, tick=self._tick, used_client_ids=used)
        # Reserve every structurally valid client_id even on semantic rejection (ME-26)
        used.add(req.client_id)

        if reason is not None:
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_ack_new_order_rejected(req.client_id, reason)),
                OutboundEvent(None, self._snapshot()),
            )

        oid = self._next_order_id
        self._next_order_id += 1
        side_enum = Side.BUY if req.raw_side == "buy" else Side.SELL
        type_enum = OrderType.LIMIT if req.order_type == "limit" else OrderType.MARKET
        book_price = req.raw_price if type_enum is OrderType.LIMIT else 0

        self._orders[oid] = _OrderMeta(
            order_id=oid,
            conn_id=conn_id,
            client_id=req.client_id,
            side=req.raw_side,
            order_type=req.order_type,
        )
        self._running_remaining[oid] = req.raw_qty

        result = self._book.submit_order(str(oid), type_enum, side_enum, book_price, req.raw_qty)

        events: list[OutboundEvent] = [
            OutboundEvent(conn_id, build_ack_new_order_accepted(req.client_id, oid)),
        ]

        for trade in result.trades:
            inc_oid = int(trade.incoming_order_id)
            rest_oid = int(trade.resting_order_id)
            inc_meta = self._orders[inc_oid]
            rest_meta = self._orders[rest_oid]

            self._running_remaining[inc_oid] -= trade.quantity
            self._running_remaining[rest_oid] -= trade.quantity
            inc_rem = self._running_remaining[inc_oid]
            rest_rem = self._running_remaining[rest_oid]

            tid = self._next_trade_id
            self._next_trade_id += 1
            self._last_trade = trade.price

            # Incoming fill FIRST, resting fill SECOND, same trade_id
            events.append(
                OutboundEvent(inc_meta.conn_id, build_fill(inc_oid, tid, inc_meta.side, trade.price, trade.quantity, inc_rem))
            )
            events.append(
                OutboundEvent(rest_meta.conn_id, build_fill(rest_oid, tid, rest_meta.side, trade.price, trade.quantity, rest_rem))
            )

        if result.expired_quantity > 0:
            self._running_remaining[oid] = 0
            events.append(OutboundEvent(conn_id, build_cancelled_market_unfilled(oid, result.expired_quantity)))

        self._seq += 1
        events.append(OutboundEvent(None, self._snapshot()))
        return tuple(events)

    def _handle_cancel(self, conn_id: int, req: CancelRequest) -> tuple[OutboundEvent, ...]:
        oid = req.order_id
        meta = self._orders.get(oid)
        if meta is None:
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_ack_cancel_rejected(oid, "unknown_order")),
                OutboundEvent(None, self._snapshot()),
            )

        order = self._book.get_order(str(oid))
        assert order is not None

        # Exact Contract 2 §7 precedence: unknown_order -> already_filled -> already_cancelled -> not_owner
        if order.status is OrderStatus.FILLED:
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_ack_cancel_rejected(oid, "already_filled")),
                OutboundEvent(None, self._snapshot()),
            )
        if order.status in (OrderStatus.CANCELLED, OrderStatus.EXPIRED):
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_ack_cancel_rejected(oid, "already_cancelled")),
                OutboundEvent(None, self._snapshot()),
            )
        if meta.conn_id != conn_id:
            self._seq += 1
            return (
                OutboundEvent(conn_id, build_ack_cancel_rejected(oid, "not_owner")),
                OutboundEvent(None, self._snapshot()),
            )

        cancel_res = self._book.cancel_order(str(oid))
        self._running_remaining[oid] = 0
        self._seq += 1
        return (
            OutboundEvent(conn_id, build_ack_cancel_accepted(oid, cancel_res.cancelled_quantity)),
            OutboundEvent(None, self._snapshot()),
        )

    # --- Book snapshot helper ---

    def _snapshot(self) -> dict[str, Any]:
        bids_raw = self._book.bids
        asks_raw = self._book.asks

        bid_levels = [
            [p, sum(self._book.get_order(s_oid).remaining_quantity for s_oid in bids_raw[p])]
            for p in sorted(bids_raw.keys(), reverse=True)[:TOP_LEVELS]
            if bids_raw[p]
        ]
        ask_levels = [
            [p, sum(self._book.get_order(s_oid).remaining_quantity for s_oid in asks_raw[p])]
            for p in sorted(asks_raw.keys())[:TOP_LEVELS]
            if asks_raw[p]
        ]
        return build_book_update(self._seq, bid_levels, ask_levels, self._last_trade)
