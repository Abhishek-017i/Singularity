# Exchange & Matching Engine (`exchange/`)

- **Builder:** Saksham (Lab 2) / Abhishek (Execution Half)
- **Validator:** Abhishek / Aryan
- **Purpose:** Price-time priority Limit Order Book (LOB) and matching engine, decoupled from TCP/JSON networking (Contract 2).

## Running the single-stock lab

From the repository root, use Python 3.10 or newer. The engine uses the standard
library. The tests use pytest. The default file is `orders.txt` in the working
directory. An optional positional path selects another file.

```powershell
python exchange/book.py
python exchange/book.py path/to/orders.txt
python -m exchange.book path/to/orders.txt
python -m pytest exchange/tests -q
python -m pytest -q
```

## Event contract

Supply one whitespace-separated command per UTF-8 line. Blank lines are ignored.
IDs are case-sensitive nonempty tokens reserved permanently on acceptance.
Numeric fields use unsigned ASCII decimal digits. Quantities are positive shares.

| Input | Action |
|---|---|
| `L id side price qty` | Buy or sell at a positive integer limit. |
| `M id side 0 qty` | Sweep the opposite side and expire any remainder. |
| `X id` | Cancel the outstanding quantity of a resting order. |

The side token is either `B` or `S`. Standard output contains only event records.
Each `FILL incoming resting price qty` executes at the resting price in price-time
order. A remainder produces `REST id price qty` for a limit or `EXPIRE id qty`
for a market order. A successful cancellation produces `CANCEL id qty`.
Rejected rows produce `REJECT id` using the second token. As a local diagnostic
policy, a nonblank line without that token produces `line N: missing order ID`
on stderr only. Processing continues. At EOF, `OPEN id side price qty` lists
active orders in original arrival order across both sides.

## Engine boundaries

`parser.py` validates command structure. `book.py` handles files, dispatch and
formatting. `models.py` defines records. `order_book.py` owns the registry,
price dictionaries and FIFO queues. Its synchronous `submit_order` and
`cancel_order` return frozen results and raise `ValueError` on invalid requests.
Cancellation reports the removed remainder in `cancelled_quantity` before the
terminal record's outstanding quantity becomes zero. Registry insertion order
preserves arrival order because accepted records are retained.

This lab processes one security sequentially in memory. Best-price lookup scans
price levels and cancellation scans one queue. Historical IDs accumulate for
the life of the book. Networking, concurrency and portfolio accounting are
outside this phase. The worksheet is a local prediction. Local official fixture
comparison (7/7 byte-identical), custom fixture verification, and automated
test/mutation/performance campaigns have passed. The [validation log](../VALIDATION.md) records Abhishek’s approval of Lab 2 at commit 16e7213.
