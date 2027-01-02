"""Production Contract 2 v1.0 multi-client TCP/JSON Exchange Server.

Authoritative specification: Singularity Contract 2 Spec v1.0.

CLI contract (from horizon.yaml):
    python exchange/main.py --port PORT [--host 0.0.0.0]

Architecture:
- Reuses ``exchange.contract2_protocol.LineFramer`` and
  ``exchange.contract2_adapter.Contract2Adapter`` (wrapping the unmodified
  Week 1 ``exchange.order_book.OrderBook``).
- Single serialized ``_state_lock`` guards ONLY fast in-memory state
  transitions and non-blocking enqueueing into bounded per-client outbound
  queues. Blocking socket I/O NEVER runs under ``_state_lock``.
- Each client has a dedicated reader thread and writer thread. Slow or
  non-reading clients that saturate their bounded outbound queue are safely
  disconnected without stalling the matching engine or healthy clients.
- Disconnecting a client leaves its resting orders active until ``reset``.
"""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path
import socket
import sys
import threading

# Support direct script execution: `python exchange/main.py --port PORT`
if __package__ in (None, ""):
    _ROOT = str(Path(__file__).resolve().parents[1])
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)

from exchange.contract2_adapter import Contract2Adapter, OutboundEvent
from exchange.contract2_protocol import LineFramer, MAX_LINE_BYTES, encode_message


DEFAULT_HOST = "0.0.0.0"
DEFAULT_MAX_QUEUE_MESSAGES = 1024
DEFAULT_MAX_QUEUE_BYTES = 1024 * 1024  # 1 MiB per client
DEFAULT_WRITE_TIMEOUT = 1.0  # seconds (stays well inside 2s reply deadline)
DEFAULT_READ_CHUNK = 4096


class BoundedOutboundQueue:
    """Thread-safe, non-blocking-enqueue outbound byte-frame queue per client."""

    def __init__(self, max_messages: int, max_bytes: int) -> None:
        self._max_messages = max_messages
        self._max_bytes = max_bytes
        self._cond = threading.Condition()
        self._items: deque[bytes] = deque()
        self._bytes = 0
        self._closed = False
        self.high_water_messages = 0
        self.high_water_bytes = 0

    def try_enqueue(self, data: bytes) -> bool:
        """Enqueue without blocking. Returns False if closed or capacity exceeded."""
        size = len(data)
        with self._cond:
            if self._closed:
                return False
            if len(self._items) >= self._max_messages or self._bytes + size > self._max_bytes:
                return False
            self._items.append(data)
            self._bytes += size
            if len(self._items) > self.high_water_messages:
                self.high_water_messages = len(self._items)
            if self._bytes > self.high_water_bytes:
                self.high_water_bytes = self._bytes
            self._cond.notify()
            return True

    def pop_blocking(self) -> bytes | None:
        """Pop the next frame, or return None once closed and drained."""
        with self._cond:
            while not self._items and not self._closed:
                self._cond.wait()
            if not self._items:
                return None
            data = self._items.popleft()
            self._bytes -= len(data)
            return data

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._items.clear()
            self._bytes = 0
            self._cond.notify_all()


class _ClientState:
    def __init__(self, conn_id: int, sock: socket.socket, max_messages: int, max_bytes: int) -> None:
        self.conn_id = conn_id
        self.sock = sock
        self.queue = BoundedOutboundQueue(max_messages=max_messages, max_bytes=max_bytes)
        self.closed = False
        self.writer_thread: threading.Thread | None = None
        self.reader_thread: threading.Thread | None = None


class Contract2Server:
    """Multi-client line-delimited JSON TCP server for Contract 2 v1.0."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = 0,
        *,
        tick: int = 1,
        max_queue_messages: int = DEFAULT_MAX_QUEUE_MESSAGES,
        max_queue_bytes: int = DEFAULT_MAX_QUEUE_BYTES,
        write_timeout: float = DEFAULT_WRITE_TIMEOUT,
    ) -> None:
        self.host = host
        self.port = port
        self._max_queue_messages = max_queue_messages
        self._max_queue_bytes = max_queue_bytes
        self._write_timeout = write_timeout
        self._adapter = Contract2Adapter(tick=tick)
        self._state_lock = threading.Lock()
        self._clients: dict[int, _ClientState] = {}
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self.bound_port: int = port
        self.unexpected_disconnects = 0

    @property
    def active_client_count(self) -> int:
        with self._state_lock:
            return len(self._clients)

    def start(self) -> int:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(64)
        srv.settimeout(0.25)
        self._sock = srv
        self.bound_port = srv.getsockname()[1]
        return self.bound_port

    def serve_forever(self) -> None:
        if self._sock is None:
            self.start()
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(self._write_timeout)
            with self._state_lock:
                if self._stop_event.is_set():
                    conn.close()
                    break
                conn_id = self._adapter.register_connection()
                client = _ClientState(conn_id, conn, self._max_queue_messages, self._max_queue_bytes)
                self._clients[conn_id] = client
            wt = threading.Thread(target=self._writer_loop, args=(client,), name=f"c2-w-{conn_id}", daemon=True)
            rt = threading.Thread(target=self._reader_loop, args=(client,), name=f"c2-r-{conn_id}", daemon=True)
            client.writer_thread = wt
            client.reader_thread = rt
            wt.start()
            rt.start()

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        with self._state_lock:
            clients = list(self._clients.values())
            self._clients.clear()
            for c in clients:
                c.closed = True
                self._adapter.disconnect_connection(c.conn_id)
                c.queue.close()
                try:
                    c.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    c.sock.close()
                except OSError:
                    pass
        for c in clients:
            if c.reader_thread is not None:
                c.reader_thread.join(timeout=2.0)
            if c.writer_thread is not None:
                c.writer_thread.join(timeout=2.0)

    def _drop_client_locked(self, conn_id: int, *, unexpected: bool = False) -> _ClientState | None:
        client = self._clients.pop(conn_id, None)
        if client is None:
            return None
        client.closed = True
        self._adapter.disconnect_connection(conn_id)
        client.queue.close()
        if unexpected:
            self.unexpected_disconnects += 1
        return client

    @staticmethod
    def _close_socket_safe(sock: socket.socket) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _dispatch_events_locked(self, events: tuple[OutboundEvent, ...]) -> list[_ClientState]:
        """Non-blockingly enqueue all events in exact order while holding _state_lock."""
        to_close: list[_ClientState] = []
        for ev in events:
            encoded = encode_message(ev.payload)
            if ev.target_conn is None:
                for cid in list(self._clients.keys()):
                    cl = self._clients.get(cid)
                    if cl is not None and not cl.queue.try_enqueue(encoded):
                        dropped = self._drop_client_locked(cid, unexpected=True)
                        if dropped is not None:
                            to_close.append(dropped)
            else:
                cl = self._clients.get(ev.target_conn)
                if cl is not None and not cl.queue.try_enqueue(encoded):
                    dropped = self._drop_client_locked(ev.target_conn, unexpected=True)
                    if dropped is not None:
                        to_close.append(dropped)
        return to_close

    def _reader_loop(self, client: _ClientState) -> None:
        framer = LineFramer(max_line_bytes=MAX_LINE_BYTES)
        try:
            while not self._stop_event.is_set() and not client.closed:
                try:
                    chunk = client.sock.recv(DEFAULT_READ_CHUNK)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                frames = framer.feed(chunk)
                for frame in frames:
                    with self._state_lock:
                        if client.closed or client.conn_id not in self._clients:
                            return
                        events = self._adapter.handle_frame(client.conn_id, frame)
                        dropped = self._dispatch_events_locked(events)
                    # Close saturated/slow clients OUTSIDE _state_lock
                    for dc in dropped:
                        self._close_socket_safe(dc.sock)
        finally:
            with self._state_lock:
                dropped_self = self._drop_client_locked(client.conn_id)
            if dropped_self is not None:
                self._close_socket_safe(dropped_self.sock)

    def _writer_loop(self, client: _ClientState) -> None:
        try:
            while True:
                data = client.queue.pop_blocking()
                if data is None:
                    return
                try:
                    client.sock.sendall(data)
                except OSError:
                    with self._state_lock:
                        dropped = self._drop_client_locked(client.conn_id, unexpected=True)
                    if dropped is not None:
                        self._close_socket_safe(dropped.sock)
                    return
        finally:
            with self._state_lock:
                dropped_self = self._drop_client_locked(client.conn_id)
            if dropped_self is not None:
                self._close_socket_safe(dropped_self.sock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Singularity Contract 2 v1.0 TCP/JSON Exchange Server.")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind address (default: {DEFAULT_HOST})")
    parser.add_argument("--port", required=True, type=int, help="TCP port to listen on")
    args = parser.parse_args(argv)

    server = Contract2Server(host=args.host, port=args.port)
    server.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
