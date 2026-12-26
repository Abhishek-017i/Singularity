"""Single-security order book records and lifecycle states."""

from dataclasses import dataclass
from enum import Enum


class OrderType(Enum):
    LIMIT = "L"
    MARKET = "M"


class Side(Enum):
    BUY = "B"
    SELL = "S"


class OrderStatus(Enum):
    PENDING = "PENDING"
    RESTING = "RESTING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


@dataclass
class Order:
    """Book-owned record whose outstanding quantity and status can change."""

    order_id: str
    order_type: OrderType
    side: Side
    price: int
    remaining_quantity: int
    arrival_sequence: int
    status: OrderStatus = OrderStatus.PENDING


@dataclass(frozen=True)
class Trade:
    """Immutable record of a single fill at the resting price."""

    incoming_order_id: str
    resting_order_id: str
    price: int
    quantity: int


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Final incoming state and chronological fills for one submission."""

    order_id: str
    status: OrderStatus
    trades: tuple[Trade, ...]
    remaining_quantity: int
    expired_quantity: int


@dataclass(frozen=True, slots=True)
class CancellationResult:
    """Outstanding shares removed from a previously resting order."""

    order_id: str
    cancelled_quantity: int
    status: OrderStatus = OrderStatus.CANCELLED
