"""Synthetic action notices only. No website, PDF, held probe or historical backfill."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from itertools import permutations
import json

import pytest
from hypothesis import given, settings, strategies as st

from research.data_pipeline import corporate_action_sources as intake
from research.data_pipeline.corporate_actions import (
    ActionParser, Category, Evidence, Revision, Status, Terms, candidates, classify, reconcile, snapshot,
)

DAY = date(2024, 9, 12)
EARLY = date(2024, 9, 10)
LATE = date(2024, 9, 13)
AFTER = date(2024, 9, 16)
ROW = dict(symbol="INFY", isin="INE009A01021", series="EQ", subject="Bonus 1:1", exDate=DAY.isoformat())
REVIEW = Evidence(("synthetic:notice/page-1",), available_on=EARLY, boundary=DAY, confirmed=True)


@pytest.fixture(scope="module")
def parser():
    return ActionParser()


def observe(parser, subject="Bonus 1:1", *, proof=REVIEW, number=1, source="fixture", cutoff=None, **fields):
    raw = dict(ROW, subject=subject, **fields)
    return parser.parse(raw, source=source, checksum=intake.digest(intake.canonical(raw)),
                        ordinal=number, evidence=proof, as_of=cutoff)


@pytest.mark.parametrize("description,category,expected", [
    ("Face value split from Rs.10 to Rs.5.", Category.SPLIT, Fraction(2)),
    ("Face value split from Rs.5 to Rs.2.", Category.SPLIT, Fraction(5, 2)),
    ("Face Value Split (Sub-Division) - From Rs 5/- Per Share To Rs 2/- Per Share",
     Category.SPLIT, Fraction(5, 2)),
    ("Stock split 2:1 (new:old)", Category.SPLIT, Fraction(2)),
    ("Stock Split 1:2 old:new", Category.SPLIT, Fraction(2)),
    ("face-value split from INR 0.30 to Re. 0.20", Category.SPLIT, Fraction(3, 2)),
    ("Bonus 1:1.", Category.BONUS, Fraction(2)),
    ("Bonus 3:1", Category.BONUS, Fraction(4)),
    ("Bonus issue 2:3", Category.BONUS, Fraction(5, 3)),
    ("  BONUS   02 : 03  ", Category.BONUS, Fraction(5, 3)),
    ("Consolidation from five old shares into one new share.", Category.CONSOLIDATION, Fraction(1, 5)),
    ("Reverse split 1:5 new:old", Category.CONSOLIDATION, Fraction(1, 5)),
    ("Consolidation from Rs 1 to Rs 10", Category.CONSOLIDATION, Fraction(1, 10)),
])
def test_terms(description, category, expected):
    terms = classify(description)
    assert terms.category == category and terms.ratio == expected
    assert type(terms.ratio) is Fraction and terms.reason is None


@pytest.mark.parametrize("description", [
    "Bonus 0:1", "Bonus 1:0", "Bonus -2:1", "Stock split -2:1 new:old", "Bonus 1:",
    "Bonus :2", "Bonus 3:1 2:3", "Split 1:2 new:old", "Stock split 2:1",
    "Bonus 1.0:2", "Bonus 1/2", "Bonus 2:1 and Bonus 1:2", "Reverse split 2:1 new:old",
    "Bonus 2:NaN", "Stock split 0:1 new:old", "Face value split from Rs.5 to Rs.0",
    "Stock split from 3 to 3", "Face value split from NaN to 1",
    "Face value split from 1e3 to 2", "Bonus 1,000:1", "Bonus 1:Infinity", "Bonus 1:1 subject to approval",
    "Bonus 1000000:1", "Bonus 999999:1", "Bonus 1:" + "9" * 5000,
    "Stock split 2:1 (new:old", "Stock split 2:1 (old:new)", "Stock split 2:1 new:old) ",
    "Face value split from 10.00001 to 2", "Price jumped 100%", "Bonus 1:1; dividend 3",
    "Consolidation from zero old shares into one new share", "Bonus 1:1 OR 2:1",
    "stock split 1:1 new:old", "Consolidation from 1 to 10 plus cash",
])
def test_unsafe_expressions_fail_closed(description, parser):
    item = observe(parser, description)
    assert item.ratio is None and item.reasons and item.status != Status.VALID
    assert not candidates([item], as_of=DAY, parser=parser)


@pytest.mark.parametrize("subject,kind", [
    ("Dividend - Rs 1.5 Per Share", Category.DIVIDEND),
    ("Special Dividend - INR 10", Category.SPECIAL),
    ("Rights Issue 1:4", Category.RIGHTS),
    ("Demerger", Category.DEMERGER), ("Scheme of amalgamation", Category.MERGER),
    ("Merger", Category.MERGER), ("Capital Reduction", Category.REDUCTION),
    ("Annual General Meeting", Category.MEETING), ("Buyback", Category.OTHER),
    ("Unspecified matter", Category.UNKNOWN), ("AGM/Dividend - Re 0.65 Per Share", Category.COMPOUND),
    ("Bonus 1:2 and Stock Split 3:1", Category.COMPOUND),
])
def test_retained_for_review(parser, subject, kind):
    item = observe(parser, subject)
    assert item.category is kind and item.subject == subject
    assert item.status == Status.REVIEW and item.ratio is None
    if kind == Category.COMPOUND:
        assert len(item.terms.components) == 2


def test_direction_and_review(parser):
    assert classify("Stock split 2:1", "new:old").ratio == 2
    assert classify("Stock split 2:1 new:old", "old:new").ratio is None
    res = observe(parser, "Stock split 2:1", proof=replace(REVIEW, orientation="new:old"))
    assert res.status == Status.VALID and res.ratio == 2
    assert observe(parser, proof=None).effective_boundary is None
    assert observe(parser, proof=None).status == Status.REVIEW
    assert observe(parser, proof=replace(REVIEW, confirmed=False)).status == Status.REVIEW


def test_raw_immutable_and_id_stability(parser):
    raw = dict(ROW, subject="  Bonus 1:1  ", noticeId="  abc  ", value=Decimal("1.00"),
               info={"list": ["alpha", None]}, caBroadcastDate=None, recDate="-")
    event = parser.parse(raw, source="fixture", checksum="a"*64, ordinal=1)
    again = parser.parse(dict(reversed(list(raw.items()))), source="fixture", checksum="b"*64, ordinal=5)
    assert event.event_id == again.event_id and event.version_id == again.version_id
    assert event.source_checksum == "a"*64 and event.ordinal == 1
    assert event.source_record_id == "abc" and event.raw["noticeId"] == "  abc  "
    assert event.subject == raw["subject"] and event.raw["recDate"] == "-"
    assert event.evidence_refs and event.raw["caBroadcastDate"] is None
    raw["info"]["list"][0] = "mutated"
    assert event.raw["info"]["list"] == ("alpha", None)
    with pytest.raises(TypeError):
        event.raw["info"]["extra"] = True
    with pytest.raises(FrozenInstanceError):
        event.status = Status.VALID
    assert replace(event, status=Status.REVIEW).raw == event.raw
    assert event.event_id != observe(parser, noticeId="abc", source="different").event_id


def test_dates_and_day_cutoff(parser):
    event = observe(parser, announcementDate="01-Sep-2024", publicationDate="2024-09-09",
                    caBroadcastDate="2024-09-09T21:00:00Z", recDate="13-Sep-2024")
    assert (event.announcement, event.publication, event.broadcast, event.ex_date, event.record_date) == (
        date(2024, 9, 1), date(2024, 9, 9), EARLY, DAY, LATE)
    assert event.effective_boundary == DAY and event.availability == EARLY
    assert candidates([event], as_of=EARLY, parser=parser) == ()
    assert candidates([event], as_of=DAY, parser=parser) == (event,)
    assert observe(parser, cutoff=EARLY) is None
    assert observe(parser, proof=replace(REVIEW, available_on=AFTER), cutoff=LATE) is None
    assert observe(parser, proof=replace(REVIEW, available_on=AFTER), cutoff=AFTER).status == Status.VALID


@pytest.mark.parametrize("fields", [
    {"exDate":None}, {"exDate":"31-Feb-2024"}, {"exDate":"-"}, {"recDate":"31-Sep-2024"},
    {"recDate":"11-Sep-2024"}, {"publicationDate":"13-Sep-2024"},
    {"announcementDate":"11-Sep-2024"}, {"caBroadcastDate":"2024-09-10T10:00:00"},
    {"publicationDate":"yesterday"}, {"caBroadcastDate":"2024-09-10T26:30:00Z"},
    {"series":"BE"}, {"series":"BL"}, {"series":None}, {"symbol":None}, {"isin":None},
    {"isin":"invalid"}, {"isin":"INE742F01042"}, {"exDate":"2024-09-14"},
])
def test_unusable_fields(parser, fields):
    event = observe(parser, **fields)
    assert event.status == Status.QUARANTINE and event.reasons
    assert not candidates([event], as_of=AFTER, parser=parser)


def test_unavailable(parser):
    proof = replace(REVIEW, available_on=None)
    event = observe(parser, proof=proof, caBroadcastDate=None, publicationDate="-")
    assert event.availability is event.publication is event.broadcast is None
    assert event.security_id and event.status == Status.VALID
    assert observe(parser, proof=proof, cutoff=AFTER) is None
    assert not snapshot([event], AFTER, parser)
    assert observe(parser, publicationDate="13-Sep-2024", cutoff=DAY) is None


def test_rename_and_unknown_mapping(parser):
    def historical(symbol, session, code, cutoff=None):
        return observe(parser, symbol=symbol, isin=code, exDate=session.isoformat(),
                       proof=Evidence(("synthetic",), session, session, confirmed=True), cutoff=cutoff)
    old = historical("LTI", date(2022, 12, 2), "INE214T01019")
    new = historical("LTIM", date(2022, 12, 5), "INE214T01019")
    assert old.security_id == new.security_id and old.security_id
    assert historical("LTM", date(2022, 12, 2), old.isin).security_id is None
    assert historical("LTIM", date(2022, 12, 2), old.isin).security_id is None
    atgl = historical("ATGL", DAY, "INE399L01023")
    assert atgl.security_id and not snapshot([atgl], DAY, parser)
    assert historical("ATGL", DAY, atgl.isin, DAY).security_id is None
    prior = historical("ADANIGAS", date(2021, 1, 12), atgl.isin, DAY)
    assert prior.security_id == atgl.security_id


@pytest.mark.parametrize("symbol,isin", [("AFFLE","INE00WC01027"), ("NAVA","INE725A01022"),
                                         ("VBL","INE200M01013"), ("VBL","INE200M01039")])
def test_blocked(parser, symbol, isin):
    event = observe(parser, symbol=symbol, isin=isin)
    assert event.isin == isin and event.raw["isin"] == isin
    assert not event.security_id and event.status == Status.QUARANTINE


def test_lifecycle_and_order(parser):
    a = observe(parser, noticeId="a")
    b = observe(parser, "Revised: Bonus 3:1", noticeId="b", supersedes="a",
                proof=replace(REVIEW, available_on=LATE))
    c = observe(parser, "Cancelled: Bonus 3:1", noticeId="c", cancels="a",
                proof=replace(REVIEW, available_on=AFTER))
    assert a.event_id == b.event_id == c.event_id and b.version_id != a.version_id
    assert b.revision == Revision.REVISED and c.revision == Revision.CANCELLED
    assert candidates([a,b,c], as_of=DAY, parser=parser) == (a,)
    assert candidates([c,b,a], as_of=LATE, parser=parser) == (b,)
    assert not candidates([a,b,c], as_of=AFTER, parser=parser)
    for perm in permutations((a,b,c)):
        assert reconcile(perm) == reconcile((a,b,c))
    assert {v.status for v in reconcile([a,b,c])} == {Status.SUPERSEDED, Status.CANCELLED}
    assert reconcile([b])[0].status == Status.REVIEW
    assert reconcile([a,c])[0].event_id == a.event_id


def test_duplicate_conflict_and_distinct(parser):
    a = observe(parser, noticeId="A", number=3)
    repeat = observe(parser, noticeId="A", number=7)
    cash = observe(parser, "Dividend - Rs 1", noticeId="B")
    result = reconcile([a,cash,repeat])
    assert len(result) == 3 and {v.status for v in result} == {Status.VALID,Status.REVIEW,Status.DUPLICATE}
    assert len({v.event_id for v in result}) == 2
    assert candidates([a,cash,repeat], as_of=DAY, parser=parser) == (a,)
    for key in ("A","B"):
        different = observe(parser, "Bonus 3:1", noticeId=key)
        assert all(e.status == Status.CONFLICT for e in reconcile([different,a]))
    assert reconcile([a,observe(parser,"Bonus 2:1")]) == reconcile([observe(parser,"Bonus 2:1"),a])


def test_no_order_guess(parser):
    first = observe(parser, noticeId="key")
    change = observe(parser, "Revised: Bonus 2:1", noticeId="key", proof=replace(REVIEW, available_on=None))
    assert {e.status for e in reconcile([change,first])} == {Status.CONFLICT}
    assert candidates([first,change], as_of=DAY, parser=parser) == (first,)
    assert observe(parser, "Withdrawn: Bonus 1:1").status == Status.QUARANTINE
    assert observe(parser, "Withdrawal of record date").status == Status.QUARANTINE
    assert observe(parser, "Proposed Bonus 1:1").status == Status.QUARANTINE
    tied = observe(parser, "Corrected: Bonus 2:1", noticeId="key")
    assert not candidates([first,tied], as_of=DAY, parser=parser)
    with pytest.raises(ValueError):
        snapshot(reconcile([first,tied]), DAY, parser)


def test_postponement_does_not_revive_original(parser):
    first = observe(parser, noticeId="n")
    moved = observe(parser, "Revised: Bonus 1:1", noticeId="n", exDate=AFTER.isoformat(),
                    proof=replace(REVIEW, available_on=LATE, boundary=AFTER))
    assert candidates([first,moved], as_of=DAY, parser=parser) == (first,)
    assert not candidates([first,moved], as_of=LATE, parser=parser)
    assert candidates([first,moved], as_of=AFTER, parser=parser) == (moved,)


def test_verified_offline_replay(tmp_path, parser):
    meta = dict(source="synthetic", permission="fixtures", format="json", requested=list(intake.WINDOW),
                reported=None, acquired_at="2026-12-01T01:00:00Z", url="https://example.org/actions")
    file = tmp_path / "delivery.json"
    file.write_bytes(json.dumps([ROW,ROW]).encode())
    root = tmp_path / "store"
    key, _ = intake.ingest(file, meta, root)
    items = list(parser.replay(root))
    assert [e.ordinal for e in items] == [1,2]
    assert items[0].receipt_id == key and items[0].source_checksum == intake.digest(file.read_bytes())
    assert items[0].availability is None and list(parser.replay(root, as_of=DAY)) == []
    assert list(parser.replay(root, reviews={(key,1): REVIEW}, as_of=DAY))[0].status == Status.VALID
    assert len(reconcile(items)) == 2


@pytest.mark.parametrize("kwargs", [
    {"refs":()}, {"refs":(" ",)}, {"available_on":datetime(2024,9,12)},
    {"confirmed":1}, {"orientation":"unknown"}, {"predecessor_id":" "},
])
def test_review_invariants(kwargs):
    with pytest.raises(ValueError):
        Evidence(**{"refs":("test",),**kwargs})


def test_model_rejects_inconsistent_values(parser):
    with pytest.raises(ValueError):
        Terms(Category.BONUS, Fraction(1,2))
    with pytest.raises(ValueError):
        Terms(Category.CONSOLIDATION, Fraction(2))
    with pytest.raises(ValueError):
        Terms(Category.DIVIDEND, Fraction(2))
    with pytest.raises(ValueError):
        Terms(Category.SPLIT)
    item = observe(parser)
    for key, value in [("event_id","bad"), ("ordinal",0), ("series","BE"), ("reasons",["x"]),
                       ("security_id",None), ("ex_date","2024-09-12"), ("evidence_refs",())]:
        with pytest.raises(ValueError):
            replace(item, **{key:value})


@settings(max_examples=100, derandomize=True, deadline=None)
@given(st.integers(1, 9999), st.integers(1, 9999))
def test_independent_unit_ledger(a,b):
    # Independent check: count units, no Fraction or parser code in the reference.
    bonus = classify(f"Bonus {a}:{b}")
    assert bonus.ratio.numerator * b == (a+b) * bonus.ratio.denominator
    low, high = sorted((a,b))
    if low == high:
        assert classify(f"Stock split {a}:{b} new:old").ratio is None
        return
    split = classify(f"Stock split {high}:{low} new:old")
    reverse = classify(f"Consolidation {high}:{low} old:new")
    assert split.ratio.numerator * low == high * split.ratio.denominator
    assert reverse.ratio.numerator * high == low * reverse.ratio.denominator
    assert split.ratio * reverse.ratio == 1


@settings(max_examples=100, derandomize=True, deadline=None)
@given(st.integers(2, 99999), st.integers(1, 99999))
def test_nominal_value_reference(a,b):
    old, new = max(a,b), min(a,b)
    left, right = (f"{n//100}.{n%100:02d}" for n in (old,new))
    actual = classify(f"Face value split from Rs.{left} to Rs.{right}")
    if old == new:
        assert actual.ratio is None
    else:
        assert new * actual.ratio.numerator == old * actual.ratio.denominator


@settings(max_examples=50, derandomize=True, deadline=None)
@given(st.integers(-5000,0), st.integers(1,5000))
def test_signed_input_never_eligible(bad,good):
    assert classify(f"Bonus {bad}:{good}").ratio is None
    assert classify(f"Stock split {good}:{bad} new:old").ratio is None


def test_date_review_and_unsupported_calendar(parser):
    for day in ("14-Sep-2024", "01-Jan-2026"):
        event = observe(parser, exDate=day, proof=replace(REVIEW, boundary=None))
        assert event.status == Status.QUARANTINE
    row = ROW.copy()
    del row["exDate"]
    event = parser.parse(row, source="fixture", checksum="f"*64, ordinal=1)
    assert event.status == Status.QUARANTINE and "exDate" not in event.raw
    assert event.ex_date is None and event.security_id is None
    assert not candidates([event], as_of=DAY, parser=parser)
    future = observe(parser, announcementDate="2024-09-16", proof=replace(REVIEW, available_on=None))
    assert not snapshot([replace(future, availability=EARLY)], DAY, parser)
    malformed = observe(parser, publicationDate="2024-09-10T09:00:00")
    assert malformed.status == Status.QUARANTINE
    assert observe(parser, cutoff=DAY, publicationDate="impossible") is None


def test_review_disagreement_and_unlinked_notices(parser):
    first = observe(parser, noticeId="r")
    second = observe(parser, noticeId="r", proof=replace(REVIEW, confirmed=False))
    assert all(x.status == Status.CONFLICT for x in reconcile([first, second]))
    assert reconcile([first, second]) == reconcile([second, first])
    assert observe(parser, id="a", eventId="b").status == Status.QUARANTINE
    assert observe(parser, id="a", status="proposed").status == Status.QUARANTINE
    assert observe(parser, id="a", revision="2").status == Status.QUARANTINE
    assert observe(parser, id="a", parent="b", ratio="3:1").status == Status.QUARANTINE
    assert observe(parser, "Revised: Bonus 1:1", supersedes="A",
                   proof=replace(REVIEW, predecessor_id="B")).status == Status.QUARANTINE
    second = observe(parser, "Revised: Bonus 1:1", noticeId="s", supersedes="r",
                     proof=replace(REVIEW, available_on=LATE))
    third = observe(parser, "Cancelled: Bonus 1:1", noticeId="t", cancels="s",
                    proof=replace(REVIEW, available_on=AFTER))
    assert not candidates([first,second,third], as_of=AFTER, parser=parser)


def test_compound_collision_and_invalidated_successor(parser):
    original = observe(parser, noticeId="z")
    compound = observe(parser, "Bonus 1:1 / Dividend", noticeId="y")
    assert all(e.status == Status.CONFLICT for e in reconcile([compound,original]))
    invalid = observe(parser, "Revised: Bonus 3:1", noticeId="z", isin=None,
                      proof=replace(REVIEW, available_on=LATE))
    assert candidates([original, invalid], as_of=DAY, parser=parser) == (original,)
    assert not candidates([original, invalid], as_of=LATE, parser=parser)


def test_schema_and_model_guards(parser):
    for bad in (None, False, 2):
        with pytest.raises(ValueError):
            classify(bad)
    with pytest.raises(ValueError):
        Terms("unsafe")
    with pytest.raises(ValueError):
        Terms(Category.COMPOUND, components=("not-enum",))
    for bad in ({"source":"  "}, {"cutoff":"2024-09-12"}, {"proof":{}}):
        with pytest.raises(ValueError):
            observe(parser, **bad)
    event = observe(parser)
    for kwargs in ({"revision":"bad"}, {"raw":None}, {"status":Status.REVIEW}, {"raw":{"ext":object()}}):
        with pytest.raises(ValueError):
            replace(event, **kwargs)
    with pytest.raises(ValueError):
        snapshot([event], None, parser)


def test_metadata_does_not_imply_knowledge(parser):
    for fields in ({"publicationDate":"2024-09-11"}, {"caBroadcastDate":"2024-09-10T09:30:00+05:30"}):
        event = observe(parser, proof=None, **fields)
        assert event.availability is None and not snapshot([event], AFTER, parser)
    assert observe(parser, "Bonus 1:1", proof=replace(REVIEW, available_on=None), noticeId="aa").availability is None


@settings(max_examples=50, derandomize=True, deadline=None)
@given(st.integers(min_value=1000000, max_value=10**15), st.sampled_from(["", "-1", "1.0", "1e9", "INF"]))
def test_unsupported_magnitude_or_format(term, invalid):
    assert classify(f"Stock split {term}:1 (new:old)").ratio is None
    assert classify(f"Bonus {invalid}:1").ratio is None


def test_unusual_extensions_and_immutable_fields(parser):
    raw = dict(ROW, price=Decimal("1.125"), noticeId="-", children=[True, None, {"value":"hi"}])
    item = parser.parse(raw, source="demo", checksum="1"*64, ordinal=1)
    assert item.raw["price"] == Decimal("1.125") and item.source_record_id is None
    assert item.version_id != observe(parser, price="1.125").version_id
    with pytest.raises(ValueError):
        parser.parse(dict(ROW, price=Decimal("NaN")), source="demo", checksum="1"*64, ordinal=1)
    with pytest.raises(ValueError):
        replace(item, raw={1:"non-string key"})
    with pytest.raises(ValueError):
        replace(item, raw={"number":1.5})


def test_nonselected_registry_key_is_never_adopted(parser, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(parser.scope, "diagnose", lambda fields: {})
        assert observe(parser).security_id is None
    with monkeypatch.context() as patch:
        patch.setattr(parser.scope, "diagnose", lambda fields: {
            "a":{"quarantined":False}, "b":{"quarantined":False}})
        assert observe(parser).security_id is None


def test_bad_proof_dates_exclude_historical_promotion(parser):
    revision = observe(parser, "Revised: Bonus 2:1", noticeId="x", publicationDate="2024-09-13")
    assert revision.availability is None and revision.status == Status.QUARANTINE
    assert observe(parser, exDate=None, proof=None).security_id is None
    assert observe(parser, "Bonus 1:1", ratio="3:1").status == Status.QUARANTINE
    assert not candidates([observe(parser, series="BE")], as_of=DAY, parser=parser)


def test_immutable_provenance_when_review_is_reused(parser):
    original = observe(parser, noticeId="a")
    delayed = observe(parser, noticeId="a", proof=replace(REVIEW, available_on=AFTER))
    for order in permutations((original,delayed)):
        assert candidates(order, as_of=DAY, parser=parser) == (original,)
        assert not candidates(order, as_of=AFTER, parser=parser)
        assert reconcile(order) == reconcile((original, delayed))
