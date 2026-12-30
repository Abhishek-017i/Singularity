"""Bounded offline corporate-action checks. All deliveries live under temporary roots."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import tempfile
import time
import tracemalloc
from collections import Counter
from datetime import date
from pathlib import Path

from research.data_pipeline import adjustments as adj
from research.data_pipeline import corporate_action_sources as intake
from research.data_pipeline import corporate_actions as ca
from research.tests.support.reference_adjustments import Claim, decisions, expected, ids

PARSER = ca.ActionParser()
SCOPE = PARSER.scope
DATES = tuple(date(2024, 9, d) for d in (2,3,4,5,6,9,10,11,12,13,16,17,18,19))
START, EX, END = DATES[0], DATES[4], DATES[-1]
FUTURE = date(2024, 9, 20)
OWNERS = ("SEC_0011", "SEC_0012", "SEC_0014", "SEC_0020")


def identity(sid, session):
    intervals = SCOPE.spans[sid]
    return next((span for span in intervals if span["valid_from"] <= session.isoformat()
                 <= span["valid_to"]), None)


def raw(sid, session, prices=(90, 120, 60, 105, 7), number=1):
    m = identity(sid, session)
    provenance = adj.Provenance("synthetic.zip", "d"*64, number, ("synthetic:units",))
    return adj.RawBar(sid, m["historical_symbol"], m["historical_isin"], SCOPE.slots[sid],
                      session, prices, provenance)


def action(key, subject="Bonus 1:1", owner=OWNERS[0], day=EX, **extra):
    m = identity(owner, day)
    item = dict(symbol=m["historical_symbol"], isin=m["historical_isin"], subject=subject,
                series="EQ", noticeId=key, exDate=day.isoformat())
    item.update(extra)
    return item


def delivery(directory, records, *, fmt="json", filename="fixture", revision="v1"):
    # Even an accidental caller cannot point this fixture writer into the repository raw tree.
    if directory.resolve().is_relative_to(intake.STORE.parent.resolve()):
        raise ValueError("Use an isolated scratch directory")
    path = directory / (filename + "." + fmt)
    if fmt == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=sorted(set().union(*records)))
        writer.writeheader()
        writer.writerows(records)
        data = buffer.getvalue().encode("utf8")
    else:
        data = json.dumps(records, separators=(",", ":")).encode()
    path.write_bytes(data)
    meta = dict(source="synthetic", permission="fixture rights", format=fmt,
                acquired_at="2026-02-01T01:00:00Z", requested=list(intake.WINDOW), reported=None,
                revision=revision, url="https://example.org/actions", scope="all_equities_all_actions",
                date_basis="ex", sha256=hashlib.sha256(data).hexdigest())
    return path, meta


def load_events(directory, records, known, fmt="json"):
    root = directory / "cache"
    source, meta = delivery(directory, records, fmt=fmt)
    key, operation = intake.ingest(source, meta, root)
    if operation != "new" or intake.verify(root)[key]["sha256"] != meta["sha256"]:
        raise AssertionError("Unexpected first delivery")
    reviews = {(key, i): ca.Evidence((f"synthetic:{i}",), available_on=published,
                                    confirmed=True, boundary=date.fromisoformat(row["exDate"]))
               for i, (row, published) in enumerate(zip(records, known, strict=True), 1)}
    return tuple(PARSER.replay(root, reviews=reviews))


def generate(seed):
    """Draw economic terms before rendering synthetic English descriptions."""
    rng = random.Random(seed)
    history = []

    def add(slot, root, op, session, known, count):
        label = root + op
        if op == "cash":
            text, new, old = "Dividend - Re 1", 1, 1
        elif op == "cancel":
            text, new, old = "Cancelled: Bonus 1:1", 1, 1
        else:
            new, old, text = rng.choice([
                (1+count, 1, f"Stock split {count+1}:1 new:old"),
                (1, count+1, f"Consolidation {count+1}:1 old:new"),
                (count+3, 3, f"Bonus {count}:3"),
                (5, 2, "Face value split from Rs.5 to Rs.2."),
            ])
            if op == "change":
                text = "Revised: " + text
        link = {}
        if op in ("cancel","change"):
            link["cancels" if op == "cancel" else "supersedes"] = root
        else:
            label = root
        record = action(label, text, slot, session, sample=str(seed), **link)
        history.append(Claim(slot,root,label,op,session,known,new,old,record))

    for i, slot in enumerate(OWNERS[:3]):
        anchor = str(seed) + "-" + str(i)
        first_day = DATES[rng.randint(1,4)]
        kind = (seed+i) % 10
        add(slot, anchor, "start", first_day, START, rng.randint(1,71))
        if kind == 0:
            history.append(history[-1])
        if kind in (1,2,3,4,5,6,7):
            when = {3:None,4:FUTURE,5:START}.get(kind, DATES[6])
            add(slot, anchor, "change", DATES[7] if kind == 6 else first_day,
                when, rng.randint(1,71))
        if kind in (2,7):
            add(slot, anchor, "cancel", first_day, DATES[11] if kind==2 else FUTURE, 0)
        if kind == 8:
            add(slot, anchor+"?", "start", first_day, START, 7)
        if kind == 9:
            add(slot, anchor+"$", "cash", first_day, START, 1)
        add(slot, anchor+"next", "start", rng.choice([DATES[9],DATES[11],END,FUTURE]),
            rng.choice([None, START, DATES[8], END, FUTURE]), rng.randint(1,31))
    rng.shuffle(history)
    return history


def projection(out):
    legs = tuple((e.event_id,e.version_id,e.boundary,e.ratio) for e in out.applied)
    alerts = tuple(sorted((e.event_id,e.version_id) for e in out.issues))
    return (out.status.value,out.coverage.value,legs,alerts,out.price_factor,out.volume_factor,
            out.adjusted_ohlcv)


def differential(histories=1000):
    counts = Counter()
    checksum = hashlib.sha256()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="actions-check-") as folder:
        for seed in range(histories):
            spec = generate(seed)
            fmt = "csv" if seed % 2 else "json"
            work = Path(folder) / str(seed)
            work.mkdir()
            # CSV preserves empty fields, so render the union of columns explicitly.
            if fmt == "csv":
                keys = set().union(*(s.raw for s in spec))
                for item in spec:
                    for key in keys:
                        item.raw.setdefault(key, "")
            parsed = load_events(work, [item.raw for item in spec], [x.known for x in spec], fmt)
            if tuple((e.event_id,e.version_id) for e in parsed) != tuple(map(ids,spec)):
                raise AssertionError(("notice ID mismatch",seed))
            counts[fmt] += 1
            counts["notices"] += len(parsed)
            for cutoff in (None,END):
                mode = adj.Mode.PIT if cutoff else adj.Mode.RETROSPECTIVE
                owners = {slot for i,slot in enumerate(OWNERS[:3]) if (seed+i)%2}
                proofs = [adj.CoverageProof(sid,START,END,END,"synthetic:closed") for sid in sorted(owners)]
                engine = adj.AdjustmentBook(reversed(parsed),mode=mode,horizon=END,as_of=cutoff,coverage=proofs)
                outcome = decisions(spec,END,cutoff)
                for i, sid in enumerate(OWNERS):
                    for j, day in enumerate(DATES):
                        base = 10 + (seed*31 + 5*i + j)%4000
                        prices = (base,base+2,base-3,base+1,(seed+7*i+j)%881)
                        source_bar = raw(sid,day,prices,number=j+1)
                        result = engine.adjust(source_bar)
                        oracle = expected(sid,day,prices,outcome,sid in owners,i==3)
                        actual = projection(result)
                        if actual != oracle or result.raw is not source_bar or result.as_of != cutoff:
                            raise AssertionError((seed,sid,day,cutoff,actual,oracle))
                        counts["comparisons"] += 1
                        counts[mode.value] += 1
                        counts[result.status.value] += 1
                        counts["legs"] += len(result.applied)
                        checksum.update(repr(actual).encode()+b"\n")
    if counts["comparisons"] < 100000:
        raise AssertionError("Insufficient completed comparisons")
    return dict(histories=histories,counts=dict(counts),sha256=checksum.hexdigest(),
                seconds=round(time.perf_counter()-started,3))


def stress():
    """Use approved selection labels and sessions, never actual prices or notices."""
    days = PARSER.calendar.expected_trading_sessions(date(2021,1,1),date(2025,12,31))
    slots = sorted(SCOPE.slots)
    if (len(slots),len(days)) != (60,1240):
        raise AssertionError("Unexpected scope")
    with tempfile.TemporaryDirectory(prefix="isolated-scale-") as folder:
        work = Path(folder)
        rows, known = [], []
        for sid in slots:
            available = [d for d in days if identity(sid,d)]
            for i in range(1,5):
                rows.append(action(f"trial-{sid}-{i}",f"Bonus {i}:3",sid,available[i*len(available)//5]))
                known.append([START,available[0],None,date(2026,1,8)][i-1])
        # First knowledge predates the first action, even on shorter simulated histories.
        events = load_events(work,rows,known)
        source,meta = delivery(work,rows)
        start = time.perf_counter()
        for _ in range(20):
            if intake.ingest(source,meta,work/"cache")[1] != "duplicate":
                raise AssertionError("Duplicate receipt")
        repeat = time.perf_counter()-start
        if len(intake.verify(work/"cache")) != 1:
            raise AssertionError("Repeated delivery changed receipt count")
    def bars():
        for i, d in enumerate(days):
            for sid in slots:
                if identity(sid,d):
                    yield raw(sid,d,number=i+1)
                else:
                    # A negative control, not a guessed pre-listing historical binding.
                    src = adj.Provenance("synthetic.zip","d"*64,i+1,("synthetic:missing-span",))
                    yield adj.RawBar(sid,"NO_LISTING","UNASSIGNED",SCOPE.slots[sid],d,(1,1,1,1,0),src)

    def measure(mode, order):
        counts = Counter()
        sha = hashlib.sha256()
        cutoff = days[-1] if mode == adj.Mode.PIT else None
        tracemalloc.start()
        start = time.perf_counter()
        plan = adj.AdjustmentBook(order,mode=mode,horizon=days[-1],as_of=cutoff)
        built = time.perf_counter()
        for item in plan.stream(bars()):
            counts[item.status.value] += 1
            counts["cells"] += 1
            counts["legs"] += len(item.applied)
            if item.price_factor is not None and item.price_factor*item.volume_factor != 1:
                raise AssertionError("Reciprocal product")
            if item.coverage != adj.Coverage.UNKNOWN:
                raise AssertionError("Unauthorized inventory claim")
            sha.update((repr(item)+"\n").encode("utf8"))
            if counts["cells"] % 24800 == 0:
                counts["memory_"+str(counts["cells"])] = tracemalloc.get_traced_memory()[0]
        stop = time.perf_counter()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        if counts["cells"] != 74400:
            raise AssertionError("Lost rows")
        return dict(counts=counts,sha256=sha.hexdigest(),build=round(built-start,4),
                    stream=round(stop-built,4),per_second=int(counts["cells"]/(stop-built)),peak=peak)
    output = {}
    for mode in adj.Mode:
        first = measure(mode,events)
        second = measure(mode,reversed(events))
        if first["sha256"] != second["sha256"] or first["counts"]["legs"] != second["counts"]["legs"]:
            raise AssertionError("Ordering affected output")
        output[mode.value] = [first,second]
    with tempfile.TemporaryDirectory(prefix="dense-scale-") as temp:
        dense = [action(f"unit-{i}","Bonus 1:1",day=d) for i,d in enumerate(days[1:501])]
        ledger = load_events(Path(temp),dense,[days[0]]*len(dense))
        plan = adj.AdjustmentBook(ledger,mode=adj.Mode.PIT,horizon=days[-1],as_of=days[-1])
        if plan.adjust(raw(OWNERS[0],days[0])).volume_factor != 2**500:
            raise AssertionError("Incorrect long chain")
        larger = [action(f"limit-{i}","Bonus 1:1",day=d) for i,d in enumerate(days[1:513])]
        other = Path(temp)/"other"
        other.mkdir()
        try:
            approved = load_events(other,larger,[days[0]]*len(larger))
            adj.AdjustmentBook(approved,mode=adj.Mode.RETROSPECTIVE,horizon=days[-1],as_of=None)
        except adj.ResourceLimit:
            output["dense"] = "500 exact; 512 refused"
        else:
            raise AssertionError("Missing factor cap")
    output["repeated_imports_s"] = round(repeat,4)
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job",choices=("differential","stress"))
    config = cli.parse_args()
    answer = differential() if config.job == "differential" else stress()
    print(json.dumps(answer,sort_keys=True,indent=2))
