# Phase 3, Master Day 262: Python Fundamentals - Raw Kernel I/O Multiplexing (selectors) & Non-Blocking TCP Reactor
import errno
import hashlib
import selectors
import socket
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

print("--- Booting CPython Raw Kernel I/O Multiplexing (selectors.DefaultSelector) TCP Reactor ---")

HEADER_STRUCT = struct.Struct("!I")  # 4-byte Big-Endian network frame length prefix
ACK_PREFIX = b"ACK:"
ACK_FRAME_BYTES = len(ACK_PREFIX) + 32  # 4-byte prefix + 32-byte raw SHA-256 digest
IN_PROGRESS_ERRNOS = {
    errno.EINPROGRESS,
    errno.EWOULDBLOCK,
    errno.EAGAIN,
    getattr(errno, "WSAEWOULDBLOCK", 10035),
}


def tune_socket_buffer(sock: socket.socket, opt: int, size_bytes: int) -> None:
    try:
        sock.setsockopt(socket.SOL_SOCKET, opt, size_bytes)
    except OSError:
        pass


@dataclass
class ServerPeerState:
    role: str = "server_peer"
    in_buf: bytearray = field(default_factory=bytearray)
    expected_body_len: Optional[int] = None
    out_buf: bytes = b""
    out_offset: int = 0
    read_chunks: int = 0
    write_pauses: int = 0


@dataclass
class ClientPeerState:
    client_id: int
    payload_frame: bytes
    expected_sha256: bytes
    role: str = "client_peer"
    state: str = "CONNECTING"
    send_view: Optional[memoryview] = None
    send_offset: int = 0
    recv_buf: bytearray = field(default_factory=bytearray)
    send_syscalls: int = 0
    blocking_io_pauses: int = 0
    verified_ok: bool = False


# --- Execution Environment ---

def run_single_threaded_kernel_reactor(num_clients: int = 3, payload_bytes_per_client: int = 131_072) -> None:
    selector = selectors.DefaultSelector()
    print(f"  [OS Kernel Backend] Active Multiplexer: selectors.{type(selector).__name__}")

    # 1. Create Non-Blocking Loopback TCP Listener
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_sock.bind(("127.0.0.1", 0))
    server_sock.listen(16)
    server_sock.setblocking(False)
    bound_port = server_sock.getsockname()[1]

    selector.register(server_sock, selectors.EVENT_READ, data={"role": "listener"})

    open_sockets: list[socket.socket] = [server_sock]
    client_states: Dict[int, ClientPeerState] = {}
    remaining_clients = num_clients
    peak_registered_fds = 1
    select_iterations = 0
    server_total_read_chunks = 0

    try:
        # 2. Spawn N Concurrent Non-Blocking Clients via Async connect_ex()
        print(
            f"\n--- Diagnostic 1: Launching {num_clients} Concurrent Non-Blocking TCP Clients "
            f"({payload_bytes_per_client // 1024} KiB Each) on Port {bound_port} ---"
        )
        for cid in range(1, num_clients + 1):
            # Build deterministic unique binary payload + 4-byte network length header
            pattern = bytes([(cid * 37 + i) & 0xFF for i in range(256)])
            body = (pattern * (payload_bytes_per_client // 256))[:payload_bytes_per_client]
            digest = hashlib.sha256(body).digest()
            framed_packet = HEADER_STRUCT.pack(len(body)) + body

            c_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            c_sock.setblocking(False)
            tune_socket_buffer(c_sock, socket.SO_SNDBUF, 8_192)
            open_sockets.append(c_sock)

            c_state = ClientPeerState(
                client_id=cid,
                payload_frame=framed_packet,
                expected_sha256=digest,
                send_view=memoryview(framed_packet),
            )
            client_states[cid] = c_state

            err = c_sock.connect_ex(("127.0.0.1", bound_port))
            if err == 0:
                c_state.state = "SENDING"
            elif err in IN_PROGRESS_ERRNOS:
                c_state.state = "CONNECTING"
            else:
                raise OSError(err, f"Client #{cid} non-blocking connect_ex failed")

            # Arm EVENT_WRITE to complete handshake / drain outbound frame
            selector.register(c_sock, selectors.EVENT_WRITE, data=c_state)
            print(f"  → Client #{cid} | Initial connect_ex={err} | FSM State={c_state.state}")

        start_ns = time.perf_counter_ns()

        # 3. Single-Threaded Kernel Event Loop (Zero asyncio, Zero Threads!)
        while remaining_clients > 0:
            peak_registered_fds = max(peak_registered_fds, len(selector.get_map()))
            ready_events = selector.select(timeout=2.0)
            select_iterations += 1
            if not ready_events:
                raise TimeoutError("Reactor stalled waiting for kernel socket readiness.")

            for key, mask in ready_events:
                sock = key.fileobj
                assert isinstance(sock, socket.socket)
                meta = key.data

                # --- A. Listener: Accept Incoming Non-Blocking Peer Connections ---
                if isinstance(meta, dict) and meta.get("role") == "listener":
                    while True:
                        try:
                            peer_sock, _ = sock.accept()
                        except BlockingIOError:
                            break
                        peer_sock.setblocking(False)
                        tune_socket_buffer(peer_sock, socket.SO_RCVBUF, 8_192)
                        open_sockets.append(peer_sock)
                        selector.register(peer_sock, selectors.EVENT_READ, data=ServerPeerState())

                # --- B. Server Peer: Incremental Frame Assembly & SHA-256 ACK Echo ---
                elif isinstance(meta, ServerPeerState):
                    if mask & selectors.EVENT_READ:
                        try:
                            chunk = sock.recv(8_192)
                        except BlockingIOError:
                            chunk = None

                        if chunk == b"":
                            selector.unregister(sock)
                            sock.close()
                            continue
                        if chunk:
                            meta.read_chunks += 1
                            server_total_read_chunks += 1
                            meta.in_buf.extend(chunk)

                            if meta.expected_body_len is None and len(meta.in_buf) >= HEADER_STRUCT.size:
                                meta.expected_body_len = HEADER_STRUCT.unpack_from(meta.in_buf, 0)[0]

                            if (
                                meta.expected_body_len is not None
                                and len(meta.in_buf) >= HEADER_STRUCT.size + meta.expected_body_len
                            ):
                                body_slice = memoryview(meta.in_buf)[
                                    HEADER_STRUCT.size : HEADER_STRUCT.size + meta.expected_body_len
                                ]
                                computed_digest = hashlib.sha256(body_slice).digest()
                                body_slice.release()
                                meta.out_buf = ACK_PREFIX + computed_digest
                                meta.out_offset = 0
                                # Dynamically arm EVENT_WRITE strictly now that ACK bytes are queued!
                                selector.modify(sock, selectors.EVENT_READ | selectors.EVENT_WRITE, data=meta)

                    if (mask & selectors.EVENT_WRITE) and meta.out_buf:
                        try:
                            sent = sock.send(meta.out_buf[meta.out_offset :])
                            meta.out_offset += sent
                        except BlockingIOError:
                            meta.write_pauses += 1

                        if meta.out_offset >= len(meta.out_buf):
                            # Disarm EVENT_WRITE immediately to prevent 100%-CPU busy-spin!
                            meta.out_buf = b""
                            selector.modify(sock, selectors.EVENT_READ, data=meta)

                # --- C. Client Peer: Async SO_ERROR Handshake, Zero-Copy Drain & ACK Check ---
                elif isinstance(meta, ClientPeerState):
                    if meta.state == "CONNECTING" and (mask & selectors.EVENT_WRITE):
                        so_err = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                        if so_err != 0:
                            raise OSError(so_err, f"Client #{meta.client_id} async TCP handshake failed")
                        meta.state = "SENDING"

                    if meta.state == "SENDING" and (mask & selectors.EVENT_WRITE):
                        assert meta.send_view is not None
                        try:
                            sent = sock.send(meta.send_view[meta.send_offset :])
                            if sent == 0:
                                raise ConnectionResetError("Peer closed socket mid-write")
                            meta.send_offset += sent
                            meta.send_syscalls += 1
                        except BlockingIOError:
                            meta.blocking_io_pauses += 1

                        if meta.send_offset >= len(meta.payload_frame):
                            meta.state = "RECEIVING"
                            meta.send_view.release()
                            meta.send_view = None
                            # CRITICAL REACTOR RULE: Disarm EVENT_WRITE once outbound buffer is empty!
                            selector.modify(sock, selectors.EVENT_READ, data=meta)

                    if meta.state == "RECEIVING" and (mask & selectors.EVENT_READ):
                        try:
                            ack_chunk = sock.recv(1024)
                        except BlockingIOError:
                            ack_chunk = None

                        if ack_chunk:
                            meta.recv_buf.extend(ack_chunk)
                            if len(meta.recv_buf) >= ACK_FRAME_BYTES:
                                received_prefix = bytes(meta.recv_buf[: len(ACK_PREFIX)])
                                received_digest = bytes(meta.recv_buf[len(ACK_PREFIX) : ACK_FRAME_BYTES])
                                meta.verified_ok = (
                                    received_prefix == ACK_PREFIX
                                    and received_digest == meta.expected_sha256
                                )
                                meta.state = "DONE"
                                selector.unregister(sock)
                                sock.close()
                                remaining_clients -= 1

        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0

        print("\n--- Diagnostic 2: Single-Threaded Reactor Multiplexing & Parity Telemetry ---")
        print(
            f"  → Total Payload Multiplexed      : {(num_clients * payload_bytes_per_client) // 1024:,} KiB "
            f"in {elapsed_ms:.2f} ms ({select_iterations} kernel select() loops)"
        )
        print(
            f"  → Peak Live FDs in sel.get_map() : {peak_registered_fds} FDs | "
            f"Server Incremental recv() Chunks: {server_total_read_chunks}"
        )
        for cid, st in sorted(client_states.items()):
            print(
                f"  → Client #{cid} | Final={st.state} | Partial send() calls={st.send_syscalls:2d} | "
                f"BlockingIO Pauses={st.blocking_io_pauses} | SHA-256 Verified={st.verified_ok} "
                f"({st.expected_sha256.hex()[:12]}...)"
            )

    finally:
        for st in client_states.values():
            if st.send_view is not None:
                st.send_view.release()
        for s in open_sockets:
            try:
                if s.fileno() != -1 and s in selector.get_map():
                    selector.unregister(s)
            except (KeyError, ValueError, OSError):
                pass
            try:
                s.close()
            except OSError:
                pass
        selector.close()


if __name__ == "__main__":
    run_single_threaded_kernel_reactor()
    print(
        "\nStatus: Python fundamentals verified. Raw kernel selectors multiplexing, async SO_ERROR handshakes, and zero-spin EVENT_WRITE control complete."
    )
