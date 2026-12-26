"""Test-only single-stock specification. No production imports or price indexes."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Event:
    kind: str
    key: str
    side: str = ""
    price: int = 0
    qty: int = 0


@dataclass(frozen=True)
class Outcome:
    key: str
    status: str
    fills: tuple[tuple[str, str, int, int], ...] = ()
    resting: int = 0
    expired: int = 0
    cancelled: int = 0


@dataclass
class Record:
    event: Event
    sequence: int
    left: int
    status: str = "RESTING"
    executed: int = 0
    cancelled: int = 0
    expired: int = 0


class ReferenceBook:
    """Append-only acceptance history; active records stay in input order."""

    def __init__(self):
        self.history: list[Record] = []
        self.active: list[Record] = []
        self.shares = self.value = 0

    def process(self, event: Event) -> Outcome:
        key = event.key
        rejected = Outcome(key, "REJECT")
        if type(key) is not str or not re.fullmatch(r"\S+", key):
            return rejected
        if event.kind == "X":
            for record in self.active:
                if record.event.key == key:
                    self.active.remove(record)
                    record.cancelled = record.left
                    record.left = 0
                    record.status = "CANCELLED"
                    return Outcome(key, "CANCELLED", cancelled=record.cancelled)
            return rejected

        if (event.kind not in ("L", "M") or event.side not in ("B", "S")
                or type(event.qty) is not int or event.qty < 1 or type(event.price) is not int
                or (event.price < 1 if event.kind == "L" else event.price != 0)
                or any(row.event.key == key for row in self.history)):
            return rejected

        incoming = Record(event, len(self.history) + 1, event.qty)
        self.history.append(incoming)
        candidates = [row for row in self.active if row.event.side != event.side]
        if event.side == "B":
            candidates.sort(key=lambda r: (r.event.price, r.sequence))
        else:
            candidates.sort(key=lambda r: (-r.event.price, r.sequence))

        fills = []
        for maker in candidates:
            if incoming.left == 0:
                break
            price = maker.event.price
            if event.kind == "L":
                if event.side == "B" and price > event.price:
                    break
                if event.side == "S" and price < event.price:
                    break
            amount = min(maker.left, incoming.left)
            fills.append((key, maker.event.key, price, amount))
            for participant in (maker, incoming):
                participant.left -= amount
                participant.executed += amount
                if participant.left == 0:
                    participant.status = "FILLED"
            self.shares += amount
            self.value += price * amount

        self.active = [row for row in self.active if row.left]
        if incoming.left:
            if event.kind == "M":
                incoming.status = "EXPIRED"
                incoming.expired = incoming.left
                incoming.left = 0
            else:
                self.active.append(incoming)
        return Outcome(key, incoming.status, tuple(fills), incoming.left, incoming.expired)

    def open_lines(self) -> list[str]:
        return [f"OPEN {r.event.key} {r.event.side} {r.event.price} {r.left}" for r in self.active]

    def check(self):
        executed = original = other = 0
        for index, row in enumerate(self.history, 1):
            assert row.sequence == index
            assert row.event.qty == row.left + row.executed + row.cancelled + row.expired
            assert min(row.left, row.executed, row.cancelled, row.expired) >= 0
            original += row.event.qty
            executed += row.executed
            other += row.left + row.cancelled + row.expired
        assert executed == 2 * self.shares and original == executed + other
        assert self.active == [r for r in self.history if r.status == "RESTING"]
        assert all(r.left > 0 and r.event.kind == "L" for r in self.active)


def render(source: bytes) -> tuple[bytes, bytes]:
    """Independent file expectation with explicit LF output and native stderr newlines."""
    import os

    book = ReferenceBook()
    lines = []
    diagnostics = []
    for number, line in enumerate(source.decode("utf-8-sig").split("\n"), 1):
        tokens = line.split()
        if not tokens:
            continue
        if len(tokens) == 1:
            diagnostics.append(f"line {number}: missing order ID{os.linesep}")
            continue
        key = tokens[1]
        if tokens[0] == "X" and len(tokens) == 2:
            event = Event("X", key)
        elif len(tokens) == 5 and tokens[0] in ("L", "M") and all(
            re.fullmatch("[0-9]+", field) for field in tokens[3:]
        ):
            try:
                event = Event(tokens[0], key, tokens[2], int(tokens[3]), int(tokens[4]))
            except ValueError:
                lines.append(f"REJECT {key}")
                continue
        else:
            lines.append(f"REJECT {key}")
            continue
        result = book.process(event)
        for incoming, maker, price, volume in result.fills:
            lines.append(f"FILL {incoming} {maker} {price} {volume}")
        if result.status == "REJECT":
            lines.append(f"REJECT {key}")
        elif result.cancelled:
            lines.append(f"CANCEL {key} {result.cancelled}")
        elif result.expired:
            lines.append(f"EXPIRE {key} {result.expired}")
        elif result.resting:
            lines.append(f"REST {key} {event.price} {result.resting}")
    lines.extend(book.open_lines())
    return "".join(line + "\n" for line in lines).encode(), "".join(diagnostics).encode()
