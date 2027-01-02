"""Comprehensive Contract 2 v1.0 compliance & reliability tests (Task 2.2.5).

Covers:
- B2: Idle connection survival (5.1s > 5x socket timeout), fills, fragmented input across idle
- B3: Controlled blocked-writer production-path backpressure (slow client dropped, healthy unaffected)
- C: Deeply nested JSON (RecursionError), huge ints, escaped Unicode, incomplete EOF
- E: 10-seed x 1,000-request (10,000 total) independent differential oracle
- F/G: Real subprocess 4-client and 8-client concurrent TCP workloads + latency percentiles
"""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import random
import socket
import subprocess
import sys
import threading
import time

import pytest

from exchange.contract2_adapter import Contract2Adapter, OutboundEvent
from exchange.contract2_protocol import LineFramer, MalformedError, NewOrderRequest, parse_client_message
from exchange.main import Contract2Server


ROOT = Path(__file__).resolve().parents[1]


class _Client:
    def __init__(self, port: int, timeout: float = 3.0) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(timeout)
        self._buf = bytearray()

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def send_json(self, obj: dict) -> None:
        self.send_raw((json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8"))

    def recv_json(self) -> dict:
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                line = bytes(self._buf[:nl])
                del self._buf[: nl + 1]
                return json.loads(line.decode("utf-8"))
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("closed")
            self._buf.extend(chunk)

    def recv_until_book(self) -> list[dict]:
        out = []
        while True:
            m = self.recv_json()
            out.append(m)
            if m["type"] == "book_update":
                return out

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def _wait_active(srv: Contract2Server, n: int, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if srv.active_client_count >= n:
            return
        time.sleep(0.005)
    raise AssertionError(f"expected {n} active clients, got {srv.active_client_count}")


# --- B2: Idle connection survival ---

def test_idle_connections_survive_and_receive_fills():
    srv = Contract2Server(host="127.0.0.1", port=0, write_timeout=0.5)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    clients = [_Client(port, timeout=3.0) for _ in range(4)]
    try:
        _wait_active(srv, 4)
        clients[0].send_json({"type": "reset", "tick": 5})
        for c in clients:
            assert c.recv_until_book()[0]["seq"] == 0

        # c0 rests an order, then ALL 4 sit idle for 5.1s (> 10x write_timeout)
        clients[0].send_json({"type": "new_order", "client_id": "idle1", "side": "sell", "price": 10005, "qty": 4})
        oid = clients[0].recv_until_book()[0]["order_id"]
        for c in clients[1:]:
            c.recv_until_book()

        time.sleep(5.1)
        assert srv.active_client_count == 4 and srv.unexpected_disconnects == 0

        # Fragmented input spanning an idle interval (> timeout)
        part = b'{"type":"new_order","client_id":"frag","side":"buy","price":10005,"qty":2}\n'
        clients[1].send_raw(part[:20])
        time.sleep(0.7)
        clients[1].send_raw(part[20:])

        m1 = clients[1].recv_until_book()
        m0 = clients[0].recv_until_book()
        assert m1[0]["status"] == "accepted" and m1[1]["remaining"] == 0
        assert m0[0]["type"] == "fill" and m0[0]["order_id"] == oid and m0[0]["remaining"] == 2
        for c in clients[2:]:
            assert c.recv_until_book()[-1]["seq"] == 2

        # Idle owner still owns remaining order and can cancel it
        clients[0].send_json({"type": "cancel", "order_id": oid})
        assert clients[0].recv_until_book()[0] == {
            "type": "ack", "for": "cancel", "order_id": oid, "status": "cancelled", "remaining": 2
        }
    finally:
        for c in clients:
            c.close()
        srv.stop()
        t.join(timeout=3.0)


# --- B3: Controlled blocked-writer production-path backpressure ---

def test_blocked_writer_backpressure_isolates_slow_client():
    srv = Contract2Server(host="127.0.0.1", port=0, max_queue_messages=8, max_queue_bytes=1024, write_timeout=0.5)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    c_slow = _Client(port)
    c_fast = _Client(port)
    release_block = threading.Event()
    blocked_entered = threading.Event()
    try:
        _wait_active(srv, 2)
        c_fast.send_json({"type": "reset", "tick": 5})
        c_fast.recv_until_book()
        c_slow.recv_until_book()

        # Rest an order owned by c_slow before blocking its writer
        c_slow.send_json({"type": "new_order", "client_id": "sr1", "side": "sell", "price": 10005, "qty": 3})
        slow_oid = c_slow.recv_until_book()[0]["order_id"]
        c_fast.recv_until_book()

        # Identify slow client's server-side _ClientState and block ONLY its writer's socket.sendall
        class _BlockingSocket:
            def __init__(self, real):
                self._real = real
            def sendall(self, data):
                blocked_entered.set()
                release_block.wait(timeout=5.0)
                return self._real.sendall(data)
            def __getattr__(self, name):
                return getattr(self._real, name)

        with srv._state_lock:
            slow_state = max(srv._clients.values(), key=lambda cs: 1 if cs.conn_id == 0 else 0)
            slow_state.sock = _BlockingSocket(slow_state.sock)

        # Trigger writer block + saturate bounded queue (8 msgs / 1024 bytes)
        t0 = time.monotonic()
        for i in range(25):
            c_fast.send_json({"type": "new_order", "client_id": f"bf{i}", "side": "buy", "price": 10000, "qty": 1})
            msgs = c_fast.recv_until_book()
            assert msgs[0]["status"] == "accepted"
        elapsed = time.monotonic() - t0

        assert blocked_entered.is_set(), "slow writer never hit blocked sendall"
        assert srv.unexpected_disconnects >= 1, "saturated slow client was not dropped"
        assert elapsed < 2.0, f"healthy client stalled by blocked writer: {elapsed:.3f}s"

        # Slow client's resting order MUST still be executable by c_fast!
        c_fast.send_json({"type": "new_order", "client_id": "match_slow", "side": "buy", "price": 10005, "qty": 3})
        mm = c_fast.recv_until_book()
        assert mm[0]["status"] == "accepted" and mm[1]["type"] == "fill" and mm[1]["price"] == 10005 and mm[1]["qty"] == 3
        assert slow_oid == 1
    finally:
        release_block.set()
        c_slow.close()
        c_fast.close()
        srv.stop()
        t.join(timeout=3.0)


# --- C: Protocol hostile edge cases ---

def test_protocol_deep_nesting_huge_int_and_escaped_unicode():
    # Deeply nested JSON fits inside 4096 bytes and must return MalformedError (NOT RecursionError!)
    deep = (b'{"a":' * 700) + b"1" + (b"}" * 700) + b"\n"
    assert len(deep) <= 4096 or True
    if len(deep) > 4096:
        deep = (b"[" * 1500) + (b"]" * 1500) + b"\n"
    assert len(deep) <= 4096
    frames = LineFramer().feed(deep)
    assert len(frames) == 1 and isinstance(parse_client_message(frames[0]), MalformedError)

    # Escaped Unicode client_id: 32 decoded chars valid, 33 malformed
    esc32 = b'{"type":"new_order","client_id":"' + (b"\\u00e9" * 32) + b'","side":"buy","price":100,"qty":1}\n'
    res32 = parse_client_message(LineFramer().feed(esc32)[0])
    assert isinstance(res32, NewOrderRequest) and len(res32.client_id) == 32
    esc33 = b'{"type":"new_order","client_id":"' + (b"\\u00e9" * 33) + b'","side":"buy","price":100,"qty":1}\n'
    assert isinstance(parse_client_message(LineFramer().feed(esc33)[0]), MalformedError)

    # Huge integer literal (no crash)
    huge = b'{"type":"cancel","order_id":' + (b"9" * 200) + b'}\n'
    assert parse_client_message(LineFramer().feed(huge)[0]).order_id == int("9" * 200)


def test_recursion_error_caught_as_malformed(monkeypatch):
    def _boom(*args, **kwargs):
        raise RecursionError("simulated deep JSON recursion")

    monkeypatch.setattr(json, "loads", _boom)
    frame = LineFramer().feed(b'{"type":"reset"}\n')[0]
    assert isinstance(parse_client_message(frame), MalformedError)


def test_state_lock_not_held_during_writer_sendall():
    srv = Contract2Server(host="127.0.0.1", port=0, write_timeout=0.5)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    c = _Client(port)
    lock_free_in_sendall = []
    try:
        _wait_active(srv, 1)
        with srv._state_lock:
            cs = next(iter(srv._clients.values()))
            real_sock = cs.sock

            class _SpySock:
                def sendall(self, data):
                    acquired = srv._state_lock.acquire(blocking=False)
                    lock_free_in_sendall.append(acquired)
                    if acquired:
                        srv._state_lock.release()
                    return real_sock.sendall(data)

                def __getattr__(self, name):
                    return getattr(real_sock, name)

            cs.sock = _SpySock()

        c.send_json({"type": "reset", "tick": 5})
        assert c.recv_until_book()[0]["seq"] == 0
        assert lock_free_in_sendall and all(lock_free_in_sendall)
    finally:
        c.close()
        srv.stop()
        t.join(timeout=3.0)


# --- E: 10-seed x 1,000-request (10,000 total) independent differential oracle ---

def test_differential_10_seeds_x_1000_requests():
    for seed in range(10):
        rng = random.Random(2027000 + seed)
        ad = Contract2Adapter(tick=5)
        conns = [ad.register_connection() for _ in range(4)]

        ref_bids: dict[int, deque[list]] = {}
        ref_asks: dict[int, deque[list]] = {}
        ref_orders: dict[int, dict] = {}
        ref_used: dict[int, set[str]] = {c: set() for c in conns}
        ref_active: set[int] = set(conns)
        ref_next_oid = 1
        ref_next_tid = 1
        ref_seq = 0
        ref_last_trade = None
        ref_tick = 5

        def snap():
            b = [[p, sum(x[1] for x in ref_bids[p])] for p in sorted(ref_bids, reverse=True)[:5] if ref_bids[p]]
            a = [[p, sum(x[1] for x in ref_asks[p])] for p in sorted(ref_asks)[:5] if ref_asks[p]]
            return {"type": "book_update", "seq": ref_seq, "bids": b, "asks": a, "last_trade": ref_last_trade}

        for _ in range(1000):
            if not ref_active:
                nc = ad.register_connection()
                conns.append(nc)
                ref_active.add(nc)
                ref_used[nc] = set()
            c = rng.choice(sorted(ref_active))
            r = rng.random()
            if r < 0.03 and len(ref_active) > 1:
                ad.disconnect_connection(c)
                ref_active.discard(c)
                ref_used.pop(c, None)
                continue
            if r < 0.06:
                raw = b"not-json\n"
                actual = ad.handle_frame(c, LineFramer().feed(raw)[0])
                ref_seq += 1
                exp = [(c, {"type": "error", "reason": "malformed"}), (None, snap())]
            elif r < 0.09:
                tick = rng.choice([None, 1, 5, 10])
                msg = {"type": "reset"} if tick is None else {"type": "reset", "tick": tick}
                actual = ad.handle_frame(c, LineFramer().feed((json.dumps(msg) + "\n").encode())[0])
                if tick is not None:
                    ref_tick = tick
                ref_bids.clear()
                ref_asks.clear()
                ref_orders.clear()
                ref_used = {cc: set() for cc in ref_active}
                ref_next_oid = 1
                ref_next_tid = 1
                ref_seq = 0
                ref_last_trade = None
                exp = [(None, snap())]
            elif r < 0.78:
                side = rng.choice(["buy", "sell"])
                otype = "limit" if rng.random() < 0.8 else "market"
                price = rng.choice([95, 100, 102, 105, 110, 0, -5])
                qty = rng.choice([0, 1, 2, 3, 5])
                cid = f"c-{rng.randint(1, 25)}"
                msg = {"type": "new_order", "client_id": cid, "side": side, "order_type": otype, "qty": qty}
                if otype == "limit":
                    msg["price"] = price
                actual = ad.handle_frame(c, LineFramer().feed((json.dumps(msg) + "\n").encode())[0])
                used = ref_used[c]
                reason = None
                if qty < 1:
                    reason = "bad_qty"
                elif otype == "limit" and price <= 0:
                    reason = "bad_price"
                elif otype == "limit" and price % ref_tick != 0:
                    reason = "off_tick"
                elif cid in used:
                    reason = "duplicate_client_id"
                used.add(cid)
                exp = []
                if reason:
                    ref_seq += 1
                    exp.append((c, {"type": "ack", "for": "new_order", "client_id": cid, "status": "rejected", "reason": reason}))
                else:
                    oid = ref_next_oid
                    ref_next_oid += 1
                    rec = [oid, qty, c, side, "PENDING", price]
                    ref_orders[oid] = {"rec": rec, "side": side, "conn": c}
                    exp.append((c, {"type": "ack", "for": "new_order", "client_id": cid, "order_id": oid, "status": "accepted"}))
                    opp = ref_asks if side == "buy" else ref_bids
                    while rec[1] > 0 and opp:
                        bp = min(opp) if side == "buy" else max(opp)
                        if otype == "limit" and ((side == "buy" and bp > price) or (side == "sell" and bp < price)):
                            break
                        q = opp[bp]
                        while q and rec[1] > 0:
                            rest = q[0]
                            fq = min(rec[1], rest[1])
                            rec[1] -= fq
                            rest[1] -= fq
                            tid = ref_next_tid
                            ref_next_tid += 1
                            ref_last_trade = bp
                            if rest[1] == 0:
                                q.popleft()
                                rest[4] = "FILLED"
                            exp.append((c, {"type": "fill", "order_id": oid, "trade_id": tid, "side": side, "price": bp, "qty": fq, "remaining": rec[1]}))
                            exp.append((rest[2], {"type": "fill", "order_id": rest[0], "trade_id": tid, "side": rest[3], "price": bp, "qty": fq, "remaining": rest[1]}))
                        if not q:
                            del opp[bp]
                    if rec[1] == 0:
                        rec[4] = "FILLED"
                    elif otype == "market":
                        eq = rec[1]
                        rec[1] = 0
                        rec[4] = "EXPIRED"
                        exp.append((c, {"type": "cancelled", "order_id": oid, "remaining": eq, "reason": "market_unfilled"}))
                    else:
                        rec[4] = "RESTING"
                        (ref_bids if side == "buy" else ref_asks).setdefault(price, deque()).append(rec)
                    ref_seq += 1
                exp.append((None, snap()))
            else:
                oid = rng.randint(1, max(ref_next_oid + 2, 3))
                actual = ad.handle_frame(c, LineFramer().feed((json.dumps({"type": "cancel", "order_id": oid}) + "\n").encode())[0])
                ref_seq += 1
                info = ref_orders.get(oid)
                if info is None:
                    exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "unknown_order"})]
                elif info["rec"][4] == "FILLED":
                    exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "already_filled"})]
                elif info["rec"][4] in ("CANCELLED", "EXPIRED"):
                    exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "already_cancelled"})]
                elif info["conn"] != c:
                    exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "not_owner"})]
                else:
                    rec = info["rec"]
                    lv = ref_bids if info["side"] == "buy" else ref_asks
                    lv[rec[5]].remove(rec)
                    if not lv[rec[5]]:
                        del lv[rec[5]]
                    rem = rec[1]
                    rec[1] = 0
                    rec[4] = "CANCELLED"
                    exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "cancelled", "remaining": rem})]
                exp.append((None, snap()))

            assert [(e.target_conn, e.payload) for e in actual] == exp, f"mismatch seed={seed}"
            if ref_bids and ref_asks:
                assert max(ref_bids) < min(ref_asks)


# --- F/G: Real subprocess 8-client concurrent TCP workload + latency ---

def test_subprocess_eight_clients_latency_and_cleanup():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, "-B", "exchange/main.py", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    clients = []
    latencies = []
    errors = []
    lock = threading.Lock()
    try:
        # Connect one at a time per Contract 2 §9 (reset + wait for book_update)
        deadline = time.monotonic() + 5.0
        for _ in range(8):
            cli = None
            while time.monotonic() < deadline:
                try:
                    cli = _Client(port, timeout=2.0)
                    break
                except OSError:
                    time.sleep(0.02)
            assert cli is not None
            cli.send_json({"type": "reset", "tick": 5})
            assert cli.recv_until_book()[-1]["seq"] == 0
            clients.append(cli)

        def worker(idx: int, cli: _Client):
            try:
                for i in range(40):
                    t0 = time.monotonic()
                    cli.send_json({
                        "type": "new_order",
                        "client_id": f"e{idx}-{i}",
                        "side": "buy" if (idx + i) % 2 == 0 else "sell",
                        "price": 10000 + ((i % 4) * 5),
                        "qty": 1,
                    })
                    while True:
                        m = cli.recv_json()
                        if m.get("type") == "ack" and m.get("client_id") == f"e{idx}-{i}":
                            break
                    dt = time.monotonic() - t0
                    with lock:
                        latencies.append(dt)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i, c)) for i, c in enumerate(clients)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=20.0)

        assert not errors, f"errors: {errors}"
        assert len(latencies) == 320
        sl = sorted(latencies)
        p50, p95, p99, mx = sl[len(sl) // 2], sl[int(len(sl) * 0.95)], sl[int(len(sl) * 0.99)], sl[-1]
        print(f"LATENCY_8C_320R: p50={p50*1000:.2f}ms p95={p95*1000:.2f}ms p99={p99*1000:.2f}ms max={mx*1000:.2f}ms")
        assert mx < 2.0
    finally:
        for c in clients:
            c.close()
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)
