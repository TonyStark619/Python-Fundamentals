# Phase 3, Master Day 265: Python Fundamentals - OS Virtual Memory mmap, Copy-on-Write Isolation & Unmap Locks
import mmap
import os
import struct
import tempfile

print("--- Booting CPython OS Virtual Memory (mmap) CoW, Sub-Window & Unmap-Lock Engine ---")

PAGE_SIZE = mmap.PAGESIZE
ALLOC_GRAN = mmap.ALLOCATIONGRANULARITY
SHARD_BYTES = ALLOC_GRAN * 2  # Guaranteed exact multiple of OS allocation granularity on Windows & POSIX!
MARKER_OFFSET = ALLOC_GRAN + 4_096
MARKER_SIGNATURE = b"OPTO_ML_12NM_WEIGHT_HDR_V265"
INITIAL_HEADER = b"SHARD_INIT_HDR_0"


def read_disk_prefix(file_path: str, num_bytes: int = 16) -> bytes:
    with open(file_path, "rb") as disk_fh:
        return disk_fh.read(num_bytes)


# --- Execution Environment ---

print(f"  [OS Virtual Memory Geometry] PAGESIZE={PAGE_SIZE:,} B | ALLOCATIONGRANULARITY={ALLOC_GRAN:,} B")

with tempfile.TemporaryDirectory(prefix="mmap_vm_lab_") as workspace:
    shard_path = os.path.join(workspace, "model_weights_shard.bin")

    # Seed a 2 * ALLOC_GRAN binary shard on disk with an initial header and embedded second-window marker
    seed_data = bytearray(SHARD_BYTES)
    seed_data[0 : len(INITIAL_HEADER)] = INITIAL_HEADER
    seed_data[MARKER_OFFSET : MARKER_OFFSET + len(MARKER_SIGNATURE)] = MARKER_SIGNATURE
    with open(shard_path, "wb") as init_fh:
        init_fh.write(seed_data)

    print(f"  [Backing File Created]       {os.path.basename(shard_path)} ({SHARD_BYTES:,} bytes)")

    # --- Diagnostic 1: Read-Only Full Mapping, Zero-Copy mm.find() & Page-Aligned Sub-Window ---
    print("\n--- Diagnostic 1: Read-Only Kernel Page Scan (mm.find) & Granularity-Aligned Sub-Window ---")
    with open(shard_path, "rb") as ro_fh:
        mm_ro = mmap.mmap(ro_fh.fileno(), length=0, access=mmap.ACCESS_READ)
        try:
            found_at = mm_ro.find(MARKER_SIGNATURE)
            print(f"  → Full ACCESS_READ mm.find()     : Signature located at byte offset {found_at:,} (Expected {MARKER_OFFSET:,})")
            print(f"  → Zero-Copy Slice Verification   : {mm_ro[found_at : found_at + len(MARKER_SIGNATURE)] == MARKER_SIGNATURE}")

            try:
                mm_ro[0] = 0xFF
            except TypeError as exc:
                print(f"  → [ACCESS_READ Write Guard]      : {exc}")
        finally:
            mm_ro.close()

        # Map ONLY the second ALLOCATIONGRANULARITY window starting at offset = ALLOC_GRAN!
        mm_window = mmap.mmap(
            ro_fh.fileno(),
            length=ALLOC_GRAN,
            access=mmap.ACCESS_READ,
            offset=ALLOC_GRAN,
        )
        try:
            rel_offset = mm_window.find(MARKER_SIGNATURE)
            print(
                f"  → Aligned Sub-Window [offset={ALLOC_GRAN:,}, len={ALLOC_GRAN:,}] : "
                f"Relative Marker Offset = {rel_offset:,} (Exact: {rel_offset == MARKER_OFFSET - ALLOC_GRAN})"
            )
        finally:
            mm_window.close()


    # --- Diagnostic 2: Hardware Copy-on-Write (ACCESS_COPY) vs Shared Write-Through (ACCESS_WRITE) ---
    print("\n--- Diagnostic 2: Hardware Copy-on-Write (ACCESS_COPY) vs Shared Write-Through (ACCESS_WRITE) ---")
    with open(shard_path, "r+b") as cow_fh:
        mm_cow = mmap.mmap(cow_fh.fileno(), length=0, access=mmap.ACCESS_COPY)
        try:
            cow_payload = b"PRIVATE_COW_PAGE"
            mm_cow[0 : len(cow_payload)] = cow_payload
            disk_after_cow = read_disk_prefix(shard_path, 16)
            print(f"  → Inside ACCESS_COPY RAM Page    : {mm_cow[0:16]!r} (Mutated cleanly in private MMU page!)")
            print(
                f"  → Underlying Disk File After CoW : {disk_after_cow!r} "
                f"(Disk Untouched? {disk_after_cow == INITIAL_HEADER})"
            )
        finally:
            mm_cow.close()

    with open(shard_path, "r+b") as rw_fh:
        mm_shared = mmap.mmap(rw_fh.fileno(), length=0, access=mmap.ACCESS_WRITE)
        try:
            shared_payload = b"SHARED_COMMIT_OK"
            mm_shared[0 : len(shared_payload)] = shared_payload
            mm_shared.flush()
            disk_after_shared = read_disk_prefix(shard_path, 16)
            print(
                f"  → Underlying Disk After WRITE    : {disk_after_shared!r} "
                f"(Persisted via Page Cache? {disk_after_shared == shared_payload})"
            )
        finally:
            mm_shared.close()


    # --- Diagnostic 3: PEP 3118 memoryview Typed Overlay & Kernel Unmap Protection (BufferError) ---
    print("\n--- Diagnostic 3: PEP 3118 memoryview Overlay & Anti-Segfault Unmap Lock (BufferError) ---")
    with open(shard_path, "r+b") as lock_fh:
        mm_live = mmap.mmap(lock_fh.fileno(), length=0, access=mmap.ACCESS_WRITE)
        mv_raw = memoryview(mm_live)
        mv_u32 = mv_raw[16:48].cast("I")  # Typed 8 x uint32 view over virtual memory bytes [16..48)!
        try:
            mv_u32[0] = 0xDEADBEEF
            mv_u32[1] = 0x00000109  # 265 in hex

            unpacked_u32 = struct.unpack_from("=II", mm_live, 16)
            print(
                f"  → Typed memoryview Write in mmap : (0x{unpacked_u32[0]:08X}, 0x{unpacked_u32[1]:08X}) "
                f"(Zero-Copy Coherency: {unpacked_u32 == (0xDEADBEEF, 265)})"
            )

            # Attempting munmap/UnmapViewOfFile while exported pointers exist MUST fail safely!
            try:
                mm_live.close()
            except BufferError as exc:
                print(f"  → [Kernel Unmap Lock Fired]      : {exc}")
        finally:
            mv_u32.release()
            mv_raw.release()
            mm_live.close()

    # Confirm post-unmap clean closure and disk persistence of the uint32 header writes
    with open(shard_path, "rb") as verify_fh:
        verify_fh.seek(16)
        persisted_u32 = struct.unpack("=II", verify_fh.read(8))
        print(
            f"  → Post-Release Unmap & Disk Sync : Cleanly closed! Persisted uint32s = "
            f"(0x{persisted_u32[0]:08X}, {persisted_u32[1]})"
        )

print(
    "\nStatus: Python fundamentals verified. OS virtual-memory mmap CoW isolation, aligned windows, and unmap locks complete."
)
