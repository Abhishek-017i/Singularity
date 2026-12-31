"""Replay lab prices and target weights. Optionally supply fee and slippage rates."""
import sys
from pathlib import Path
from typing import Iterator

# The lab verifier launches this file by path from its own working directory.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "lab2"

from .execution import Execution
from .inputs import ReplayInputs, parse_cli
from .portfolio import Portfolio


def replay(data: ReplayInputs) -> Iterator[str]:
    """Yield one ledger per run, using fresh account state and chronological inputs."""
    account = Portfolio(data.tickers)
    execution = Execution(data.fee, data.slippage)
    for index, session in enumerate(data.sessions):
        fills = execution.execute_open(account, session.day, session.opens)
        for fill in fills:
            yield (f"FILL {fill.day} {fill.ticker} {fill.shares} "
                   f"{fill.price:.4f} {fill.fee:.4f}")
        balance = account.close_day(session.closes, session.weights,
                                    last=index == len(data.sessions) - 1)
        yield f"DAY {balance.day} {balance.cash:.4f} {balance.equity:.4f}"


def main(argv=None) -> int:
    data = parse_cli(__doc__, argv)
    try:
        for line in replay(data):
            print(line)
    except (ValueError, ArithmeticError) as exc:
        print(f"Replay failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
