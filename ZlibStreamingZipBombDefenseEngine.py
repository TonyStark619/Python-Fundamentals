# Phase 3, Master Day 251: Python Fundamentals - zlib zdict Pre-Warming, Zip-Bomb Defense & Stream Framing
import zlib

print("--- Booting CPython C-Level zlib Streaming & Zip-Bomb Defense Engine ---")

# Pre-shared domain dictionary representing recurring JSON schema keys and cluster prefixes
DOMAIN_SCHEMA_DICT = (
    b'{"cluster_region":"IND_BLR_01","node_id":"NODE_","firmware":"v2.4.1",'
    b'"gpu_temp_c":,"hbm_util_pct":,"status":"NOMINAL","epoch":}'
)

SMALL_TELEMETRY_PACKET = (
    b'{"cluster_region":"IND_BLR_01","node_id":"NODE_409","firmware":"v2.4.1",'
    b'"gpu_temp_c":61.4,"hbm_util_pct":84.2,"status":"NOMINAL","epoch":251}'
)


def compress_with_zdict(payload: bytes, shared_dict: bytes) -> bytes:
    comp = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=15, zdict=shared_dict)
    return comp.compress(payload) + comp.flush()


def decompress_with_zdict(compressed: bytes, shared_dict: bytes) -> bytes:
    decomp = zlib.decompressobj(wbits=15, zdict=shared_dict)
    return decomp.decompress(compressed) + decomp.flush()


def safe_bounded_decompress(
    untrusted_bytes: bytes,
    max_total_output_bytes: int,
    slice_cap: int = 4096,
) -> bytes:
    """
    Defends against Zip-Bomb OOM attacks by enforcing a strict C-level 'max_length'
    window per call and draining 'decomp.unconsumed_tail' under a hard output quota.
    """
    decomp = zlib.decompressobj(wbits=15)
    chunks = []
    total_expanded = 0
    pending = untrusted_bytes

    while pending:
        # C-level guarantee: zlib will NEVER allocate more than 'slice_cap' bytes in one call!
        out_slice = decomp.decompress(pending, max_length=slice_cap)
        total_expanded += len(out_slice)

        if total_expanded > max_total_output_bytes:
            raise MemoryError(
                f"ZIP-BOMB QUOTA BREACH: Expanded output exceeded {max_total_output_bytes:,} bytes "
                f"with {len(decomp.unconsumed_tail)} compressed bytes still buffered in unconsumed_tail!"
            )

        chunks.append(out_slice)
        pending = decomp.unconsumed_tail

    tail_flush = decomp.flush()
    if total_expanded + len(tail_flush) > max_total_output_bytes:
        raise MemoryError("ZIP-BOMB QUOTA BREACH during final stream flush!")
    chunks.append(tail_flush)
    return b"".join(chunks)


# --- Execution Environment ---

print("\n--- Diagnostic 1: Cold zlib.compress() vs Pre-Warmed zdict Micro-Packet Compression ---")
cold_compressed = zlib.compress(SMALL_TELEMETRY_PACKET, level=9)
zdict_compressed = compress_with_zdict(SMALL_TELEMETRY_PACKET, DOMAIN_SCHEMA_DICT)
recovered_packet = decompress_with_zdict(zdict_compressed, DOMAIN_SCHEMA_DICT)

print(f"  → Raw Micro-Packet Size         : {len(SMALL_TELEMETRY_PACKET)} bytes")
print(f"  → Cold zlib.compress() Output   : {len(cold_compressed)} bytes")
print(
    f"  → Pre-Warmed zdict Output       : {len(zdict_compressed)} bytes "
    f"({(1.0 - len(zdict_compressed) / len(cold_compressed)) * 100:.1f}% smaller than cold zlib!)"
)
print(f"  → Bit-Exact Roundtrip Verified? : {recovered_packet == SMALL_TELEMETRY_PACKET}")


print("\n--- Diagnostic 2: Bounded max_length & unconsumed_tail Zip-Bomb OOM Defense ---")
# Craft a miniature 256 KB zero-bomb (~270 bytes compressed -> ~970x expansion ratio!)
raw_zero_payload = b"\x00" * 262_144
mini_zip_bomb = zlib.compress(raw_zero_payload, level=9)
print(
    f"  → Crafted Mini Zip-Bomb         : {len(mini_zip_bomb)} bytes on wire -> "
    f"expands to {len(raw_zero_payload):,} bytes ({len(raw_zero_payload) / len(mini_zip_bomb):.0f}x ratio!)"
)

try:
    # Enforce a hard 16 KiB expansion ceiling using 4 KiB C-level max_length slices
    _ = safe_bounded_decompress(mini_zip_bomb, max_total_output_bytes=16_384, slice_cap=4096)
except MemoryError as exc:
    print(f"  → [Zip-Bomb Trap Fired]         : {exc}")


print("\n--- Diagnostic 3: Exact Frame Demarcation via decomp.eof & decomp.unused_data ---")
trailing_metadata = b"TRAILER::SHA256=9A4E7C::NEXT_FRAME_READY"
concatenated_wire = cold_compressed + trailing_metadata

stream_decomp = zlib.decompressobj(wbits=15)
decoded_body = stream_decomp.decompress(concatenated_wire)
print(f"  → End-of-Stream Flag (eof)      : {stream_decomp.eof}")
print(f"  → Body Matches Original Packet? : {decoded_body == SMALL_TELEMETRY_PACKET}")
print(f"  → Isolated Trailing unused_data : {stream_decomp.unused_data!r}")


print("\n--- Diagnostic 4: Persistent Stateful Z_SYNC_FLUSH Streaming (Warm LZ77 Window) ---")
tx_stream = zlib.compressobj(level=9, wbits=15)
rx_stream = zlib.decompressobj(wbits=15)

frame_1 = tx_stream.compress(SMALL_TELEMETRY_PACKET) + tx_stream.flush(zlib.Z_SYNC_FLUSH)
frame_2 = tx_stream.compress(SMALL_TELEMETRY_PACKET.replace(b"409", b"410")) + tx_stream.flush(zlib.Z_SYNC_FLUSH)

rx_1 = rx_stream.decompress(frame_1)
rx_2 = rx_stream.decompress(frame_2)

print(
    f"  → Frame 1 Wire Size (Cold)      : {len(frame_1)} bytes | Frame 2 Wire Size (Warm Window): {len(frame_2)} bytes!"
)
print(f"  → Stateful Stream Decode Exact? : {rx_1 == SMALL_TELEMETRY_PACKET and b'NODE_410' in rx_2}")

print(
    "\nStatus: Python fundamentals verified. Pre-warmed zdict compression, Zip-Bomb OOM defense, and unused_data framing mastered."
)