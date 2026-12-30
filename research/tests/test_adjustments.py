"""Synthetic action chains. The approved registry supplies keys only."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_EVEN, localcontext, Inexact
from fractions import Fraction
import itertools

from hypothesis import given, settings, strategies as st
import pytest

from research.data_pipeline import adjustments as adj
from research.data_pipeline import corporate_actions as ca
from research.tests.support.reference_adjustments import ledger

PARSER = ca.ActionParser()
INFY = ("SEC_0011", "INFY", "INE009A01021", "INFY")
ITC = ("SEC_0012", "ITC", "INE154A01025", "ITC")
DAY = date(2024, 9, 12)
EARLY = date(2024, 9, 10)
BEFORE = date(2024, 9, 11)
LATE = date(2024, 9, 13)
AFTER = date(2024, 9, 16)
END = date(2024, 9, 17)
SRC = adj.Provenance("fixture.zip", "a"*64, 2, ("fixture:raw",))
PRICES = (100, 125, 75, 110, 7)


def bar(day=BEFORE, identity=INFY, units=PRICES):
    return adj.RawBar(*identity, day, units, SRC)


def notice(text="Bonus 1:1", key="A", day=DAY, known=EARLY, identity=INFY, *, reviewed=True,
           boundary=True, ordinal=1, **extra):
    _, symbol, isin, _ = identity
    raw = dict(symbol=symbol, isin=isin, subject=text, series="EQ", noticeId=key,
               exDate=day.isoformat())
    raw.update(extra)
    proof = ca.Evidence(("synthetic:" + key,), available_on=known,
                        boundary=day if boundary else None, confirmed=reviewed)
    return PARSER.parse(raw, source="fixture", checksum=ca.intake.digest(ca.intake.canonical(raw)),
                        ordinal=ordinal, evidence=proof)


def book(*events, horizon=END, cutoff=None, **kwargs):
    mode = adj.Mode.PIT if cutoff else adj.Mode.RETROSPECTIVE
    return adj.AdjustmentBook(events, mode=mode, horizon=horizon, as_of=cutoff, **kwargs)


def proof(start=EARLY, finish=END, known=END):
    return adj.CoverageProof(INFY[0], start, finish, known, "fixture:complete")


def review(*events, known=DAY):
    legs = tuple((e.event_id, e.version_id, e.ratio) for e in events)
    return adj.SameDayReview(INFY[0], DAY, known, legs, "fixture:independent-order-and-basis")


@pytest.mark.parametrize("description,quantity,expected", [
    ("Stock split 2:1 new:old", 2, 50),
    ("Face value split from Rs.5 to Rs.2.", Fraction(5,2), 40),
    ("Bonus 3:1", 4, 25), ("Bonus 2:3", Fraction(5,3), 60),
    ("Consolidation from five old shares into one new share.", Fraction(1,5), 500),
    ("Reverse split 1:5 new:old", Fraction(1,5), 500),
])
def test_known_units(description, quantity, expected):
    event = notice(description)
    initial = bar()
    view = book(event, coverage=[proof()])
    result = view.adjust(initial)
    assert result.volume_factor == quantity and result.price_factor == 1 / Fraction(quantity)
    assert result.adjusted_ohlcv[0] == expected
    assert result.adjusted_ohlcv[4] == 7 * quantity
    assert result.status == adj.State.ADJUSTED and result.raw is initial
    assert result.event_ids == (event.event_id,)
    assert result.applied[0].version_id == event.version_id
    assert result.applied[0].evidence == event.evidence_refs
    assert result.applied[0].source_checksum == event.source_checksum
    assert initial.ohlcv == PRICES and result.raw.provenance == SRC
    assert view.adjust(initial) == result
    assert result.raw.historical_symbol == "INFY" and result.mode == adj.Mode.RETROSPECTIVE
    assert result.horizon == END and result.as_of is None
    with pytest.raises(FrozenInstanceError):
        initial.ohlcv = result.adjusted_ohlcv
    with pytest.raises(TypeError):
        view.adjust(result)


def test_empty_window_and_coverage():
    out = book().adjust(bar())
    assert out.status == adj.State.UNVERIFIED and out.coverage == adj.Coverage.UNKNOWN
    assert out.adjusted_ohlcv == PRICES and out.reasons == ("unknown_coverage",)
    verified = book(coverage=[proof()]).adjust(bar())
    assert verified.status == adj.State.NO_ACTION and verified.coverage == adj.Coverage.VERIFIED
    assert verified.price_factor == verified.volume_factor == 1 and not verified.event_ids
    assert verified.coverage_refs == ("fixture:complete",)
    assert book(coverage=[proof(start=DAY)]).adjust(bar()).coverage == adj.Coverage.UNKNOWN
    assert book(coverage=[proof(finish=DAY)]).adjust(bar()).coverage == adj.Coverage.UNKNOWN
    assert book(coverage=[proof(known=date(2024,9,18))], cutoff=END).adjust(bar()) == book(cutoff=END).adjust(bar())
    assert book(coverage=[proof()]).adjust(bar(identity=ITC)).coverage == adj.Coverage.UNKNOWN


def test_chain_boundaries_and_provenance():
    a = notice("Bonus 1:1")
    b = notice("Bonus 3:1", "B", AFTER, LATE)
    c = notice("Bonus 1:1", "C", END, AFTER, ITC)
    engine = book(c, b, a)
    assert engine.adjust(bar()).volume_factor == 8
    assert engine.adjust(bar()).event_ids == (a.event_id,b.event_id)
    assert engine.adjust(bar(DAY)).volume_factor == 4
    assert engine.adjust(bar(LATE)).event_ids == (b.event_id,)
    assert engine.adjust(bar(AFTER)).volume_factor == 1
    assert engine.adjust(bar(END)).event_ids == ()
    assert engine.adjust(bar(identity=ITC)).volume_factor == 2
    assert book(a, horizon=BEFORE).adjust(bar(EARLY)).volume_factor == 1
    assert book(a, horizon=DAY).adjust(bar()).volume_factor == 2
    assert engine.adjust(bar()) == book(a,b,c).adjust(bar())
    assert book(a,a).adjust(bar()) == book(a).adjust(bar())
    assert book(a,replace(a,ordinal=3)).adjust(bar()).volume_factor == 2


def test_basis_and_visibility():
    split = notice("Stock split 2:1 new:old", known=LATE)
    assert book(split).adjust(bar()).volume_factor == 2
    assert book(split, horizon=DAY, cutoff=DAY).adjust(bar()).volume_factor == 1
    assert book(split, horizon=DAY, cutoff=LATE).adjust(bar()).volume_factor == 2
    assert book(notice(), horizon=BEFORE, cutoff=BEFORE).adjust(bar(EARLY)).volume_factor == 1
    for invisible in (notice(known=None), notice(known=END), notice(publicationDate=END.isoformat()),
                      notice(announcementDate=END.isoformat()), notice(caBroadcastDate=END.isoformat())):
        assert book(invisible,horizon=DAY,cutoff=DAY).adjust(bar()) == book(horizon=DAY,cutoff=DAY).adjust(bar())
    for other in (notice(day=END), notice("Rights",day=AFTER)):
        assert book(other,horizon=DAY,cutoff=END).adjust(bar()).event_ids == ()
    assert book(notice(known=None)).adjust(bar()).volume_factor == 2
    with pytest.raises(ValueError):
        book(cutoff=EARLY)
    with pytest.raises(ValueError):
        adj.AdjustmentBook([],mode=adj.Mode.PIT,horizon=DAY,as_of=None)
    with pytest.raises(ValueError):
        adj.AdjustmentBook([],mode=adj.Mode.RETROSPECTIVE,horizon=DAY,as_of=DAY)
    with pytest.raises(ValueError):
        adj.AdjustmentBook([],mode="retro",horizon=DAY,as_of=None)
    with pytest.raises(ValueError):
        book(horizon=date(2024,9,14))
    with pytest.raises(ValueError):
        book(cutoff=DAY,horizon=DAY).adjust(bar(LATE))
    with pytest.raises(ValueError):
        book().adjust(bar(date(2024,9,14)))


def test_revisions_and_withdrawals():
    first = notice()
    revised = notice("Revised: Bonus 2:1", "B", known=LATE, supersedes="A")
    revoked = notice("Cancelled: Bonus 2:1", "C", known=AFTER, cancels="A")
    versions = (first,revised,revoked)
    for order in itertools.permutations(versions):
        assert book(*order).adjust(bar()).event_ids == ()
        assert book(*order,horizon=DAY,cutoff=DAY).adjust(bar()).volume_factor == 2
        assert book(*order,horizon=DAY,cutoff=LATE).adjust(bar()).volume_factor == 3
        assert book(*order,horizon=DAY,cutoff=AFTER).adjust(bar()).volume_factor == 1
    assert book(first,revised).adjust(bar()).event_ids == (first.event_id,)
    assert book(first,revised).adjust(bar()).applied[0].version_id == revised.version_id
    moved = notice("Revised: Bonus 3:1","D",AFTER,LATE,supersedes="A")
    assert not book(moved,first,horizon=LATE,cutoff=LATE).adjust(bar()).event_ids
    assert book(moved,first,horizon=DAY,cutoff=DAY).adjust(bar()).volume_factor == 2
    for conflict in (replace(revised, availability=None),replace(revised, availability=EARLY),
                     notice("Bonus 3:1"),notice("Bonus 2:1", "B")):
        r = book(first, conflict).adjust(bar())
        assert not r.applied and r.issues
    assert book(revised).adjust(bar()).status == adj.State.PARTIAL
    with pytest.raises(ValueError):
        book(*ca.reconcile([first,first]))


def test_verified_joint_review_and_conflicts():
    a = notice("Bonus 1:1")
    b = notice("Stock split 3:1 new:old", "B")
    certificate = review(b,a)
    assert not book(a,b).adjust(bar()).event_ids
    assert book(b,a,reviews=[certificate]).adjust(bar()).volume_factor == 6
    combined = book(a,b,a,reviews=[certificate,certificate]).adjust(bar())
    assert combined.event_ids == (b.event_id,a.event_id)
    assert all(x.relationship_ref == certificate.reference for x in combined.applied)
    for invalid in ([review(a,b),certificate], [replace(certificate,available_on=date(2024,9,9))],
                    [review(a,notice("Bonus 2:1","B"))], [replace(certificate,boundary=LATE)]):
        assert not book(a,b,reviews=invalid).adjust(bar()).event_ids
    assert not book(a,b,reviews=[replace(certificate,available_on=AFTER)],
                    horizon=DAY,cutoff=DAY).adjust(bar()).applied
    assert book(a,b,reviews=[certificate],horizon=DAY,cutoff=DAY).adjust(bar()).volume_factor == 6
    unresolved = notice("Stock split 3:1 new:old", "B", reviewed=False)
    assert not book(a,unresolved,reviews=[certificate]).adjust(bar()).applied
    unknown = notice("Stock split 3:1 new:old", "B", known=None)
    assert not book(a,unknown,reviews=[certificate]).adjust(bar()).applied
    future = notice("Bonus 3:1","another",known=AFTER)
    assert book(a,future,horizon=DAY,cutoff=DAY).adjust(bar()).volume_factor == 2


def test_evidence_boundaries():
    for e in (notice(boundary=False),notice(day=date(2024,9,14)),
              notice(exDate=None),notice("Stock split 2:1"),notice(reviewed=False),
              notice(exDate=BEFORE.isoformat()),notice("Bonus 1:1 & rights")):
        r = book(e).adjust(bar())
        assert r.status == adj.State.PARTIAL and r.issues and not r.applied
    assert book(notice(recDate=AFTER.isoformat())).adjust(bar()).volume_factor == 2
    assert not book(notice(boundary=False,recDate=DAY.isoformat())).adjust(bar()).applied
    foreign = notice(symbol="UNSELECTED",isin="INE100Z01012")
    assert book(foreign).unassigned
    wrong = replace(notice(), security_id=ITC[0])
    assert not book(wrong).adjust(bar(identity=ITC)).applied
    assert book(wrong).adjust(bar()).issues


@pytest.mark.parametrize("description",["Dividend - INR 1","Special Dividend","Rights Issue",
                                       "Demerger","Merger","Capital reduction","AGM","Unclear"])
def test_manual_economics(description):
    issue = notice(description,"B")
    result = book(issue,notice(),coverage=[proof()]).adjust(bar())
    assert result.status == adj.State.PARTIAL and result.volume_factor == 2
    assert result.issues[0].version_id == issue.version_id
    assert result.issues[0].category == issue.category
    assert result.issues[0].evidence == issue.evidence_refs
    assert not book(issue).adjust(bar(identity=ITC)).issues



@pytest.mark.parametrize("slot,label", [("SEC_0020","VBL"),("SEC_0042","AFFLE"),("SEC_0052","NAVA")])
def test_quarantine(slot, label):
    span = PARSER.scope.spans[slot][-1]
    pair = (slot, span["historical_symbol"], span["historical_isin"], label)
    raw = bar(date(2025,3,4), pair)
    output = book(horizon=date(2025,3,6)).adjust(raw)
    assert output.raw is raw and output.status == adj.State.BLOCKED
    assert output.adjusted_ohlcv is output.price_factor is output.volume_factor is None
    assert output.reasons == ("quarantined_history",) and not output.applied


def test_historical_binding_and_ticker_rename():
    original = ("SEC_0014", "LTI", "INE214T01019", "LTM")
    successor = (original[0],"LTIM",original[2],"LTM")
    old = bar(date(2022,12,2), original)
    engine = book(notice(identity=successor), cutoff=END)
    adjusted = engine.adjust(old)
    assert adjusted.volume_factor == 2
    assert adjusted.raw.historical_symbol == "LTI" and adjusted.raw.universe_ticker == "LTM"
    assert engine.adjust(bar(date(2022,12,5), successor)).volume_factor == 2
    for mismatch in (replace(old,historical_symbol="LTM"), replace(old,historical_symbol="LTIM"),
                     replace(old, historical_isin=ITC[2]),replace(old, historical_isin="bad"),
                     replace(old, security_id=INFY[0], universe_ticker="INFY"),
                     replace(old, universe_ticker="LTI"),replace(old, security_id="unknown")):
        assert engine.adjust(mismatch).status == adj.State.BLOCKED
    atgl = ("SEC_0021","ATGL","INE399L01023","ATGL")
    ancestor = (atgl[0],"ADANIGAS",atgl[2],"ATGL")
    notice_late = notice(identity=atgl)
    assert book(notice_late).adjust(bar(identity=atgl)).volume_factor == 2
    assert book(notice_late,cutoff=END).adjust(bar(identity=atgl)).status == adj.State.BLOCKED
    assert book(notice_late,cutoff=END).adjust(bar(date(2021,1,12), ancestor)).event_ids == ()


@pytest.mark.parametrize("data", [
    (0,1,0,1,33), (-1,4,1,1,1), (1,2,3,1,0), (1,1,1,2,3),
    (1,1,1,1,-1), (1,1,1,1,Fraction(4,3)), (1,1,1,1,True), (1,1,1,1,2.0),
    (1.0,1,1,1,1), (Decimal("Infinity"),1,1,1,1), (1,1,1,Decimal("NaN"),1),
    (1,1,1,1,Decimal("sNaN")), (1,1,1,1), [1,1,1,1,1],
])
def test_invalid_units(data):
    with pytest.raises(ValueError):
        bar(units=data)


def test_raw_limits_and_decimal_display():
    for huge in (1 << 256,Decimal("1e-71"),Decimal("1e99999999"),Decimal("3"*71)):
        with pytest.raises(adj.ResourceLimit):
            bar(units=(1,huge,1,1,1))
    values = (Decimal("100.10"), Decimal("101.0"), Decimal("99.9"), Fraction(301,3), 0)
    raw = bar(units=values)
    v = book(notice("Bonus 2:3"))
    before = v.adjust(raw)
    with localcontext() as ctx:
        ctx.prec = 2
        ctx.traps[Inexact] = True
        assert v.adjust(raw) == before
        assert before.adjusted_ohlcv[-1] == 0
        assert adj.display(Fraction(2,3), precision=3, rounding=ROUND_DOWN) == Decimal("0.666")
        assert adj.display(Fraction(2,3), precision=3, rounding=ROUND_HALF_EVEN) == Decimal("0.667")
    with pytest.raises(ValueError):
        adj.display(Fraction(1),precision=0,rounding=ROUND_DOWN)
    with pytest.raises(adj.ResourceLimit):
        adj.display(Fraction(1<<999), precision=9,rounding=ROUND_DOWN)


def test_guardrails():
    for kwargs in (dict(sha256="0"),dict(row=False),dict(evidence=()),dict(archive=" ")):
        with pytest.raises(ValueError):
            replace(SRC,**kwargs)
    for kwargs in (dict(provenance=None),dict(trading_date=datetime(2024,9,12))):
        with pytest.raises(ValueError):
            replace(bar(),**kwargs)
    with pytest.raises(ValueError):
        proof(start=AFTER,finish=LATE)
    with pytest.raises(ValueError):
        book(coverage=[proof(),proof()])
    with pytest.raises(ValueError):
        book(coverage=[replace(proof(),security_id="outside")])
    with pytest.raises(ValueError):
        book(reviews=[True])
    with pytest.raises(ValueError):
        book("malformed")
    a,b = notice(),notice("Bonus 2:3", "B")
    for legs in ((), ((),()), (("a","b",2),("a","b",2)), review(a,b).ordered_legs*2):
        with pytest.raises(ValueError):
            replace(review(a,b),ordered_legs=legs)


def test_limits_for_long_chains_and_snapshot_size():
    days = PARSER.calendar.expected_trading_sessions(date(2024,1,1), END)
    huge = [notice("Stock split 999999:1 new:old",str(k),day=day) for k,day in enumerate(days[1:29])]
    assert book(*huge[:25]).adjust(bar(days[0])).volume_factor == 999999**25
    with pytest.raises(adj.ResourceLimit):
        book(*huge)
    e = notice()
    with pytest.raises(adj.ResourceLimit):
        adj.AdjustmentBook(itertools.repeat(e,adj.MAX_RECORDS+1),mode=adj.Mode.PIT,horizon=DAY,as_of=DAY)


def test_audit_adapter_and_streaming():
    eq = dict(series="EQ", symbol=INFY[1], isin=INFY[2], archive="fixture.zip", sha256=SRC.sha256,
              row=2, evidence=[{"source_id":"fixture:raw"}], ohlcv=["100.00","125","75","110",7])
    cell = dict(date=BEFORE.isoformat(), universe_ticker="INFY", security_id=INFY[0],
                observations=[dict(series="BL"),eq], pit="resolved", retro="resolved")
    def adapt(**changes):
        return adj.RawBar.from_cell(dict(cell,**changes),mode=adj.Mode.PIT)
    raw = adapt()
    assert raw.provenance == SRC and raw.ohlcv == PRICES and str(raw.ohlcv[0])=="100.00"
    assert adj.RawBar.from_cell(cell,mode=adj.Mode.RETROSPECTIVE)==raw
    with pytest.raises(ValueError):
        adapt(pit="unavailable")
    for values in ([],[dict(series="BE")],[eq,eq]):
        with pytest.raises(ValueError):
            adapt(observations=values)
    for val in (["x","1","1","1",4],["1","1","1",4],[True,"1","1","1",4]):
        with pytest.raises(ValueError):
            adapt(observations=[dict(eq,ohlcv=val)])
    def rows():
        yield raw
        raise RuntimeError("end marker")
    stream = book(notice()).stream(rows())
    assert next(stream).raw is raw
    with pytest.raises(RuntimeError,match="end marker"):
        next(stream)


def test_late_and_invalid_joint_review():
    a,b = notice(),notice("Bonus 2:3","B")
    gate = review(a,b)
    assert not book(a,b,reviews=[replace(gate,security_id=ITC[0])]).adjust(bar()).applied
    with pytest.raises(ValueError):
        book(ca.reconcile([a,b])[0])
    assert not book(a,b,replace(a, effective_boundary=None, status=ca.Status.REVIEW,
                                reasons=("unconfirmed",)),reviews=[gate]).adjust(bar()).applied
    assert not book(a,b,notice("Bonus 3:1", "C"),reviews=[gate]).adjust(bar()).applied


def test_visibility_of_unsupported_and_quarantined():
    calendar = notice(day=date(2024,9,14))
    assert book(calendar,cutoff=END).adjust(bar()).issues
    assert not book(notice("Dividend - Re 1",known=END),horizon=LATE,cutoff=LATE).adjust(bar()).issues
    assert book(notice("Bonus 2:3", "B", boundary=False),cutoff=END).adjust(bar()).issues
    assert not book(notice("Bonus 1:1",symbol="UNKNOWN"),cutoff=END).adjust(bar()).applied


DATES = (EARLY, BEFORE, DAY, LATE, AFTER, END)
HYP = settings(derandomize=True, deadline=None, max_examples=55)


def invariants(result):
    assert result.price_factor > 0 and result.volume_factor > 0
    assert result.price_factor * result.volume_factor == 1
    assert len(set(result.event_ids)) == len(result.applied)
    opening,high,low,close,qty = result.adjusted_ohlcv
    assert 0 < low <= min(opening,close) <= max(opening,close) <= high
    assert qty >= 0
    for i,price in enumerate(result.adjusted_ohlcv[:4]):
        assert price * qty == result.raw.ohlcv[i] * result.raw.ohlcv[4]


@HYP
@given(st.integers(1,999),st.integers(1,999),st.integers(0,10**9),st.integers(10,100000))
def test_exact_units_property(extra,held,volume,opening):
    raw = bar(units=(opening,opening+3,opening-5,opening+1,volume))
    result = book(notice(f"Bonus {extra}:{held}")).adjust(raw)
    invariants(result)
    assert result.adjusted_ohlcv[4]*held == (held+extra)*volume
    assert result.adjusted_ohlcv[0]*(held+extra) == held*opening
    assert raw.ohlcv[-1] == volume


@HYP
@given(st.integers(2,100), st.integers(2,100), st.integers(2,100))
def test_composition_property(a,b,c):
    events = [notice(f"Stock split {a}:1 new:old"),notice(f"Bonus {b-1}:1","B",LATE),
              notice(f"Reverse split 1:{c} new:old","C",AFTER)]
    outcome = book(*events).adjust(bar())
    invariants(outcome)
    assert outcome.volume_factor*c == a*b
    assert book(*events).adjust(bar(DAY)).volume_factor*c == b


@HYP
@given(st.sampled_from(DATES),st.sampled_from(DATES),st.sampled_from(DATES),st.sampled_from(DATES))
def test_cutoffs_property(observed,boundary,known,as_of):
    e = notice(day=boundary,known=known)
    vintage = book(e,horizon=as_of,cutoff=as_of)
    if observed > as_of:
        with pytest.raises(ValueError):
            vintage.adjust(bar(observed))
    else:
        value = vintage.adjust(bar(observed))
        assert value.volume_factor == (2 if observed < boundary <= as_of and known <= as_of else 1)
        invariants(value)


@HYP
@given(st.permutations((0,1,2,3,4)))
def test_permutation_property(order):
    a,b = notice(),notice("Bonus 1:2","B")
    events = (a,b,notice("Bonus 3:1","C",LATE),a,notice("Dividend - Rs 3","D",AFTER))
    shuffled = [events[i] for i in order]
    assert book(*events,reviews=[review(b,a)]).adjust(bar()) == book(*shuffled,reviews=[review(b,a)]).adjust(bar())


@settings(derandomize=True, deadline=None, max_examples=65)
@given(st.lists(st.tuples(st.integers(1,50), st.integers(1,50),
                          st.sampled_from((EARLY,BEFORE,DAY,LATE,AFTER,END,None))),
                min_size=6,max_size=6),
       st.integers(1,100000),st.integers(0,1000000))
def test_reference_randomized_histories(terms,price,volume):
    raw = (price,price+1,price,price,volume)
    notices, counts = [], []
    for i,(x,y,known) in enumerate(terms):
        security = INFY if i%2==0 else ITC
        day = (BEFORE,DAY,LATE)[i//2]
        subject = f"Bonus {x}:{y}" if i<2 else (
            f"Stock split {y+1}:1 new:old" if i<4 else f"Consolidation {x+1}:1 old:new")
        new, old = (x+y,y) if i<2 else (y+1,1) if i<4 else (1,x+1)
        counts.append((security[0],day,known,new,old))
        notices.append(notice(subject,str(i),day,known,security))
    for cutoff in (None,LATE):
        basis = book(*reversed(notices),horizon=LATE,cutoff=cutoff)
        for stock,day in itertools.product((INFY,ITC),DATES[:4]):
            result = basis.adjust(bar(day,stock,raw))
            expected = ledger(raw[:4],volume,stock[0],day,counts,LATE,cutoff)
            assert (result.price_factor,result.volume_factor,result.adjusted_ohlcv) == expected
            invariants(result)


def test_stream_completion_and_double_adjustment():
    engine = book(notice(),cutoff=END)
    first,second = tuple(engine.stream(iter([bar(),bar(DAY)])))
    with pytest.raises(ValueError):
        replace(first.raw,series="BE")
    assert first.adjusted_ohlcv.open == 50 and second.adjusted_ohlcv.volume == 7
    assert first.applied[0].availability == EARLY and first.applied[0].category == ca.Category.BONUS
    with pytest.raises(ValueError):
        replace(bar(),ohlcv=first.adjusted_ohlcv)
    with pytest.raises(ValueError):
        adj.display(Fraction(1), precision=5, rounding=None)
    with pytest.raises(ValueError):
        adj._index([first.applied[0]]*2)


def test_fail_closed_if_session_or_review_inputs_disagree():
    event = notice()
    weekend = date(2024,9,14)
    unsafe = replace(event, ex_date=weekend, effective_boundary=weekend)
    assert not book(unsafe).adjust(bar()).applied
    wrong_identity = replace(event, security_id=ITC[0])
    other = replace(notice("Bonus 3:1","B"),security_id=ITC[0])
    assert not book(wrong_identity,other,reviews=[replace(review(wrong_identity,other),
                                                        security_id=ITC[0])]).adjust(bar(identity=ITC)).applied
    # Unit-check the certificate guard against a selector lacking a unique valid winner.
    x,y = event,notice("Bonus 2:1","B")
    pair = ca.reconcile([x,y])
    key = (INFY[0], DAY)
    assert not adj._joint(key,pair,{key:{review(x,y)}},{i.event_id:[i] for i in pair},lambda g: g)


def test_transaction_day_is_not_record_day():
    cash = notice("Dividend - INR 5", "cash", day=DAY, recDate=AFTER.isoformat())
    approved = notice(day=DAY, recDate=END.isoformat(), announcementDate=EARLY.isoformat(),
                      publicationDate=EARLY.isoformat(), caBroadcastDate=EARLY.isoformat())
    view = book(cash, approved, cutoff=END)
    assert view.adjust(bar(BEFORE)).price_factor == Fraction(1,2)
    assert view.adjust(bar(DAY)).price_factor == 1
    assert view.adjust(bar(AFTER)).price_factor == 1
    assert view.adjust(bar()).issues and view.adjust(bar()).as_of == END


def test_verified_inventory_over_known_issue_retains_review_status():
    unresolved = notice(boundary=False)
    output = book(unresolved,coverage=[proof()]).adjust(bar())
    assert output.coverage == adj.Coverage.VERIFIED
    assert output.status == adj.State.PARTIAL
    assert not output.applied and output.reasons and output.issues
    assert output.adjusted_ohlcv == output.raw.ohlcv


def test_revision_and_competing_review_same_day():
    original = notice()
    new = notice("Revised: Bonus 2:1","R",known=DAY,supersedes="A")
    bonus = notice("Bonus 2:3", "B")
    certified = review(bonus,new)
    assert book(original,new,bonus,reviews=[certified]).adjust(bar()).volume_factor == 5
    assert not book(original,new,bonus,reviews=[review(original,bonus)]).adjust(bar()).applied
    assert book(original,new,bonus,cutoff=DAY,horizon=DAY,reviews=[certified]).adjust(bar()).volume_factor == 5


def test_large_universe_scope_only_uses_resolved_selection_slots():
    shifted = replace(bar(),universe_ticker="ITC")
    assert book(notice()).adjust(shifted).status == adj.State.BLOCKED
    prior = bar(date(2021,1,12),("SEC_0021","ADANIGAS","INE399L01023","ATGL"))
    later = notice(identity=("SEC_0021","ATGL","INE399L01023","ATGL"))
    assert book(later).adjust(prior).volume_factor == 2
    assert book(later,cutoff=END).adjust(prior).price_factor == 1
    assert book(later,cutoff=END).adjust(prior).status == adj.State.UNVERIFIED
