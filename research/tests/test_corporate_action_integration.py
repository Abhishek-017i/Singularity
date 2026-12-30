"""Synthetic notice deliveries through the actual local ledger, registry and research book."""
from dataclasses import replace
from datetime import date
from fractions import Fraction
import builtins
import json
from itertools import permutations
import sys

import pytest

from research.tests.corporate_action_verification import (
    DATES, START, END, EX, FUTURE, OWNERS, action, delivery, load_events, identity, raw,
    adj, intake, ca,
)

OWNER, NEIGHBOR, RENAMED, ISOLATED = OWNERS
D0, D1, D2, D3, D4, D5, D6, D7 = DATES[:8]


def engine(items, *, cutoff=None, horizon=END, inventory=(), gates=()):
    policy = adj.Mode.PIT if cutoff else adj.Mode.RETROSPECTIVE
    return adj.AdjustmentBook(items, mode=policy, horizon=horizon, as_of=cutoff,
                              coverage=inventory, reviews=gates)


def complete(sid=OWNER):
    return adj.CoverageProof(sid,START,END,END,"synthetic:independent-inventory")


def row(day=START, slot=OWNER):
    return raw(slot,day)


def test_fixture_store_guard(tmp_path, monkeypatch):
    path, metadata = delivery(tmp_path,[action("Z")])
    archive = tmp_path / "production-stand-in"
    monkeypatch.setattr(intake,"STORE",archive)
    for dest in (archive,archive/"secondary"):
        with pytest.raises(ValueError,match="isolated store"):
            intake.ingest(path,metadata,dest)
    assert not archive.exists()
    with pytest.raises(ValueError,match="isolated"):
        delivery(archive,[action("Y")])


def test_production_inventory_cannot_be_invented(tmp_path):
    root = tmp_path/"empty"
    intake.initialize(root)
    empty = tuple(ca.ActionParser().replay(root))
    assert intake.coverage(root)["complete"] is False
    forged = replace(complete(),reference="inventory-pending")
    original = row()
    unknown = replace(original,provenance=replace(original.provenance,evidence=("local:unreviewed",)))
    for mode in (None, END):
        assert engine(empty,cutoff=mode,inventory=[complete()]).adjust(original).status == adj.State.NO_ACTION
        for units,claim in [(unknown,complete()), (unknown,forged), (original,forged)]:
            result = engine(empty, cutoff=mode,inventory=[claim]).adjust(units)
            assert result.coverage == adj.Coverage.UNKNOWN and result.status == adj.State.UNVERIFIED
            assert not result.coverage_refs
        assert engine(empty,cutoff=mode,inventory=[replace(complete(),start=EX)]).adjust(original).status == adj.State.UNVERIFIED
    assert engine(empty,cutoff=END,inventory=[replace(complete(),available_on=FUTURE)]).adjust(original).coverage == adj.Coverage.UNKNOWN


@pytest.mark.parametrize("fmt",["csv","json"])
def test_verified_replay_lifecycle_and_provenance(tmp_path,fmt):
    items = [action("A"),action("A"),action("B","Revised: Bonus 2:3",supersedes="A"),
             action("C","Cancelled: Bonus 2:3",cancels="A"),
             action("D","Special dividend - Rs. 19",NEIGHBOR),action("Y","Meeting",NEIGHBOR)]
    events = load_events(tmp_path,items,[D0,D0,D5,D6,D0,D0],fmt)
    assert len(events)==6 and len({x.version_id for x in events})==5
    assert events[0].raw["subject"]==items[0]["subject"]
    assert events[2].reasons == () and events[3].revision == ca.Revision.CANCELLED
    assert intake.verify(tmp_path/"cache")[events[0].receipt_id]["profile"]["rows"]==6
    assert intake.coverage(tmp_path/"cache")["years"][2024]["verified_complete_days"]==0
    source = row()
    for day, factor in ((EX,2),(D5,Fraction(5,3)),(D6,1)):
        book = engine(reversed(events), cutoff=day, horizon=day)
        result = book.adjust(source)
        assert result.volume_factor == factor and result.price_factor == 1/Fraction(factor)
        assert result.raw is source and result.raw.ohlcv==(90,120,60,105,7)
        assert result.raw.provenance == source.provenance and result.as_of==day
        assert result.raw.security_id==OWNER and result.raw.historical_isin==items[0]["isin"]
        assert result.adjusted_ohlcv.close * result.adjusted_ohlcv.volume == 735
        assert not result.issues and result.status == adj.State.UNVERIFIED
        if day != D6:
            selected = events[2] if day==D5 else events[0]
            applied, = result.applied
            assert (applied.event_id,applied.version_id,applied.boundary,applied.ordinal) == (
                selected.event_id,selected.version_id,EX,selected.ordinal)
            assert applied.evidence == selected.evidence_refs
            assert applied.receipt_id==selected.receipt_id and applied.source_checksum==selected.source_checksum
        else:
            assert not result.applied
        boundary = book.adjust(row(EX))
        assert boundary.adjusted_ohlcv==source.ohlcv and not boundary.applied
        separate = book.adjust(row(slot=NEIGHBOR))
        assert separate.status==adj.State.PARTIAL and len(separate.issues)==2
        assert not separate.applied
        with pytest.raises(TypeError):
            book.adjust(result)
    assert engine(events).adjust(source).volume_factor==1
    # Reading the same JSON and CSV rectangle with reversed arrival order is equivalent.
    assert engine(reversed(events)).adjust(source)==engine(events).adjust(source)


def test_revision_alias_padding_and_real_ambiguity(tmp_path):
    messages = [action("O"),action("R","Revised: Bonus 2:1",supersedes="O"),
                action("X","Cancelled: Bonus 2:1",cancels="O")]
    one = load_events(tmp_path,messages,[D0,D1,D2],"csv")
    assert [r.revision for r in one]==[ca.Revision.ORIGINAL,ca.Revision.REVISED,ca.Revision.CANCELLED]
    assert not engine(one).adjust(row()).issues and not engine(one).adjust(row()).applied
    assert not engine(one,cutoff=END).adjust(row()).applied
    other = tmp_path/"ambiguous"
    other.mkdir()
    ambiguous = load_events(other,[messages[0],dict(messages[1],cancels="B")],[D0,D1],"csv")
    assert engine(ambiguous).adjust(row()).issues and not engine(ambiguous).adjust(row()).applied


def test_integrity_and_restart(tmp_path,monkeypatch):
    root = tmp_path/"local"
    path, meta = delivery(tmp_path,[action("A"),action("B","Dividend")])
    intake.initialize(root)
    write = intake._atomic_write_bytes
    def interrupt(dest,data):
        if dest.name=="manifest.json":
            raise OSError("power loss before receipt")
        write(dest,data)
    with monkeypatch.context() as patch:
        patch.setattr(intake,"_atomic_write_bytes",interrupt)
        with pytest.raises(OSError,match="power loss"):
            intake.ingest(path,meta,root)
    assert intake.verify(root)=={}
    key,op=intake.ingest(path,meta,root)
    assert op=="shared"
    original=(root/"manifest.json").read_bytes()
    assert intake.ingest(path,meta,root)==(key,"duplicate")
    assert original==(root/"manifest.json").read_bytes()
    assert len(list(ca.ActionParser().replay(root)))==2
    obj=intake.object_path(root,meta["sha256"])
    original_data=obj.read_bytes()
    obj.write_bytes(original_data.replace(b"1:1", b"9:1"))
    with pytest.raises(ValueError):
        list(ca.ActionParser().replay(root))
    with pytest.raises(ValueError):
        intake.ingest(path,meta,root)
    obj.write_bytes(original_data)
    (root/"manifest.json").write_bytes(original.replace(b"synthetic", b"altered"))
    with pytest.raises(ValueError):
        engine(ca.ActionParser().replay(root))
    (root/"manifest.json").write_bytes(original)
    path.write_bytes(b"[]")
    with pytest.raises(ValueError):
        intake.ingest(path,meta,root)
    assert len(intake.verify(root))==1


def test_pdf_reader_explicit_error_and_no_csv_dependency(tmp_path,monkeypatch):
    original=builtins.__import__
    def forbid(name,*args,**kwargs):
        if name=="pypdf":
            raise ImportError("no optional wheel")
        return original(name,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(builtins,"__import__",forbid)
        with pytest.raises(ValueError,match="pypdf"):
            intake.check_pdf(b"%PDF-1.5\n%%EOF")
        entries=load_events(tmp_path,[action("single")],[D0],"csv")
        assert engine(entries).adjust(row()).volume_factor==2


def test_duplicate_receipts_and_unseen_correction(tmp_path):
    root=tmp_path/"cache"
    file,meta=delivery(tmp_path,[action("A")])
    key,_=intake.ingest(file,meta,root)
    other,status=intake.ingest(file,dict(meta,revision="copy"),root)
    assert other!=key and status=="shared"
    review=ca.Evidence(("synthetic:verified",),available_on=D0,boundary=EX,confirmed=True)
    events=list(ca.ActionParser().replay(root,reviews={(key,1):review,(other,1):review}))
    assert len(events)==2 and events[0].receipt_id!=events[1].receipt_id
    assert engine(events).adjust(row()).volume_factor==2
    for bad in (None,END):
        changed=action("V","Revised: Bonus 9:2",supersedes="A")
        sub=tmp_path/str(bad)
        sub.mkdir()
        change,=load_events(sub,[changed],[bad])
        assert engine(events+[change],cutoff=EX,horizon=EX).adjust(row())==engine(events,cutoff=EX,horizon=EX).adjust(row())
        if bad is None:
            assert engine(events+[change]).adjust(row()).status==adj.State.PARTIAL


def test_reviewed_order_basis_and_scope(tmp_path):
    a,b=load_events(tmp_path,[action("one"),action("two","Stock split 3:1 new:old")],[D0,D1])
    legs=tuple((e.event_id,e.version_id,e.ratio) for e in (b,a))
    approval=adj.SameDayReview(OWNERS[0],EX,D2,legs,"synthetic:independent")
    for order in permutations((a,b)):
        assert not engine(order).adjust(row()).event_ids
        result=engine(order,gates=[approval],cutoff=END).adjust(row())
        assert result.event_ids==(b.event_id,a.event_id) and result.volume_factor==6
        assert result.adjusted_ohlcv.open==15 and result.adjusted_ohlcv.volume==42
        assert result.adjusted_ohlcv.high==20 and result.adjusted_ohlcv.low==10
        assert result.adjusted_ohlcv.close==Fraction(35,2)
    for leg in (replace(approval,available_on=FUTURE),replace(approval,boundary=END),
                replace(approval,ordered_legs=(legs[0],(*legs[1][:2],Fraction(3))))):
        assert not engine((a,b),gates=[leg],cutoff=END).adjust(row()).event_ids


@pytest.mark.parametrize("case",["missing","late","unpublished","dividend","range","weekend","delayed","mixed"])
def test_visibility_and_adverse_terms(tmp_path,case):
    notice,known=action("test"),START
    if case=="late":
        known=FUTURE
    elif case=="unpublished":
        known=None
    elif case=="missing":
        notice["isin"]="-"
    elif case=="dividend":
        notice["subject"]="Dividend - Rs. 9"
    elif case=="weekend":
        notice["exDate"]="2024-09-14"
    elif case=="range":
        notice["exDate"]=FUTURE.isoformat()
    elif case=="delayed":
        notice["announcementDate"]=FUTURE.isoformat()
    else:
        notice["subject"]="Bonus 1:1 / Rights Issue"
    history=load_events(tmp_path,[notice],[known])
    out=engine(history,cutoff=END).adjust(row())
    assert out.adjusted_ohlcv==row().ohlcv and out.volume_factor==1
    assert not out.applied and out.coverage==adj.Coverage.UNKNOWN
    if case in ("late","unpublished","range","delayed"):
        assert out==engine([],cutoff=END).adjust(row())
    if case in ("mixed","dividend"):
        assert out.status==adj.State.PARTIAL and out.issues


@pytest.mark.parametrize("sid",["SEC_0020","SEC_0042","SEC_0052","SEC_0021"])
def test_protected_histories(tmp_path,sid):
    exact = action("blocked",owner=sid)
    events=load_events(tmp_path,[exact],[D0])
    assert engine(events,cutoff=END).adjust(row(slot=sid)).status==adj.State.BLOCKED
    if sid=="SEC_0021":
        assert engine(events).adjust(row(slot=sid)).volume_factor==2
    else:
        assert engine(events).adjust(row(slot=sid)).adjusted_ohlcv is None


def test_pair_conflicts_and_label_isolation(tmp_path):
    originals=[action("reused",owner=RENAMED,symbol="LTI"),
               action("bad",isin=identity(NEIGHBOR,EX)["historical_isin"])]
    parsed=load_events(tmp_path,originals,[D0,D0])
    assert all(not event.security_id for event in parsed)
    assert parsed[-1].raw["isin"]==originals[-1]["isin"]
    for who in (OWNERS[0],NEIGHBOR,RENAMED):
        result=engine(parsed).adjust(row(slot=who))
        assert result.issues and not result.event_ids


def test_cumulative_and_deferral(tmp_path):
    terms=[action("first","Stock split 2:1 new:old"),action("last","Bonus 2:3",day=D7),
           action("later","Revised: Bonus 2:3",day=FUTURE,supersedes="last")]
    rows=load_events(tmp_path,terms,[D0,D1,D6])
    view=engine(rows,cutoff=D7,horizon=D7)
    assert view.adjust(row()).volume_factor==2
    with pytest.raises(ValueError):
        engine(rows,horizon=D7,cutoff=D5)
    assert engine(rows,horizon=D5,cutoff=D5).adjust(row()).volume_factor==2
    assert engine(rows[:2],horizon=D7,cutoff=D7).adjust(row()).volume_factor==Fraction(10,3)



def test_external_checksum_and_receipt_binding(tmp_path):
    path,meta=delivery(tmp_path,[action("a")])
    root=tmp_path/"objects-test"
    with pytest.raises(ValueError):
        intake.ingest(path,dict(meta,sha256="f"*64),root)
    assert not root.exists()
    key,_=intake.ingest(path,meta,root)
    entries=intake.verify(root)
    entries[key]["metadata"]["revision"]="substitution"
    manifest=root/"manifest.json"
    good=manifest.read_bytes()
    manifest.write_bytes(intake.canonical(intake.envelope(entries)))
    with pytest.raises(ValueError):
        intake.verify(root)
    manifest.write_bytes(good)
    intake.object_path(root,meta["sha256"]).write_bytes(b"invalid")
    with pytest.raises(ValueError):
        intake.verify(root)


def test_replay_rechecks_bytes(tmp_path,monkeypatch):
    root=tmp_path/"store"
    path,meta=delivery(tmp_path,[action("a")])
    intake.ingest(path,meta,root)
    verify=intake.verify

    def raced(archive):
        verified=verify(archive)
        intake.object_path(archive,meta["sha256"]).write_bytes(path.read_bytes().replace(b"1:1",b"2:1"))
        return verified

    monkeypatch.setattr(intake,"verify",raced)
    with pytest.raises(ValueError):
        list(intake.observations(root))


def test_series_disagreement_and_session(tmp_path):
    notices=[action("B",series="BE"),action("U",owner=NEIGHBOR,ratio="10:1"),
             action("W",owner=RENAMED,day=date(2024,9,14))]
    events=load_events(tmp_path,notices,[START]*3)
    assert all(e.status==ca.Status.QUARANTINE for e in events)
    assert all(not r.applied for r in engine(events).stream(row(slot=k) for k in OWNERS))


def test_direction_and_exclusive_boundary(tmp_path):
    data=[action("a","Reverse split 1:5 new:old"),
          action("b","Face value split from Rs.5 to Rs.2.",day=D6),action("c","Bonus 1:3",day=D7)]
    records=load_events(tmp_path,data,[START,D1,D2])
    assert [v.ratio for v in records]==[Fraction(1,5),Fraction(5,2),Fraction(4,3)]
    view=engine(records)
    assert view.adjust(row()).volume_factor==Fraction(2,3)
    assert view.adjust(row(EX)).volume_factor==Fraction(10,3)
    assert view.adjust(row(D6)).volume_factor==Fraction(4,3)
    assert view.adjust(row(D7)).volume_factor==1
    assert engine(records,horizon=D6).adjust(row(EX)).volume_factor==Fraction(5,2)
    assert engine(records,horizon=D3).adjust(row()).volume_factor==1


def test_hidden_announcement_and_unordered_notice(tmp_path):
    messages=[action("A"),action("B","Revised: Bonus 1:2",supersedes="A"),
              action("C","Dividend",owner=NEIGHBOR,announcementDate=FUTURE.isoformat())]
    events=load_events(tmp_path,messages,[START,None,START])
    assert not engine(events).adjust(row()).event_ids
    assert engine(events,cutoff=END).adjust(row()).volume_factor==2
    assert engine(events,cutoff=END).adjust(row(slot=NEIGHBOR)).issues==()
    assert any("unknown_order" in e.reasons for e in ca.reconcile(events))
    assert not engine([replace(events[0],publication=FUTURE)],cutoff=END).adjust(row()).applied


def test_credibility_and_simultaneous_terms(tmp_path):
    one,two=load_events(tmp_path,[action("A"),action("B","Bonus 2:3")],[D0,D2])
    legs=tuple((e.event_id,e.version_id,e.ratio) for e in (one,two))
    certificate=adj.SameDayReview(OWNER,EX,D1,legs,"synthetic:basis")
    assert not engine([one,two],gates=[certificate]).adjust(row()).applied
    assert not engine([one,two],gates=[replace(certificate,available_on=D3,security_id=NEIGHBOR)]).adjust(row()).applied
    assert not engine([one,two],gates=[replace(certificate,available_on=D3),
                     replace(certificate,available_on=D3,reference="synthetic:disagreement")]).adjust(row()).applied


def test_order_cutoff_and_conflicting_id(tmp_path):
    events=load_events(tmp_path,[action("A"),action("I","Bonus 4:1",owner=NEIGHBOR)],[D0,D1])
    base=row()
    for order in (events,events[::-1]):
        view=engine(order,cutoff=END)
        assert view.adjust(base).volume_factor==2 and view.adjust(row(slot=NEIGHBOR)).volume_factor==5
        assert view.adjust(replace(base,security_id=NEIGHBOR,universe_ticker="ITC")).status==adj.State.BLOCKED
        assert view.adjust(replace(base,universe_ticker="ITC")).status==adj.State.BLOCKED
        assert view.adjust(base).raw is base
        with pytest.raises(ValueError):
            view.adjust(row(FUTURE))
    assert engine(events,horizon=EX,cutoff=EX).adjust(row(EX)).event_ids==()


def test_empty_history_receipts_and_coverage(tmp_path):
    root=tmp_path/"empty"
    intake.initialize(root)
    notices=list(ca.ActionParser().replay(root))
    assert engine(notices).adjust(row()).status==adj.State.UNVERIFIED
    for claim in (replace(complete(),start=D1),replace(complete(),end=D7),complete(NEIGHBOR)):
        assert engine(notices,inventory=[claim]).adjust(row()).coverage==adj.Coverage.UNKNOWN
    assert not engine(notices).adjust(row()).coverage_refs



def test_intact_entries_do_not_excuse_wrong_envelope(tmp_path):
    root=tmp_path/"standalone"
    path,meta=delivery(tmp_path,[action("root")])
    intake.ingest(path,meta,root)
    file=root/"manifest.json"
    doc=json.loads(file.read_bytes())
    doc["sha256"]="0"*64
    file.write_bytes(intake.canonical(doc))
    with pytest.raises(ValueError):
        intake.verify(root)


def test_incomplete_csv_even_if_required_cells_present(tmp_path):
    path,meta=delivery(tmp_path,[action("id")],fmt="csv")
    path.write_bytes(b"SYMBOL,SUBJECT,EX-DATE,Comment\r\nXYZ,Dividend,01-Aug-2024\r\n")
    with pytest.raises(ValueError):
        intake.ingest(path,dict(meta,sha256=intake.digest(path.read_bytes())),tmp_path/"cache")
    assert not (tmp_path/"cache").exists()


def test_denied_permission_cannot_create_store(tmp_path):
    path,meta=delivery(tmp_path,[action("id")])
    for reference in ("pending","DENIED","unknown","none","-"):
        with pytest.raises(ValueError):
            intake.ingest(path,dict(meta,permission=reference),tmp_path/"cache")
    assert not (tmp_path/"cache").exists()


def test_unseparated_material_components(tmp_path):
    event,=load_events(tmp_path,[action("X","Bonus 1:1 Dividend - Rs. 10")],[D0])
    assert set(event.terms.components)=={ca.Category.BONUS,ca.Category.DIVIDEND}
    assert engine([event]).adjust(row()).issues


def test_same_notice_conflicting_terms_unknown_or_tied_order(tmp_path):
    first=action("1")
    later=action("2","Revised: Bonus 3:1",supersedes="1")
    events=load_events(tmp_path,[first,later],[D0,D0])
    view=engine(events,cutoff=END)
    assert not view.adjust(row()).applied
    assert len(view.adjust(row()).issues)==2


def test_unsupported_credit_chains_and_ineligible_mode(tmp_path):
    announcements=[action("new","Revised: Bonus 3:1",supersedes="absent"),
                   action("old","Bonus 1:1",owner=NEIGHBOR,exDate="2024-09-13")]
    observed=load_events(tmp_path,announcements,[D0,D0])
    assert not engine(observed).adjust(row()).applied
    assert engine(observed).adjust(row()).issues
    with pytest.raises(ValueError):
        engine([],cutoff=D0,horizon=END)


def test_future_only_revision_is_invisible_until_known(tmp_path):
    messages=[action("a"),action("b","Revised: Bonus 2:3",day=FUTURE,supersedes="a")]
    items=load_events(tmp_path,messages,[D0,D7])
    assert engine(items,cutoff=D6,horizon=D6).adjust(row()).volume_factor==2
    assert engine(items,cutoff=D7,horizon=D7).adjust(row()).volume_factor==1
    assert engine(items,cutoff=END,horizon=END).adjust(row()).volume_factor==1



def test_selection_failure_keeps_diagnostic_precedence(tmp_path):
    events=load_events(tmp_path,[action("ticker")],[D0])
    mislabeled=replace(row(),universe_ticker="ITC",historical_isin="INVALID")
    blocked=engine(events).adjust(mislabeled)
    assert blocked.reasons==("selection_mismatch",) and blocked.raw is mislabeled


def test_inconsistent_unpublished_blob_cannot_be_adopted(tmp_path):
    source,meta=delivery(tmp_path,[action("orphan")])
    root=tmp_path/"store"
    intake.initialize(root)
    obj=intake.object_path(root,meta["sha256"])
    obj.parent.mkdir(parents=True)
    bad=b"unreferenced corrupt delivery"
    obj.write_bytes(bad)
    with pytest.raises(ValueError):
        intake.ingest(source,meta,root)
    assert not intake.verify(root) and obj.read_bytes()==bad



@pytest.mark.parametrize("body", [
    b"<html>Challenge</html>",
    b'[{"symbol":"S","exDate":null,"subject":"Bonus 1:1","subject":"Bonus 2:1"}]',
    b'[{"symbol":"S","exDate":"20-Feb-2024","subject":"Bonus 1:1"},null]',
    b'[{"symbol":"Z","subject":"AGM","exDate":"31-Nov-2025"}]',
])
def test_failed_refresh_keeps_last_readable_history(tmp_path,body):
    approved = load_events(tmp_path,[action("A")],[START])
    root = tmp_path/"cache"
    prior = (root/"manifest.json").read_bytes()
    src, meta = delivery(tmp_path,[action("B")])
    src.write_bytes(body)
    with pytest.raises(ValueError):
        intake.ingest(src,dict(meta,sha256=intake.digest(body)),root)
    assert (root/"manifest.json").read_bytes()==prior
    assert len(intake.verify(root))==1
    ref = ca.Evidence(("synthetic:1",),available_on=START,confirmed=True,boundary=EX)
    assert tuple(ca.ActionParser().replay(root,reviews={(approved[0].receipt_id,1):ref}))==approved


def test_store_scope_and_subdirectory_marker(tmp_path,monkeypatch):
    folder = tmp_path/"temporary-production"
    source,meta = delivery(tmp_path,[action("Z")])
    monkeypatch.setattr(intake,"STORE",folder)
    unlabelled = dict(meta,source="test-feed",permission="stand-in",url="https://files.invalid/export")
    with pytest.raises(ValueError):
        intake.ingest(source,unlabelled,folder)
    provider=dict(meta,source="Synthetic",permission="stand-in",url="https://example.org/receipt")
    with pytest.raises(ValueError):
        intake.ingest(source,provider,folder)
    assert not folder.exists()


def test_current_symbol_does_not_own_an_earlier_notice(tmp_path):
    sid=RENAMED
    last=date(2022,12,2)
    transition=date(2022,12,5)
    event,=load_events(tmp_path,[action("rename",owner=sid,day=transition)],[last])
    known=engine([event],cutoff=END)
    prior=row(last,sid)
    assert known.adjust(prior).volume_factor==2 and prior.historical_symbol=="LTI"
    assert known.adjust(row(transition,sid)).volume_factor==1
    assert known.adjust(replace(prior,historical_symbol="LTIM")).status==adj.State.BLOCKED


def test_tied_distinct_publication_rows_never_sort_by_delivery(tmp_path):
    raw_notices=[action("O"),action("R","Revised: Bonus 2:1",supersedes="O")]
    parsed=load_events(tmp_path,raw_notices,[D0,D0])
    baseline=engine(parsed).adjust(row())
    assert baseline==engine(reversed(parsed)).adjust(row())
    assert len(baseline.issues)==2 and baseline.volume_factor==1
    with pytest.raises(TypeError):
        engine(parsed).adjust(baseline)
    assert row().ohlcv==baseline.raw.ohlcv
