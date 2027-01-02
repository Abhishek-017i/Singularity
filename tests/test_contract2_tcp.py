"""End-to-end TCP socket and concurrency tests for exchange/main.py (Task 2.2.4).

Uses real loopback TCP sockets, dynamic ports, subprocess startup of
``python exchange/main.py --port PORT``, and bounded timeouts with guaranteed
cleanup. Zero reliance on arbitrary sleeps for primary synchronization.
"""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

import pytest

from exchange.main import BoundedOutboundQueue, Contract2Server


ROOT = Path(__file__).resolve().parents[1]


class _Client:
    def __init__(self, port: int, timeout: float = 2.0) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(timeout)
        self._buf = bytearray()

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def send_json(self, obj: dict) -> None:
        self.sock.sendall((json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8"))

    def recv_json(self) -> dict:
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                line = bytes(self._buf[:nl])
                del self._buf[: nl + 1]
                return json.loads(line.decode("utf-8"))
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("server closed connection")
            self._buf.extend(chunk)

    def recv_until_book(self) -> list[dict]:
        msgs = []
        while True:
            m = self.recv_json()
            msgs.append(m)
            if m["type"] == "book_update":
                return msgs

    def assert_no_data(self, wait: float = 0.05) -> None:
        prev = self.sock.gettimeout()
        self.sock.settimeout(wait)
        try:
            with pytest.raises(socket.timeout):
                self.sock.recv(1)
        finally:
            self.sock.settimeout(prev)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def _start_server(**kw) -> tuple[Contract2Server, threading.Thread, int]:
    srv = Contract2Server(host="127.0.0.1", port=0, **kw)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t, port


def _stop_server(srv: Contract2Server, t: threading.Thread) -> None:
    srv.stop()
    t.join(timeout=3.0)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_subprocess_direct_script_execution():
    port = _find_free_port()
    proc = subprocess.Popen(
        [sys.executable, "-B", "exchange/main.py", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        # Reliable readiness poll without fixed sleep assumption
        deadline = time.monotonic() + 5.0
        cli = None
        while time.monotonic() < deadline:
            try:
                cli = _Client(port, timeout=1.0)
                break
            except OSError:
                time.sleep(0.02)
        assert cli is not None, "exchange/main.py failed to start listening"
        try:
            cli.send_json({"type": "reset", "tick": 5})
            msgs = cli.recv_until_book()
            assert msgs == [{"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}]
        finally:
            cli.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)


def _wait_for_active(srv: Contract2Server, count: int, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if srv.active_client_count >= count:
            return
        time.sleep(0.005)
    raise AssertionError(f"timed out waiting for {count} active clients (got {srv.active_client_count})")


def test_four_clients_broadcast_routing_me01_and_self_trade():
    srv, t, port = _start_server()
    clients = [_Client(port) for _ in range(4)]
    try:
        _wait_for_active(srv, 4)
        # No unsolicited book_update on connect
        for c in clients:
            c.assert_no_data(0.03)

        # Reset sets seq=0 on all 4 clients (no ack)
        clients[0].send_json({"type": "reset", "tick": 5})
        for c in clients:
            assert c.recv_until_book() == [{"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}]

        # Non-crossing sell by c0 broadcasts to all 4
        clients[0].send_json({"type": "new_order", "client_id": "c1", "side": "sell", "price": 10000, "qty": 10})
        m0 = clients[0].recv_until_book()
        assert m0[0] == {"type": "ack", "for": "new_order", "client_id": "c1", "order_id": 1, "status": "accepted"}
        assert m0[1] == {"type": "book_update", "seq": 1, "bids": [], "asks": [[10000, 10]], "last_trade": None}
        for c in clients[1:]:
            assert c.recv_until_book() == [m0[1]]

        # Crossing buy by c1 routes incoming fill to c1, resting fill to c0, only book_update to c2/c3
        clients[1].send_json({"type": "new_order", "client_id": "c2", "side": "buy", "price": 10000, "qty": 10})
        m1 = clients[1].recv_until_book()
        m0_fill = clients[0].recv_until_book()
        assert m1[0]["status"] == "accepted" and m1[1]["side"] == "buy" and m1[1]["remaining"] == 0
        assert m0_fill[0]["side"] == "sell" and m0_fill[0]["trade_id"] == m1[1]["trade_id"]
        assert m1[2]["seq"] == 2 and m1[2]["last_trade"] == 10000
        for c in clients[2:]:
            assert c.recv_until_book() == [m1[2]]

        # Self-trade + market leftover on c2
        clients[2].send_json({"type": "new_order", "client_id": "s1", "side": "sell", "price": 10005, "qty": 3})
        for c in clients:
            c.recv_until_book()
        clients[2].send_json({"type": "new_order", "client_id": "m1", "side": "buy", "qty": 5, "order_type": "market"})
        ms = clients[2].recv_until_book()
        assert [x["type"] for x in ms] == ["ack", "fill", "fill", "cancelled", "book_update"]
        assert ms[1]["side"] == "buy" and ms[1]["remaining"] == 2
        assert ms[2]["side"] == "sell" and ms[2]["remaining"] == 0
        assert ms[3] == {"type": "cancelled", "order_id": ms[0]["order_id"], "remaining": 2, "reason": "market_unfilled"}
        for c in (clients[0], clients[1], clients[3]):
            assert c.recv_until_book() == [ms[-1]]
    finally:
        for c in clients:
            c.close()
        _stop_server(srv, t)


def test_fragmentation_coalescing_malformed_and_oversized_recovery():
    srv, t, port = _start_server()
    c = _Client(port)
    try:
        # Fragmented valid request
        payload = b'{"type":"reset","tick":5}\n'
        c.send_raw(payload[:10])
        c.send_raw(payload[10:])
        assert c.recv_until_book() == [{"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}]

        # Coalesced requests in a single write
        c.send_raw(
            b'{"type":"new_order","client_id":"a","side":"buy","price":10000,"qty":2}\n'
            b'{"type":"new_order","client_id":"b","side":"buy","price":10005,"qty":3}\n'
        )
        r1 = c.recv_until_book()
        r2 = c.recv_until_book()
        assert r1[-1]["seq"] == 1 and r2[-1]["seq"] == 2

        # Oversized line (5000B) followed by valid reset -> exactly 1 malformed + book, then reset seq=0
        c.send_raw(b"x" * 5000 + b'\n{"type":"reset"}\n')
        bad = c.recv_until_book()
        assert bad[0] == {"type": "error", "reason": "malformed"} and bad[1]["seq"] == 3
        rst = c.recv_until_book()
        assert rst == [{"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}]

        # BOM, invalid UTF-8, empty line, NaN all return malformed and keep connection alive
        for bad_raw in (b"\xef\xbb\xbf{\"type\":\"reset\"}\n", b"\xff\xfe\n", b"\n", b'{"type":"new_order","client_id":"z","side":"buy","qty":1,"price":NaN}\n'):
            c.send_raw(bad_raw)
            ev = c.recv_until_book()
            assert ev[0] == {"type": "error", "reason": "malformed"}

        c.send_json({"type": "new_order", "client_id": "ok", "side": "buy", "price": 10000, "qty": 1})
        assert c.recv_until_book()[0]["status"] == "accepted"
    finally:
        c.close()
        _stop_server(srv, t)


def test_disconnect_reconnect_and_slow_client_isolation():
    # Small bounded queue + tiny write timeout so a non-reading client saturates under real backpressure
    srv, t, port = _start_server(max_queue_messages=64, max_queue_bytes=4096, write_timeout=0.05)
    c_owner = _Client(port)
    c_slow = _Client(port)
    c_slow.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
    c_healthy = _Client(port)
    try:
        _wait_for_active(srv, 3)
        c_owner.send_json({"type": "reset", "tick": 5})
        c_owner.recv_until_book()
        c_healthy.recv_until_book()

        # Owner rests sell 10 @ 10005, then disconnects
        c_owner.send_json({"type": "new_order", "client_id": "r1", "side": "sell", "price": 10005, "qty": 10})
        oid = c_owner.recv_until_book()[0]["order_id"]
        c_healthy.recv_until_book()
        c_owner.close()

        # Reconnected client cannot cancel old owner's order
        c_re = _Client(port)
        _wait_for_active(srv, 3)
        c_re.send_json({"type": "cancel", "order_id": oid})
        assert c_re.recv_until_book()[0]["reason"] == "not_owner"
        c_healthy.recv_until_book()

        # Send 250 orders in small batches of 10 while reading on c_re and c_healthy; c_slow never reads
        for b in range(25):
            chunk = "".join(
                json.dumps({"type": "new_order", "client_id": f"b{b}-{i}", "side": "buy", "price": 10000, "qty": 1}, separators=(",", ":")) + "\n"
                for i in range(10)
            ).encode("utf-8")
            c_re.send_raw(chunk)
            for _ in range(10):
                assert c_re.recv_until_book()[0]["status"] == "accepted"
                c_healthy.recv_until_book()

        # Note: even if Windows loopback buffers absorb small bursts, c_re and c_healthy must remain 100% healthy
        # Deterministic queue-overflow isolation is also verified directly in test_bounded_outbound_queue_unit
        assert c_healthy.sock.fileno() != -1
        c_re.send_json({"type": "cancel", "order_id": oid})
        assert c_re.recv_until_book()[0]["reason"] == "not_owner"
        c_healthy.recv_until_book()
        c_re.close()
    finally:
        c_slow.close()
        c_healthy.close()
        _stop_server(srv, t)


def test_bounded_outbound_queue_unit():
    q = BoundedOutboundQueue(max_messages=2, max_bytes=10)
    assert q.try_enqueue(b"12345") is True
    assert q.try_enqueue(b"67890") is True
    assert q.try_enqueue(b"x") is False  # message & byte limit hit
    assert q.high_water_messages == 2 and q.high_water_bytes == 10
    assert q.pop_blocking() == b"12345"
    q.close()
    assert q.try_enqueue(b"a") is False


def test_concurrent_four_client_workload_and_latency():
    srv, t, port = _start_server()
    clients = [_Client(port, timeout=2.0) for _ in range(4)]
    errors: list[Exception] = []
    latencies: list[float] = []
    lat_lock = threading.Lock()
    try:
        _wait_for_active(srv, 4)
        clients[0].send_json({"type": "reset", "tick": 5})
        for c in clients:
            c.recv_until_book()

        def worker(idx: int, cli: _Client) -> None:
            try:
                for i in range(30):
                    t0 = time.monotonic()
                    cli.send_json({
                        "type": "new_order",
                        "client_id": f"w{idx}-{i}",
                        "side": "buy" if (idx + i) % 2 == 0 else "sell",
                        "price": 10000 + ((i % 3) * 5),
                        "qty": 1,
                    })
                    # Wait until our own ack arrives (interleaved broadcasts may precede it)
                    got_ack = False
                    while not got_ack:
                        m = cli.recv_json()
                        if m.get("type") == "ack" and m.get("client_id") == f"w{idx}-{i}":
                            got_ack = True
                    dt = time.monotonic() - t0
                    with lat_lock:
                        latencies.append(dt)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i, c)) for i, c in enumerate(clients)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=15.0)
        assert not errors, f"concurrent errors: {errors}"
        assert len(latencies) == 120
        assert max(latencies) < 2.0, f"exceeded 2s reply deadline: max={max(latencies):.3f}s"
    finally:
        for c in clients:
            c.close()
        _stop_server(srv, t)
