"""Parse one whitespace-delimited event without touching the book."""

from dataclasses import dataclass

from .models import OrderType, Side


@dataclass(frozen=True, slots=True)
class Submission:
    order_id: str
    order_type: OrderType
    side: Side
    price: int
    quantity: int


@dataclass(frozen=True, slots=True)
class Cancellation:
    order_id: str


class ParseError(ValueError):
    """Carry the second token when a rejection can identify the order."""

    def __init__(self, order_id: str | None, reason: str):
        super().__init__(reason)
        self.order_id = order_id


def parse_line(line: str) -> Submission | Cancellation | None:
    """Ignore blank lines and require unsigned ASCII decimal numeric fields."""
    fields = line.split()
    if not fields:
        return None
    if len(fields) < 2:
        raise ParseError(None, "missing order ID")
    command, key, *args = fields
    if command == "X" and not args:
        return Cancellation(key)
    if command not in ("L", "M") or len(args) != 3:
        raise ParseError(key, "invalid command or field count")
    side, price_token, quantity_token = args
    if side not in ("B", "S"):
        raise ParseError(key, "invalid side")
    if not all(token.isascii() and token.isdecimal() for token in (price_token, quantity_token)):
        raise ParseError(key, "expected decimal integers")
    try:
        price, quantity = int(price_token), int(quantity_token)
    except ValueError as exc:
        raise ParseError(key, "integer conversion failed") from exc
    if quantity <= 0 or (command == "L" and price <= 0) or (command == "M" and price != 0):
        raise ParseError(key, "invalid price or quantity")
    return Submission(key, OrderType(command), Side(side), price, quantity)
