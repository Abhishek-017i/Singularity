"""Pure, stateless Contract 2 v1.0 protocol layer (framing, parsing, validation, builders).

Authoritative specification: Singularity Contract 2 Spec v1.0.
Zero coupling to sockets, threads, or OrderBook state so Phase 2.2.3 can wrap
the validated Week 1 OrderBook with a serialized processor and non-blocking
per-client outbound queues without holding the engine lock during I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import AbstractSet, Any


MAX_LINE_BYTES = 4096
MAX_CLIENT_ID_CHARS = 32
VALID_TICKS = frozenset({1, 5, 10})
VALID_SIDES = frozenset({"buy", "sell"})
VALID_ORDER_TYPES = frozenset({"limit", "market"})
UTF8_BOM = b"\xef\xbb\xbf"


def _is_strict_int(value: Any) -> bool:
    """Return True only for exact Python int (rejects bool, float, str)."""
    return type(value) is int


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant rejected: {token}")


@dataclass(frozen=True)
class LineFrame:
    """One complete LF-terminated wire frame emitted by ``LineFramer``."""

    raw: bytes  # includes trailing LF when oversized=False; b"" when oversized=True
    oversized: bool = False


class LineFramer:
    """Bounded LF-delimited TCP framer enforcing the 4,096-byte line limit.

    Never buffers more than ``max_line_bytes`` bytes. When a line exceeds the
    limit, enters discard mode until the next LF and emits exactly ONE
    ``LineFrame(raw=b"", oversized=True)`` for that line, then immediately
    resumes normal framing on the following byte.
    """

    def __init__(self, max_line_bytes: int = MAX_LINE_BYTES) -> None:
        if type(max_line_bytes) is not int or max_line_bytes < 1:
            raise ValueError("max_line_bytes must be a positive int")
        self._max = max_line_bytes
        self._buf = bytearray()
        self._discarding = False

    @property
    def buffered_bytes(self) -> int:
        return len(self._buf)

    @property
    def discarding(self) -> bool:
        return self._discarding

    def feed(self, chunk: bytes) -> list[LineFrame]:
        """Consume an arbitrary TCP byte chunk and return all completed frames."""
        frames: list[LineFrame] = []
        pos = 0
        n = len(chunk)
        while pos < n:
            if self._discarding:
                nl = chunk.find(b"\n", pos)
                if nl == -1:
                    return frames
                self._discarding = False
                pos = nl + 1
                continue

            nl = chunk.find(b"\n", pos)
            if nl == -1:
                remaining = n - pos
                if len(self._buf) + remaining > self._max:
                    self._buf.clear()
                    self._discarding = True
                    frames.append(LineFrame(raw=b"", oversized=True))
                    return frames
                self._buf.extend(chunk[pos:])
                return frames

            seg_len = (nl - pos) + 1  # includes '\n'
            if len(self._buf) + seg_len > self._max:
                self._buf.clear()
                frames.append(LineFrame(raw=b"", oversized=True))
            else:
                self._buf.extend(chunk[pos : nl + 1])
                frames.append(LineFrame(raw=bytes(self._buf), oversized=False))
                self._buf.clear()
            pos = nl + 1
        return frames


@dataclass(frozen=True)
class MalformedError:
    """Represents a transport or structural failure under Contract 2 §8."""

    detail: str


@dataclass(frozen=True)
class NewOrderRequest:
    """Structurally valid ``new_order`` awaiting §7 semantic validation."""

    client_id: str
    order_type: str  # "limit" or "market"
    has_side: bool
    raw_side: Any
    has_qty: bool
    raw_qty: Any
    has_price: bool
    raw_price: Any


@dataclass(frozen=True)
class CancelRequest:
    """Structurally valid ``cancel`` request."""

    order_id: int


@dataclass(frozen=True)
class ResetRequest:
    """Structurally valid ``reset`` request."""

    tick: int | None  # None means keep current tick


ParsedMessage = NewOrderRequest | CancelRequest | ResetRequest | MalformedError


def parse_client_message(frame: LineFrame) -> ParsedMessage:
    """Decode and structurally validate one complete line per Contract 2 §2, §3, §8.

    Unknown extra fields are ignored. Semantic order fields (``side``, ``qty``,
    ``price``) are deliberately NOT rejected here so ``validate_new_order`` can
    enforce exact §7 precedence and callers can reserve valid ``client_id``s.
    """
    if frame.oversized:
        return MalformedError("line_exceeds_max_bytes")
    raw = frame.raw
    if len(raw) > MAX_LINE_BYTES:
        return MalformedError("line_exceeds_max_bytes")
    if not raw.endswith(b"\n"):
        return MalformedError("missing_newline")
    if raw.startswith(UTF8_BOM):
        return MalformedError("utf8_bom_forbidden")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return MalformedError("invalid_utf8")
    body = text[:-1]  # strip single trailing LF
    if not body.strip():
        return MalformedError("empty_line")
    try:
        obj = json.loads(body, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError, RecursionError):
        return MalformedError("invalid_json")
    if type(obj) is not dict:
        return MalformedError("json_not_object")

    msg_type = obj.get("type")
    if type(msg_type) is not str:
        return MalformedError("missing_or_invalid_type")

    if msg_type == "new_order":
        if "client_id" not in obj:
            return MalformedError("missing_client_id")
        cid = obj["client_id"]
        if type(cid) is not str or not (1 <= len(cid) <= MAX_CLIENT_ID_CHARS):
            return MalformedError("invalid_client_id")
        if "order_type" in obj:
            otype = obj["order_type"]
            if type(otype) is not str or otype not in VALID_ORDER_TYPES:
                return MalformedError("invalid_order_type")
        else:
            otype = "limit"
        return NewOrderRequest(
            client_id=cid,
            order_type=otype,
            has_side="side" in obj,
            raw_side=obj.get("side"),
            has_qty="qty" in obj,
            raw_qty=obj.get("qty"),
            has_price="price" in obj,
            raw_price=obj.get("price"),
        )

    if msg_type == "cancel":
        if "order_id" not in obj:
            return MalformedError("missing_order_id")
        oid = obj["order_id"]
        if not _is_strict_int(oid):
            return MalformedError("invalid_order_id")
        return CancelRequest(order_id=oid)

    if msg_type == "reset":
        if "tick" in obj:
            tick = obj["tick"]
            if not _is_strict_int(tick) or tick not in VALID_TICKS:
                return MalformedError("invalid_tick")
            return ResetRequest(tick=tick)
        return ResetRequest(tick=None)

    return MalformedError("unknown_type")


def validate_new_order(
    req: NewOrderRequest,
    *,
    tick: int,
    used_client_ids: AbstractSet[str],
) -> str | None:
    """Validate semantic ``new_order`` rules in exact Contract 2 §7 precedence.

    Precedence:
      1. ``bad_side``
      2. ``bad_qty``
      3. ``bad_price`` (limit orders only; ignored for market orders)
      4. ``off_tick`` (limit orders only; ignored for market orders)
      5. ``duplicate_client_id``

    Returns ``None`` if accepted, otherwise the exact named rejection reason.
    Callers MUST still record ``req.client_id`` in ``used_client_ids`` even when
    a rejection reason is returned.
    """
    if not _is_strict_int(tick) or tick not in VALID_TICKS:
        raise ValueError(f"invalid engine tick: {tick!r}")

    # 1. bad_side
    if not req.has_side or type(req.raw_side) is not str or req.raw_side not in VALID_SIDES:
        return "bad_side"
    # 2. bad_qty
    if not req.has_qty or not _is_strict_int(req.raw_qty) or req.raw_qty < 1:
        return "bad_qty"
    # 3 & 4. bad_price, off_tick (limit orders only; market ignores price)
    if req.order_type == "limit":
        if not req.has_price or not _is_strict_int(req.raw_price) or req.raw_price <= 0:
            return "bad_price"
        if req.raw_price % tick != 0:
            return "off_tick"
    # 5. duplicate_client_id
    if req.client_id in used_client_ids:
        return "duplicate_client_id"
    return None


# Exact Contract 2 §4–§8 outbound message builders (zero extra fields)

def build_ack_new_order_accepted(client_id: str, order_id: int) -> dict[str, Any]:
    return {"type": "ack", "for": "new_order", "client_id": client_id, "order_id": order_id, "status": "accepted"}


def build_ack_new_order_rejected(client_id: str, reason: str) -> dict[str, Any]:
    return {"type": "ack", "for": "new_order", "client_id": client_id, "status": "rejected", "reason": reason}


def build_ack_cancel_accepted(order_id: int, remaining: int) -> dict[str, Any]:
    return {"type": "ack", "for": "cancel", "order_id": order_id, "status": "cancelled", "remaining": remaining}


def build_ack_cancel_rejected(order_id: int, reason: str) -> dict[str, Any]:
    return {"type": "ack", "for": "cancel", "order_id": order_id, "status": "rejected", "reason": reason}


def build_fill(order_id: int, trade_id: int, side: str, price: int, qty: int, remaining: int) -> dict[str, Any]:
    return {
        "type": "fill",
        "order_id": order_id,
        "trade_id": trade_id,
        "side": side,
        "price": price,
        "qty": qty,
        "remaining": remaining,
    }


def build_cancelled_market_unfilled(order_id: int, remaining: int) -> dict[str, Any]:
    return {"type": "cancelled", "order_id": order_id, "remaining": remaining, "reason": "market_unfilled"}


def build_book_update(
    seq: int,
    bids: list[list[int]],
    asks: list[list[int]],
    last_trade: int | None,
) -> dict[str, Any]:
    return {"type": "book_update", "seq": seq, "bids": bids, "asks": asks, "last_trade": last_trade}


def build_error_malformed() -> dict[str, Any]:
    return {"type": "error", "reason": "malformed"}


def encode_message(msg: dict[str, Any]) -> bytes:
    """Serialize one outbound Contract 2 message as compact UTF-8 JSON + LF."""
    return (json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
