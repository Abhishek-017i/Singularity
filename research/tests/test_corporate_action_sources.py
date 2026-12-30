"""Small offline fixtures for corporate-action intake."""
import hashlib
import json

import pytest

from research.data_pipeline import corporate_action_sources as ca


@pytest.fixture
def meta():
    return dict(source="synthetic", permission="fixture rights", format="json",
                acquired_at="2026-02-01T01:00:00Z", requested=list(ca.WINDOW), reported=None,
                url="https://example.org/actions", scope="all_equities_all_actions", date_basis="ex")


@pytest.fixture
def row():
    return dict(symbol="VBL", isin="INE200M01013", series="EQ", subject="Bonus 1:1",
                exDate="12-Sep-2024", recDate="-", caBroadcastDate=None)


@pytest.fixture
def root(tmp_path):
    return tmp_path / "store"


def local(root, data, name="example.json"):
    path = root.parent / name
    path.write_bytes(data)
    return path


def test_json_observations_and_availability(root, row, meta):
    items = [row, row, dict(row, subject="AGM"),
             dict(row, subject="Withdrawn", revision=1, publicationDate="2024-09-13"),
             dict(row, subject="Revised?", announcementDate="2024-08-01", recDate="14-Sep-2024")]
    raw = json.dumps(items).encode()
    key, status = ca.ingest(local(root, raw), meta, root)
    assert status == "new"
    entries = ca.verify(root)
    sha = hashlib.sha256(raw).hexdigest()
    assert ca.object_path(root, sha).read_bytes() == raw
    assert entries[key]["profile"]["unknown"]["broadcast"] == 5
    data = list(ca.observations(root))
    assert [(k, i, original) for k, i, original, _ in data] == [
        (key, i, original) for i, original in enumerate(items, 1)]
    fields = data[-1][3]
    assert fields["record"] == "14-Sep-2024"
    assert fields["announcement"] == "2024-08-01"
    assert fields["broadcast"] is None and "publication" not in fields
    assert data[-2][3]["publication"] == "2024-09-13"
    assert fields["isin"] == "INE200M01013"
    hit, = ca.HistoricalScope().diagnose(fields).values()
    assert hit == {"label": "VBL", "state": "review_identifier", "quarantined": True}


def test_csv_bom_extension_and_historical_pair(root, meta):
    raw = ("\ufeffSYMBOL ,ISIN,SERIES,PURPOSE,EX-DATE,RECORD DATE,Version\r\n"
           'LTI,INE214T01019,BE,"Rights, pending",02-Dec-2022,-,001\r\n').encode()
    ca.ingest(local(root, raw, "original.csv"), dict(meta, format="csv"), root)
    (_, _, original, fields), = ca.observations(root)
    assert original["Version"] == "001" and original["RECORD DATE"] == "-"
    assert fields["series"] == "BE" and fields["subject"] == "Rights, pending"
    scope = ca.HistoricalScope()
    assert len(scope.slots) == 60 and len(scope.blocked) == 3
    hit, = scope.diagnose(fields).values()
    assert hit["label"] == "LTM" and hit["state"] == "pair_in_span"


@pytest.mark.parametrize("fmt,body", [
    ("csv", b""), ("csv", b"A,B\n3,4"), ("csv", b"SYMBOL,PURPOSE,EX-DATE\n"),
    ("csv", b"SYMBOL,PURPOSE,EX-DATE\na,b"), ("csv", b'X,"foo'),
    ("csv", b"SYMBOL,Symbol,PURPOSE,EX-DATE\na,b,c,-"),
    ("csv", b"SYMBOL,SYMBOL,PURPOSE,EX-DATE\na,b,c,-"),
    ("csv", b"SYMBOL,PURPOSE,EX-DATE\na,b,31-Feb-2024"),
    ("json", b"[]"), ("json", b"{}"), ("json", b"["), ("json", b"[null]"),
    ("json", b'[{"symbol":"a","symbol":"b","subject":"x","exDate":null}]'),
    ("json", b'[{"symbol":"a","subject":"x","exDate":null,"extra":{"a":1,"a":2}}]'),
    ("json", b'[{"symbol":"a","subject":"x","exDate":null,"extra":NaN}]'),
    ("json", b'[{"message":"denied"}]'), ("json", b"<html>Access denied</html>"),
    ("json", b"\xff"), ("pdf", b"%PDF-1.7\ntruncated"),
])
def test_invalid_input_never_published(root, meta, fmt, body):
    with pytest.raises(ValueError):
        ca.ingest(local(root, body), dict(meta, format=fmt), root)
    assert not root.exists()


@pytest.mark.parametrize("change", [
    {"permission": ""}, {"reported": ["2024-11-01", "2024-01-01"]},
    {"requested": None}, {"sha256": "a" * 64}, {"acquired_at": "2025-01-02"},
    {"url": "https://example.org/?token=x"}, {"complete": True},
])
def test_bad_metadata(root, row, meta, change):
    with pytest.raises(ValueError):
        ca.ingest(local(root, json.dumps([row]).encode()), {**meta, **change}, root)
    assert not root.exists()


def test_idempotent_versions_and_offline_replay(root, meta, row):
    first = json.dumps([row]).encode()
    path = local(root, first)
    key, status = ca.ingest(path, meta, root)
    manifest = root / "manifest.json"
    before = manifest.read_bytes()
    assert ca.ingest(path, meta, root) == (key, "duplicate")
    assert manifest.read_bytes() == before
    second = root.parent / "second"
    assert ca.ingest(path, dict(reversed(list(meta.items()))), second) == (key, status)
    assert before == (second / "manifest.json").read_bytes()
    assert ca.ingest(path, dict(meta, revision="r2"), root)[1] == "shared"
    path.write_bytes(json.dumps([dict(row, subject="Cancelled")]).encode())
    assert ca.ingest(path, dict(meta, revision="r3"), root)[1] == "new"
    path.unlink()
    assert len(ca.verify(root)) == 3
    assert ca.object_path(root, ca.digest(first)).read_bytes() == first
    assert len(list(ca.observations(root))) == 3


def test_corrupt_manifest_and_blob(root, row, meta):
    original = json.dumps([row]).encode()
    path = local(root, original)
    ca.ingest(path, meta, root)
    manifest = root / "manifest.json"
    good = manifest.read_bytes()
    manifest.write_bytes(good.replace(b"synthetic", b"incorrect"))
    with pytest.raises(ValueError):
        ca.verify(root)
    manifest.write_bytes(good)
    obj = ca.object_path(root, ca.digest(original))
    obj.write_bytes(b"changed")
    with pytest.raises(ValueError):
        ca.ingest(path, meta, root)
    assert obj.read_bytes() == b"changed"
    obj.unlink()
    with pytest.raises(ValueError):
        ca.verify(root)


def test_interrupted_publication(root, row, meta, monkeypatch):
    path = local(root, json.dumps([row]).encode())
    ca.initialize(root)
    write = ca._atomic_write_bytes

    def fail_commit(dest, data):
        if dest.name == "manifest.json":
            raise OSError("simulated interruption")
        write(dest, data)

    with monkeypatch.context() as patch:
        patch.setattr(ca, "_atomic_write_bytes", fail_commit)
        with pytest.raises(OSError, match="interruption"):
            ca.ingest(path, meta, root)
    assert ca.verify(root) == {}
    assert ca.ingest(path, meta, root)[1] == "shared"
    assert len(ca.verify(root)) == 1


def test_coverage(root, row, meta):
    ca.initialize(root)
    assert ca.coverage(root)["years"][2024]["missing_days"] == 366
    path = local(root, json.dumps([row, dict(row, exDate=None)]).encode())
    ca.ingest(path, meta, root)
    report = ca.coverage(root)
    assert report["by_source"] == {"synthetic": 2}
    assert report["undated"] == 1 and not report["complete"]
    stats = report["years"][2024]
    assert stats["requested_days"] == 366 and stats["reported_days"] == 0
    assert stats["acquired_days"] == stats["observed_days"] == stats["unknown_days"] == 1
    assert stats["missing_days"] == 365
    ca.ingest(path, dict(meta, reported=["2024-09-01", "2024-09-30"]), root)
    revised = ca.coverage(root)["years"][2024]
    assert revised["acquired_days"] == revised["reported_days"] == 30
    assert revised["verified_complete_days"] == 0
    assert revised["observed_days"] == 1


def test_authorized_provider_mapping(root, meta):
    raw = b'[{"Instrument":"ABC","Text":"Odd action","Day":null,"revision":{"id":2}}]'
    mapping = {"Instrument": "symbol", "Text": "subject", "Day": "ex"}
    ca.ingest(local(root, raw), dict(meta, column_map=mapping, scope="single"), root)
    (_, _, original, fields), = ca.observations(root)
    assert original["revision"] == {"id": 2} and fields["ex"] is None
    assert ca.coverage(root)["years"][2024]["acquired_days"] == 0



def test_pending_and_orphans(root, meta, row):
    ca.initialize(root)
    path = local(root, json.dumps([row]).encode())
    sha = ca.digest(path.read_bytes())
    held = [{"state": "permission_unknown", "filename": "held.body", "sha256": sha},
            {"state": "awaiting_delivery", "filename": "notice.pdf", "sha256": None}]
    (root / "pending.json").write_bytes(ca.canonical(held))
    (root / "held.body").write_bytes(path.read_bytes())
    assert ca.check_pending(root) == held
    assert ca.coverage(root)["by_source"] == {}
    (root / "held.body").write_bytes(b"wrong")
    with pytest.raises(ValueError):
        ca.check_pending(root)
    obj = ca.object_path(root, sha)
    obj.parent.mkdir(parents=True)
    obj.write_bytes(b"wrong")
    with pytest.raises(ValueError):
        ca.ingest(path, meta, root)
    assert ca.verify(root) == {}


def test_missing_manifest_and_incomplete_delivery(root, meta, row):
    path = local(root, json.dumps([row]).encode())
    ca.ingest(path, dict(meta, reported=list(ca.WINDOW), scope="filtered"), root)
    stats = ca.coverage(root)["years"][2024]
    assert stats["reported_days"] == 366
    assert stats["missing_days"] == 366 and stats["acquired_days"] == 0
    (root / "manifest.json").unlink()
    with pytest.raises(ValueError, match="Missing manifest"):
        ca.ingest(path, meta, root)


def test_unknown_identity_and_unsupported_column(root, meta, row):
    path = local(root, json.dumps([dict(row, symbol="FUTURE", isin=None)]).encode())
    with pytest.raises(ValueError):
        ca.ingest(path, dict(meta, column_map={"absent": "series"}), root)
    ca.ingest(path, meta, root)
    (_, _, raw, fields), = ca.observations(root)
    assert raw["isin"] is None
    assert ca.HistoricalScope().diagnose(fields) == {}


def test_multiple_versions_and_outside_dates(root, meta, row):
    path = local(root, json.dumps([dict(row, exDate="01-Jan-2026")]).encode())
    ca.ingest(path, dict(meta, revision="original"), root)
    ca.ingest(path, dict(meta, revision="notice revision"), root)
    assert ca.coverage(root)["outside_window"] == 2
    assert len(list(ca.observations(root))) == 2
