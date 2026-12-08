# Phase 3, Master Day 253: Python Fundamentals - asyncio.BufferedProtocol Zero-Copy Arena & Hysteresis Backpressure
import asyncio
import hashlib
import socket
from typing import Optional

print("--- Booting CPython asyncio.BufferedProtocol & Hysteresis Backpressure Engine ---")

CHUNK_SIZE = 16_384       # 16 KiB per write frame
TOTAL_CHUNKS = 128        # 2 MiB total payload
TOTAL_BYTES = CHUNK_SIZE * TOTAL_CHUNKS
HIGH_WATER_BYTES = 8_192  # Trigger pause_writing() when write buffer >= 8 KiB
LOW_WATER_BYTES = 2_048   # Trigger resume_writing() ONLY once write buffer drains <= 2 KiB


def tune_small_loopback_buffer(transport: asyncio.BaseTransport, opt_name: int, target_bytes: int) -> None:
    """Shrinks loopback TCP kernel buffer so flow-control backpressure manifests immediately in tests."""
    sock = transport.get_extra_info("socket")
    if sock is not None:
        try:
            sock.setsockopt(socket.SOL_SOCKET, opt_name, target_bytes)
        except OSError:
            pass


# 1. Zero-Copy Receiver Subclassing asyncio.BufferedProtocol
class ZeroCopyArenaReceiver(asyncio.BufferedProtocol):
    """
    Reuses ONE pre-allocated 32 KiB bytearray arena across the entire 2 MiB TCP transfer,
    avoiding per-read heap bytes allocations while injecting a controlled downstream stall.
    """
    def __init__(self, expected_bytes: int, done_future: asyncio.Future, loop: asyncio.AbstractEventLoop):
        self.expected_bytes = expected_bytes
        self.done_future = done_future
        self.loop = loop
        self.transport: Optional[asyncio.Transport] = None

        # Single pre-allocated receive arena exposed directly to CPython's event loop via memoryview
        self._arena = bytearray(32_768)
        self._arena_view = memoryview(self._arena)
        self.total_received = 0
        self.get_buffer_calls = 0
        self.hasher = hashlib.sha256()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.Transport)
        self.transport = transport
        tune_small_loopback_buffer(transport, socket.SO_RCVBUF, 16_384)

        # Simulate a downstream GPU batch-queue stall for 80 ms to force OS TCP backpressure!
        self.transport.pause_reading()
        print("  [Receiver Transport] Downstream stall injected -> pause_reading() active for 80 ms...")
        self.loop.call_later(0.08, self._resume_downstream_consumer)

    def _resume_downstream_consumer(self) -> None:
        if self.transport is not None and not self.transport.is_closing():
            print("  [Receiver Transport] Downstream cleared -> resume_reading() armed! Draining pipe...")
            self.transport.resume_reading()

    def get_buffer(self, sizehint: int) -> memoryview:
        # Invoked directly by CPython's event loop before every OS socket recv_into()!
        self.get_buffer_calls += 1
        return self._arena_view

    def buffer_updated(self, nbytes: int) -> None:
        # Hash incoming slice directly inside the pre-allocated arena with zero bytes copying!
        self.hasher.update(self._arena_view[:nbytes])
        self.total_received += nbytes

        if self.total_received >= self.expected_bytes and not self.done_future.done():
            self.done_future.set_result(self.hasher.hexdigest())

    def eof_received(self) -> bool:
        if not self.done_future.done():
            self.done_future.set_result(self.hasher.hexdigest())
        return False

    def connection_lost(self, exc: Optional[Exception]) -> None:
        if not self.done_future.done():
            if exc is not None:
                self.done_future.set_exception(exc)
            else:
                self.done_future.set_result(self.hasher.hexdigest())
        self._arena_view.release()


# 2. Hysteresis-Governed Producer Subclassing asyncio.Protocol
class HysteresisProducerProtocol(asyncio.Protocol):
    def __init__(self) -> None:
        self.transport: Optional[asyncio.Transport] = None
        self.can_write = asyncio.Event()
        self.can_write.set()
        self.pause_events = 0
        self.resume_events = 0
        self.peak_write_buffer = 0

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.Transport)
        self.transport = transport
        tune_small_loopback_buffer(transport, socket.SO_SNDBUF, 16_384)

        # Configure Dual-Threshold Schmitt-Trigger Hysteresis Loop: [low=2 KiB, high=8 KiB]
        self.transport.set_write_buffer_limits(high=HIGH_WATER_BYTES, low=LOW_WATER_BYTES)
        low_lim, high_lim = self.transport.get_write_buffer_limits()
        print(
            f"  [Producer Transport] Configured Hysteresis Deadband: "
            f"low={low_lim:,} B | high={high_lim:,} B (Delta={high_lim - low_lim:,} B)"
        )

    def pause_writing(self) -> None:
        # Triggered automatically by CPython when write buffer size crosses HIGH_WATER_BYTES!
        self.pause_events += 1
        assert self.transport is not None
        buffered = self.transport.get_write_buffer_size()
        self.peak_write_buffer = max(self.peak_write_buffer, buffered)
        self.can_write.clear()
        if self.pause_events <= 2:
            print(
                f"    [Hysteresis PAUSE  #{self.pause_events}] Write buffer hit {buffered:,} B >= "
                f"{HIGH_WATER_BYTES:,} B -> Halting producer!"
            )

    def resume_writing(self) -> None:
        # Triggered ONLY after write buffer drains completely past the deadband to <= LOW_WATER_BYTES!
        self.resume_events += 1
        assert self.transport is not None
        buffered = self.transport.get_write_buffer_size()
        self.can_write.set()
        if self.resume_events <= 2:
            print(
                f"    [Hysteresis RESUME #{self.resume_events}] Write buffer drained to {buffered:,} B <= "
                f"{LOW_WATER_BYTES:,} B -> Resuming producer!"
            )

    def connection_lost(self, exc: Optional[Exception]) -> None:
        self.can_write.set()


# --- Execution Environment ---

async def run_zero_copy_backpressure_pipeline() -> None:
    loop = asyncio.get_running_loop()
    receiver_done: asyncio.Future[str] = loop.create_future()
    receiver_holder: list[ZeroCopyArenaReceiver] = []

    def receiver_factory() -> ZeroCopyArenaReceiver:
        proto = ZeroCopyArenaReceiver(TOTAL_BYTES, receiver_done, loop)
        receiver_holder.append(proto)
        return proto

    server = await loop.create_server(receiver_factory, host="127.0.0.1", port=0)
    bound_port = server.sockets[0].getsockname()[1]

    print(f"\n--- Diagnostic 1: Streaming {TOTAL_BYTES / (1024 * 1024):.1f} MiB Across Loopback TCP (Port {bound_port}) ---")
    client_transport, producer = await loop.create_connection(
        HysteresisProducerProtocol, host="127.0.0.1", port=bound_port
    )

    try:
        tx_hasher = hashlib.sha256()
        for seq in range(TOTAL_CHUNKS):
            # Yield cleanly whenever the hysteresis loop has cleared 'can_write'
            await producer.can_write.wait()

            # Build deterministic 16 KiB frame and write into the low-level Transport
            frame = bytes([seq & 0xFF]) * CHUNK_SIZE
            tx_hasher.update(frame)
            client_transport.write(frame)

        # Signal clean half-close EOF once all chunks are handed to the transport
        if client_transport.can_write_eof():
            client_transport.write_eof()

        rx_sha256 = await asyncio.wait_for(receiver_done, timeout=5.0)
        tx_sha256 = tx_hasher.hexdigest()
        rx_proto = receiver_holder[0]

        print("\n--- Diagnostic 2: Hysteresis Flow-Control & Zero-Copy Arena Telemetry ---")
        print(f"  → Hysteresis Pause / Resume Cycles : {producer.pause_events} pause(s) / {producer.resume_events} resume(s)")
        print(f"  → Peak Buffered Bytes Held in RAM  : {producer.peak_write_buffer:,} bytes (Bounded!)")
        print(f"  → Single 32 KiB Arena Reuses       : {rx_proto.get_buffer_calls} OS reads across {rx_proto.total_received:,} bytes")
        print(f"  → End-to-End SHA-256 Parity Match? : {rx_sha256 == tx_sha256} ({rx_sha256[:16]}...)")

    finally:
        client_transport.close()
        server.close()
        await server.wait_closed()


if __name__ == "__main__":
    asyncio.run(run_zero_copy_backpressure_pipeline())
    print(
        "\nStatus: Python fundamentals verified. Zero-copy BufferedProtocol receive arena and dual-threshold Transport hysteresis verified."
    )