"""Sequential file adapter for the single-stock engine."""

import argparse
import sys
from pathlib import Path

if not __package__:
    # Direct script execution puts exchange/ rather than its parent on sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exchange.models import CancellationResult, ExecutionResult, OrderStatus
from exchange.order_book import OrderBook
from exchange.parser import Cancellation, ParseError, Submission, parse_line


def format_result(
    command: Submission | Cancellation, result: ExecutionResult | CancellationResult
) -> list[str]:
    """Render fills before any remainder for the same event."""
    if isinstance(result, CancellationResult):
        return [f"CANCEL {result.order_id} {result.cancelled_quantity}"]
    lines = [
        f"FILL {t.incoming_order_id} {t.resting_order_id} {t.price} {t.quantity}"
        for t in result.trades
    ]
    if result.status is OrderStatus.RESTING:
        assert isinstance(command, Submission)
        lines.append(f"REST {result.order_id} {command.price} {result.remaining_quantity}")
    elif result.status is OrderStatus.EXPIRED:
        lines.append(f"EXPIRE {result.order_id} {result.expired_quantity}")
    return lines


def run(path: Path) -> None:
    """Process a UTF-8 stream, then report live orders in registration order."""
    book = OrderBook()
    with path.open(encoding="utf-8-sig") as source:
        for number, line in enumerate(source, 1):
            try:
                command = parse_line(line)
            except ParseError as error:
                if error.order_id is None:
                    print(f"line {number}: {error}", file=sys.stderr)
                else:
                    print(f"REJECT {error.order_id}")
                continue
            if command is None:
                continue
            try:
                if isinstance(command, Cancellation):
                    result = book.cancel_order(command.order_id)
                else:
                    result = book.submit_order(command.order_id, command.order_type, command.side,
                                               command.price, command.quantity)
            except ValueError:
                print(f"REJECT {command.order_id}")
                continue
            for event in format_result(command, result):
                print(event)

    for order in book.orders.values():
        if order.status is OrderStatus.RESTING:
            print(f"OPEN {order.order_id} {order.side.value} {order.price} {order.remaining_quantity}")


if __name__ == "__main__":
    # Redirected Windows stdout otherwise translates each LF into CRLF.
    sys.stdout.reconfigure(newline="\n")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_file", nargs="?", type=Path, default=Path("orders.txt"))
    args = parser.parse_args()
    try:
        run(args.input_file)
    except (OSError, UnicodeError) as error:
        parser.error(str(error))
