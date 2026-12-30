"""Slow independent synthetic unit ledger, with no production imports."""
from fractions import Fraction


def ledger(prices, quantity, security, session, terms, horizon, cutoff):
    """terms = (security, trading boundary, known date, final count, initial count)."""
    # Retain unreduced integer counts, then compare total notional per old holding.
    before = after = 1
    for owner, boundary, known, new_units, old_units in terms:
        if owner != security or session >= boundary or boundary > horizon:
            continue
        if cutoff is not None and (known is None or known > cutoff):
            continue
        before *= old_units
        after *= new_units
    levels = tuple(Fraction(amount * before, after) for amount in prices)
    return Fraction(before, after), Fraction(after, before), (*levels, Fraction(quantity * after, before))



# Independent notice replay for the bounded synthetic grammar in Phase 1C.4.9.
# Ground truth stores economic counts and notice operations before rendering text.
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import hashlib
import json


@dataclass(frozen=True)
class Claim:
    owner: str
    root: str
    record: str
    op: str
    boundary: date
    known: date | None
    final: int
    initial: int
    raw: dict


def _hash(value):
    data = json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n"
    return hashlib.sha256(data.encode()).hexdigest()


def ids(claim):
    # The independent generator emits only flat string-keyed notices.
    return (_hash(["synthetic", "notice", claim.root]),
            _hash(["synthetic", ["object", sorted(claim.raw.items())]]))


def decisions(claims, end, cutoff):
    """Oracle over generated direct-root histories. No production imports."""
    pending = defaultdict(dict)
    for notice in claims:
        if cutoff and (notice.known is None or notice.known > cutoff):
            continue
        pending[notice.root][ids(notice)[1]] = notice
    winners = defaultdict(list)
    unresolved = defaultdict(list)
    for family in pending.values():
        copies = list(family.values())
        if len(copies) > 1 and (None in {v.known for v in copies}
                                or len({v.known for v in copies}) < len(copies)):
            unresolved[copies[0].owner].extend(ids(v) for v in copies if v.boundary <= end)
            continue
        winner = max(copies, key=lambda n: n.known or date.min)
        if winner.boundary > end or winner.op == "cancel":
            continue
        if winner.op == "cash":
            unresolved[winner.owner].append(ids(winner))
        else:
            winners[winner.owner, winner.boundary].append(winner)
    eligible = defaultdict(list)
    for (slot, _), group in sorted(winners.items()):
        if len(group) == 1:
            eligible[slot].append(group[0])
        else:
            unresolved[slot].extend(ids(e) for e in group)
    return eligible, unresolved


def expected(slot, session, units, result, complete, blocked):
    """Expected public projection, including ordered roots, versions and decision state."""
    if blocked:
        return ("identity_blocked", "unknown", (), (), None, None, None)
    active, warnings = result
    actions = [leg for leg in active[slot] if leg.boundary > session]
    legs = tuple((*ids(t), t.boundary, Fraction(t.final, t.initial)) for t in actions)
    issues = tuple(sorted(warnings[slot]))
    initial = final = 1
    for leg in actions:
        initial *= leg.initial
        final *= leg.final
    levels = tuple(Fraction(value * initial, final) for value in units[:4])
    volume = Fraction(units[4] * final, initial)
    if issues:
        status = "unresolved_actions"
    elif not complete:
        status = "unverified_coverage"
    elif legs:
        status = "adjusted"
    else:
        status = "verified_no_applicable_action"
    return (status, "verified_complete" if complete else "unknown", legs, issues,
            Fraction(initial, final), Fraction(final, initial), (*levels, volume))
