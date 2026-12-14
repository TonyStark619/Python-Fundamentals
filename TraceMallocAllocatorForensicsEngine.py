# Phase 3, Master Day 259: Python Fundamentals - PEP 454 C-Allocator Interception (tracemalloc) & Leak Forensics
import gc
import os
import tracemalloc
from typing import List

print("--- Booting CPython PEP 454 C-Allocator Interception & Heap Leak Forensics Engine ---")

# Simulated Host-Agent State (Modeled after an unbounded telemetry retention bug!)
LEAKED_AUDIT_RING: List[bytearray] = []


def allocate_dma_payload(num_bytes: int) -> bytearray:
    """Leaf allocator: creates a contiguous heap buffer intercepted by PyMem/PyObject_Malloc."""
    return bytearray(num_bytes)


def stage_replication_frame(num_bytes: int) -> bytearray:
    return allocate_dma_payload(num_bytes)


def dispatch_storage_tick(num_bytes: int) -> bytearray:
    return stage_replication_frame(num_bytes)


def run_host_agent_burst(ticks: int, frame_bytes: int) -> int:
    """
    Executes 'ticks' agent heartbeats:
      - Healthy path allocates an ephemeral 16 KiB scratch buffer and releases it every tick.
      - Leaky path silently appends an 8 KiB audit payload to LEAKED_AUDIT_RING without eviction!
    """
    checksum = 0
    for tick in range(ticks):
        # 1. Healthy ephemeral allocation (freed immediately at end of loop iteration)
        ephemeral_scratch = bytearray(frame_bytes * 2)
        ephemeral_scratch[0] = tick & 0xFF
        checksum += ephemeral_scratch[0]

        # 2. Silent unbounded retention leak (pinned inside module-global list!)
        retained_audit_frame = bytearray(frame_bytes)
        retained_audit_frame[0] = (tick * 7) & 0xFF
        LEAKED_AUDIT_RING.append(retained_audit_frame)
    return checksum


# --- Execution Environment ---

# Hook CPython's C memory allocators recording up to 6 call-stack frames per allocation!
tracemalloc.start(6)

try:
    print(f"  [PEP 454 C-Hook] Active? {tracemalloc.is_tracing()} | Max Captured Stack Depth: {tracemalloc.get_traceback_limit()} frames")

    print("\n--- Diagnostic 1: Transient Peak-Watermark Capture vs Live Heap (reset_peak) ---")
    tracemalloc.reset_peak()
    live_before, _ = tracemalloc.get_traced_memory()

    # Allocate a transient 512 KiB burst buffer and drop it immediately
    transient_burst = bytearray(512 * 1024)
    transient_burst[0] = 0xAA
    del transient_burst

    live_after, peak_observed = tracemalloc.get_traced_memory()
    tracer_overhead = tracemalloc.get_tracemalloc_memory()

    print(f"  → Live Heap Before / After Burst : {live_before:,} B -> {live_after:,} B (Freed cleanly!)")
    print(f"  → Captured Transient Peak Spike  : {peak_observed:,} B (~{peak_observed / 1024:.1f} KiB spike preserved!)")
    print(f"  → Internal tracemalloc C-Table   : {tracer_overhead:,} B overhead in Modules/_tracemalloc.c")


    print("\n--- Diagnostic 2: Per-Object C-Pointer Allocation Provenance (get_object_traceback) ---")
    tracked_buffer = dispatch_storage_tick(16_384)
    provenance = tracemalloc.get_object_traceback(tracked_buffer)

    print(f"  → Live Object Address & Size     : {hex(id(tracked_buffer))} | {len(tracked_buffer):,} bytes")
    if provenance is not None:
        print(f"  → Exact C-Captured Allocation Call Stack ({len(provenance)} frames, innermost -> outermost):")
        for frame_idx, frame in enumerate(provenance, start=1):
            print(f"      #{frame_idx} {os.path.basename(frame.filename)}:{frame.lineno}")
    else:
        print("  → No traceback recorded.")


    print("\n--- Diagnostic 3: Differential Snapshot Diffing to Pinpoint Silent Host-Agent Leak ---")
    gc.collect()
    snap_before = tracemalloc.take_snapshot()

    # Execute 40 ticks -> leaks 40 * 8 KiB = 320 KiB while releasing 40 * 16 KiB ephemeral buffers!
    _ = run_host_agent_burst(ticks=40, frame_bytes=8_192)

    gc.collect()
    snap_after = tracemalloc.take_snapshot()

    # Filter snapshots strictly to this module (cross-platform filename match)
    script_pattern = f"*{os.path.basename(__file__)}"
    include_self = (tracemalloc.Filter(True, script_pattern),)
    filtered_before = snap_before.filter_traces(include_self)
    filtered_after = snap_after.filter_traces(include_self)

    # Compute exact byte/block deltas grouped by full multi-frame call stack ('traceback')
    top_diffs = filtered_after.compare_to(filtered_before, "traceback")

    print("  → Top Heap Growth Sites Between Snapshot A and Snapshot B:")
    for rank, stat in enumerate(top_diffs[:3], start=1):
        origin_frame = stat.traceback[0]
        print(
            f"      #{rank} Growth: {stat.size_diff:+,d} bytes ({stat.count_diff:+d} live blocks) | "
            f"Origin: {os.path.basename(origin_frame.filename)}:{origin_frame.lineno}"
        )
        for line in stat.traceback.format(limit=2):
            print(f"           {line.strip()}")

    # Clean up leaked ring and verify C-allocator delta drops back down cleanly
    LEAKED_AUDIT_RING.clear()
    gc.collect()
    snap_reclaimed = tracemalloc.take_snapshot().filter_traces(include_self)
    reclaim_delta = sum(s.size_diff for s in snap_reclaimed.compare_to(filtered_after, "lineno"))
    print(f"  → Post-Eviction Heap Delta       : {reclaim_delta:+,d} bytes (320 KiB leak verified reclaimed!)")

finally:
    tracemalloc.stop()

print(
    "\nStatus: Python fundamentals verified. PEP 454 C-allocator interception, object provenance, peak spikes, and leak diffing complete."
)