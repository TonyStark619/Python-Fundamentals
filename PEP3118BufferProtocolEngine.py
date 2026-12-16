# Phase 3, Master Day 261: Python Fundamentals - PEP 3118 Multi-Dimensional Buffer Protocol & ob_exports Locks
import array
import struct
from typing import List

print("--- Booting CPython PEP 3118 Multi-Dimensional Buffer Protocol & Strides Engine ---")

assert struct.calcsize("f") == struct.calcsize("I") == 4, "Requires 32-bit float and uint32 ABI."


def describe_buffer(label: str, view: memoryview) -> None:
    print(
        f"  → {label:<26} | fmt={view.format!r} | itemsize={view.itemsize}B | "
        f"ndim={view.ndim} | shape={str(view.shape):<8} | strides={str(view.strides):<8} | "
        f"c_contig={view.c_contiguous} | ro={view.readonly}"
    )


# --- Execution Environment ---

# Allocate a single contiguous 48-byte C float32 buffer on the heap (12 elements x 4 bytes)
backing_array = array.array("f", [float(i) for i in range(12)])
raw_c_address, elem_count = backing_array.buffer_info()
print(f"  [C-Heap Allocation] array('f') of {elem_count} elements ({elem_count * 4} bytes) at {hex(raw_c_address)}")

mv_1d = memoryview(backing_array)
mv_2d = mv_1d.cast("f", shape=(3, 4))  # Zero-copy 2D tensor view: row stride = 4 * 4B = 16B!
mv_u32 = mv_1d.cast("I")               # Zero-copy uint32 bit-punning overlay over the SAME 48 bytes!
mv_ro = mv_1d.toreadonly()             # Zero-copy read-only guardrail view!
mv_strided = mv_1d[::2]                # Zero-copy non-contiguous strided slice (stride = 8B)!

try:
    print("\n--- Diagnostic 1: Inspecting Py_buffer Metadata Across Zero-Copy Views ---")
    describe_buffer("1D Base View (mv_1d)", mv_1d)
    describe_buffer("2D Cast Matrix (3x4)", mv_2d)
    describe_buffer("Uint32 Bit Overlay", mv_u32)
    describe_buffer("Read-Only View", mv_ro)
    describe_buffer("Strided Slice [::2]", mv_strided)

    print("\n--- Diagnostic 2: Zero-Copy 2D Mutation & IEEE-754 Bit-Level Type-Punning ---")
    # Mutate Matrix[row=1, col=2] (linear offset 1*4 + 2 = 6) directly in C memory!
    mv_2d[1, 2] = 42.5
    raw_ieee_bits = mv_u32[6]
    print(f"  → After mv_2d[1, 2] = 42.5   : backing_array[6] = {backing_array[6]} (Zero-copy write verified!)")
    print(f"  → Raw IEEE-754 Float32 Hex   : 0x{raw_ieee_bits:08X} (Expected 0x422A0000 for +42.5)")

    # Flip bit 31 (IEEE-754 Sign Bit) through the uint32 view -> float32 negates instantly in RAM!
    mv_u32[6] ^= 0x80000000
    print(f"  → After Sign-Bit XOR in u32  : mv_2d[1, 2] = {mv_2d[1, 2]} | mv_ro[6] = {mv_ro[6]} (Live coherency!)")
    print(f"  → 2D Materialized Snapshot   : {mv_2d.tolist()}")

    print("\n--- Diagnostic 3: Read-Only Guardrail & Non-Contiguous Stride Rejection ---")
    try:
        mv_ro[0] = 999.0
    except TypeError as exc:
        print(f"  → [Read-Only Guard Fired]    : {exc}")

    try:
        # C-contiguous invariant: reshaping/casting strided non-contiguous memory is forbidden!
        _ = mv_strided.cast("B")
    except TypeError as exc:
        print(f"  → [Contiguity Guard Fired]   : {exc}")

    print("\n--- Diagnostic 4: C-Level ob_exports Resize Lock (BufferError) & Deterministic Release ---")
    # Even if we release mv_1d FIRST, derived views (mv_2d, mv_u32, mv_ro, mv_strided) STILL hold ob_exports > 0!
    mv_1d.release()
    try:
        backing_array.append(12.0)
    except BufferError as exc:
        print(f"  → [ob_exports Lock Active]   : After releasing mv_1d alone, resize still blocked -> {exc}")

    # Release every remaining derived view deterministically -> drops ob_exports to 0!
    remaining_views: List[memoryview] = [mv_2d, mv_u32, mv_ro, mv_strided]
    for v in remaining_views:
        v.release()

    # Verify post-release safety trap on released memoryview
    try:
        _ = mv_2d[0, 0]
    except ValueError as exc:
        print(f"  → [Post-Release Trap Fired]  : {exc}")

    # Now ob_exports == 0 -> C realloc() resize succeeds cleanly!
    backing_array.append(12.0)
    new_addr, new_len = backing_array.buffer_info()
    print(
        f"  → [ob_exports == 0 Unlocked] : backing_array.append(12.0) succeeded! "
        f"New Length={new_len}, Last Elem={backing_array[-1]}, Addr={hex(new_addr)}"
    )

finally:
    for v in (mv_1d, mv_2d, mv_u32, mv_ro, mv_strided):
        if not v.released:
            v.release()

print(
    "\nStatus: Python fundamentals verified. PEP 3118 multi-D cast strides, zero-copy bit-punning, and ob_exports BufferError locks mastered."
)
