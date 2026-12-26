"""Single-stock price-time matching and storage."""

from collections import deque
from dataclasses import replace

from .models import CancellationResult, ExecutionResult, Order, OrderStatus, OrderType, Side, Trade


class OrderBook:
    """Maintain price-time queues and a registry of all accepted orders."""

    def __init__(self) -> None:
        self._bids: dict[int, deque[str]] = {}
        self._asks: dict[int, deque[str]] = {}
        self._orders: dict[str, Order] = {}
        self._seen_ids: set[str] = set()
        self._next_arrival_sequence = 1
        self._queued_ids: set[str] = set()

    @property
    def bids(self) -> dict[int, deque[str]]:
        """Detached buy queues, including a copy of every deque."""
        return {price: queue.copy() for price, queue in self._bids.items()}

    @property
    def asks(self) -> dict[int, deque[str]]:
        """Detached sell queues, including a copy of every deque."""
        return {price: queue.copy() for price, queue in self._asks.items()}

    @property
    def orders(self) -> dict[str, Order]:
        """Snapshot of accepted records in registration order."""
        return {key: replace(order) for key, order in self._orders.items()}

    @property
    def seen_ids(self) -> frozenset[str]:
        """Snapshot of permanently reserved IDs."""
        return frozenset(self._seen_ids)

    @property
    def next_arrival_sequence(self) -> int:
        return self._next_arrival_sequence

    def submit_order(
        self, order_id: str, order_type: OrderType, side: Side, price: int, quantity: int
    ) -> ExecutionResult:
        """Accept one order or raise ValueError before changing the book."""
        incoming = self._register_order(order_id, order_type, side, price, quantity)
        trades = self._match(incoming)
        expired = 0
        if incoming.remaining_quantity == 0:
            incoming.status = OrderStatus.FILLED
        elif order_type is OrderType.LIMIT:
            self._rest_order(incoming)
        else:
            expired = incoming.remaining_quantity
            incoming.remaining_quantity = 0
            incoming.status = OrderStatus.EXPIRED

        return ExecutionResult(
            order_id, incoming.status, tuple(trades), incoming.remaining_quantity, expired
        )

    def cancel_order(self, order_id: str) -> CancellationResult:
        """Cancel a resting remainder or raise ValueError without changing storage."""
        self._validate_id(order_id)
        order = self._orders.get(order_id)
        if order is None or order.status is not OrderStatus.RESTING:
            raise ValueError(f"Order is not resting: {order_id}")
        if order.order_type is not OrderType.LIMIT or order_id not in self._queued_ids:
            raise ValueError("Expected a queued limit order")
        queue = self._levels(order.side).get(order.price)
        if not queue or order_id not in queue:
            raise ValueError("Order missing from its price level")

        removed = order.remaining_quantity
        queue.remove(order_id)
        self._queued_ids.remove(order_id)
        self._remove_empty_level(order.side, order.price)
        order.remaining_quantity = 0
        order.status = OrderStatus.CANCELLED
        return CancellationResult(order_id, removed)

    def _match(self, incoming: Order) -> list[Trade]:
        """Consume eligible opposite queues, scanning prices once per visited level."""
        buying = incoming.side is Side.BUY
        opposite = self._asks if buying else self._bids
        best_price = self.best_ask if buying else self.best_bid
        trades = []
        while incoming.remaining_quantity:
            price = best_price()
            if price is None:
                break
            if incoming.order_type is OrderType.LIMIT:
                if (buying and price > incoming.price) or (not buying and price < incoming.price):
                    break

            queue = opposite[price]
            while queue and incoming.remaining_quantity:
                resting = self._orders[queue[0]]
                quantity = min(incoming.remaining_quantity, resting.remaining_quantity)
                trades.append(Trade(incoming.order_id, resting.order_id, resting.price, quantity))
                incoming.remaining_quantity -= quantity
                if quantity == resting.remaining_quantity:
                    # Detach while still RESTING, then finalize the live record.
                    self._remove_front(resting)
                    resting.remaining_quantity = 0
                    resting.status = OrderStatus.FILLED
                else:
                    resting.remaining_quantity -= quantity
        return trades

    @staticmethod
    def _validate_id(order_id: str) -> None:
        if type(order_id) is not str or not order_id or any(c.isspace() for c in order_id):
            raise ValueError("Order ID must be a nonempty token")

    def _register_order(
        self, order_id: str, order_type: OrderType, side: Side, price: int, quantity: int
    ) -> Order:
        """Validate a new order before reserving its ID and sequence."""
        self._validate_id(order_id)
        if order_id in self._seen_ids:
            raise ValueError(f"Duplicate order ID: {order_id}")
        if type(order_type) is not OrderType:
            raise ValueError("Invalid order type")
        if type(side) is not Side:
            raise ValueError("Invalid side")
        # bool is an int subclass, but is invalid in either numeric field.
        if type(price) is not int:
            raise ValueError("Price must be an integer")
        if order_type is OrderType.LIMIT and price <= 0:
            raise ValueError("Limit price must be positive")
        if order_type is OrderType.MARKET and price != 0:
            raise ValueError("Market price must be zero")
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Quantity must be a positive integer")

        order = Order(order_id, order_type, side, price, quantity, self._next_arrival_sequence)
        self._orders[order_id] = order
        self._seen_ids.add(order_id)
        self._next_arrival_sequence += 1
        return order

    def _rest_order(self, order: Order) -> None:
        """Queue a registered limit remainder in arrival order at its price."""
        if self._orders.get(order.order_id) is not order:
            raise ValueError("Order must be the registered record")
        if order.order_id in self._queued_ids:
            raise ValueError("Order is already queued")
        if order.status is not OrderStatus.PENDING or order.order_type is not OrderType.LIMIT:
            raise ValueError("Only pending limit orders may rest")
        if type(order.remaining_quantity) is not int or order.remaining_quantity <= 0:
            raise ValueError("Remaining quantity must be a positive integer")
        if type(order.price) is not int or order.price <= 0:
            raise ValueError("Invalid resting price")

        levels = self._levels(order.side)
        queue = levels.get(order.price)
        # Check the tail before creating or changing a level.
        if queue and self._orders[queue[-1]].arrival_sequence >= order.arrival_sequence:
            raise ValueError("Resting order would violate FIFO arrival priority")
        if queue is None:
            queue = deque()
            levels[order.price] = queue
        queue.append(order.order_id)
        self._queued_ids.add(order.order_id)
        order.status = OrderStatus.RESTING

    def _levels(self, side: Side) -> dict[int, deque[str]]:
        """Resolve a side without silently treating an invalid side as a sell."""
        if side is Side.BUY:
            return self._bids
        if side is Side.SELL:
            return self._asks
        raise ValueError("Invalid side")

    def _remove_front(self, order: Order) -> None:
        """Detach the registered FIFO head for further internal processing."""
        if self._orders.get(order.order_id) is not order:
            raise ValueError("Order must be the registered record")
        if order.status is not OrderStatus.RESTING or order.order_type is not OrderType.LIMIT:
            raise ValueError("Expected a resting limit order")
        if type(order.price) is not int or order.price <= 0:
            raise ValueError("Invalid level price")
        levels = self._levels(order.side)
        queue = levels.get(order.price)
        if not queue or queue[0] != order.order_id or order.order_id not in self._queued_ids:
            raise ValueError("Order must be the queued front record")

        # Unlinking alone does not establish a terminal outcome.
        queue.popleft()
        self._queued_ids.remove(order.order_id)
        order.status = OrderStatus.PENDING
        self._remove_empty_level(order.side, order.price)

    def _remove_empty_level(self, side: Side, price: int) -> None:
        """Discard an exhausted queue while preserving live levels."""
        if type(price) is not int or price <= 0:
            raise ValueError("Invalid level price")
        levels = self._levels(side)
        if price in levels and not levels[price]:
            del levels[price]

    def get_order(self, order_id: str) -> Order | None:
        """Return a detached snapshot or None for an unknown ID."""
        record = self._orders.get(order_id)
        return replace(record) if record is not None else None

    def best_bid(self) -> int | None:
        """Return the highest active buy price, if any."""
        return max(self._bids, default=None)

    def best_ask(self) -> int | None:
        """Return the lowest active sell price, if any."""
        return min(self._asks, default=None)
