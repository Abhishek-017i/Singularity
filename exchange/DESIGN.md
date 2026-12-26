# Order Book Design

Owner: Saksham | Validator: Abhishek

## Inputs

The engine processes one order event at a time in input order.

- `L id B|S price qty` — Limit order.
- `M id B|S 0 qty` — Market order.
- `X id` — Cancellation request.

Prices are positive integers for limit orders. Quantities are positive integer numbers of shares. Market orders use zero as a price placeholder.

Every accepted new order must have a unique ID. An accepted ID cannot be reused even after the order is filled, cancelled or expired.

Invalid commands, incorrect field counts, invalid sides, invalid prices, invalid quantities and duplicate IDs are rejected without changing the book.

## How the book is stored

The engine uses the following data structures:

- `bids`: Dictionary mapping buy prices to FIFO queues of order IDs.
- `asks`: Dictionary mapping sell prices to FIFO queues of order IDs.
- `orders`: Dictionary mapping order IDs to order records.
- `seen_ids`: Set containing previously accepted order IDs.

Each order record contains its ID, side, price, remaining quantity, arrival sequence and status.

After event 4:

| Side | Price | FIFO queue |
|---|---:|---|
| Buy | 99 | D: 6 |
| Sell | 101 | B: 3, C: 5 |
| Sell | 102 | A: 4 |

The best bid is the maximum active buy price. The best ask is the minimum active sell price.

An order can be located directly through the orders dictionary using its ID.

Empty price levels are removed.

### Storage ownership and inspection

Only the book owns live records and queues. Internal registration returns the
authoritative record for engine use. Public `get_order()` and `orders` return
detached records. The `bids` and `asks` properties copy both the dictionary and
each deque. Accepted IDs are exposed as a frozen snapshot and the next sequence
as a read-only integer. Refresh snapshots to observe later changes.

Accepted identity, type, side, price and arrival sequence stay fixed. The book
checks registered object identity and tracks queued IDs in a separate set for
average constant-time membership checks. Accepted IDs remain reserved after
queue removal. Full snapshots cost time and space proportional to the copied
records or queues, so internal operations use the registry directly.

`_remove_front(order)` verifies the live record, resting limit status, side,
price, membership and FIFO head before mutation. In one single-threaded step
it removes the head, clears its membership, returns it to unqueued PENDING
state and deletes the level if exhausted. Quantity is preserved. PENDING here
means awaiting internal processing. The eventual event handler must finalize
the outcome before publishing the event. Best prices scan only surviving keys.

## Why this structure

A single unsorted list would require scanning all resting orders to find the best available price.

A dictionary of price levels separates price priority from time priority. FIFO queues preserve arrival order among orders at the same price.

Finding the best price requires scanning the active price levels, giving O(P) complexity, where P is the number of active price levels.

Order lookup by ID has average O(1) complexity. Removing an arbitrary order from its price-level queue may require O(K) time, where K is the number of orders at that level.

Heaps and balanced trees were considered but are unnecessary for the initial single-stock lab. They may be introduced later if performance measurements justify them.

## Matching rules

An incoming buy limit order matches when its price is greater than or equal to the best ask.

An incoming sell limit order matches when its price is less than or equal to the best bid.

Market orders match against available opposite-side liquidity without a limit-price restriction.

The engine always follows price-time priority:

1. Best available opposite-side price.
2. Earliest resting order at that price.

Each fill executes at the resting order's price.

The fill quantity is the minimum of the incoming and resting remaining quantities.

Both remaining quantities are reduced after each fill.

A fully filled resting order is removed from its queue. A partially filled resting order retains its original queue position.

Matching continues until the incoming order is filled or no eligible opposite-side liquidity remains.

Any remaining limit-order quantity rests in the book. Any remaining market-order quantity expires.

## Cancels and bad input

Cancellation is permitted only for an active resting order.

A successful cancellation removes the remaining quantity and marks the order as cancelled.

Unknown, already filled, already cancelled and expired order IDs are rejected when cancellation is requested.

Previously accepted IDs cannot be reused.

A market order submitted to an empty opposite-side book expires completely.

A limit order submitted to an empty opposite-side book rests normally.

Invalid input must not corrupt or partially modify the order book.

## Output contract

The engine produces deterministic output using the required formats:

- `REST id price qty`
- `FILL incoming resting price qty`
- `EXPIRE id qty`
- `CANCEL id qty`
- `REJECT id`
- `OPEN id side price qty`

At the end of processing, active resting orders are printed in their original arrival order.

## What Week 2 has to add

- Multi-client TCP server.
- JSON-based communication protocol.
- Multiple stock symbols.
- Client and order ownership.
- Cash and inventory validation.
- Concurrent request handling with deterministic sequencing.
- Market data snapshots.
- Execution reports.
- Performance and concurrency testing.

Week 1 deliberately excludes networking, concurrency and portfolio accounting.

## Validation targets

The ten-event worksheet predicts:

- Five fills.
- Seventeen shares traded.
- Total traded value of 1707.
- Two cancelled shares.
- Two expired market-order shares.
- One rejected cancellation.
- Final open order: G, buy one share at price 99.

The implementation must reproduce the supplied expected output exactly and pass all six mandatory test fixtures before independent validation.
