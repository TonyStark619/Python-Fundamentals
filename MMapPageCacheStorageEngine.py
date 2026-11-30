# Phase 3, Master Day 246: Python Fundamentals - OS Page-Cache mmap & Zero-Copy struct Binary Storage
import mmap
import struct
import tempfile
import time

print("--- Booting CPython OS Page-Cache mmap & Zero-Copy Binary Record Engine ---")

# Pre-compiled Little-Endian C-Record Layout (Zero platform padding):
#   uint32  record_id     (4 bytes)
#   uint64  timestamp_ns  (8 bytes)
#   float64 latency_ms    (8 bytes)
#   bytes16 node_tag     (16 bytes, null-padded ASCII)
# Total fixed width = 36 bytes per record
RECORD_STRUCT = struct.Struct("<IQd16s")
LATENCY_FIELD_OFFSET = struct.calcsize("<IQ")  # Exact byte offset (12) of float64 latency_ms
LATENCY_STRUCT = struct.Struct("<d")

NUM_RECORDS = 1_000
TOTAL_STORE_BYTES = NUM_RECORDS * RECORD_STRUCT.size


def encode_fixed_tag(tag: str) -> bytes:
    raw = tag.encode("ascii")[:16]
    return raw.ljust(16, b"\x00")


def decode_fixed_tag(raw: bytes) -> str:
    return raw.rstrip(b"\x00").decode("ascii")


# --- Execution Environment ---

# Cross-platform temporary backing file (works identically on Windows, Linux, and macOS)
with tempfile.TemporaryFile() as backing_file:
    # Pre-allocate physical file size before mapping into OS virtual address space
    backing_file.write(b"\x00" * TOTAL_STORE_BYTES)
    backing_file.flush()

    # Mount TWO independent OS virtual-memory mappings onto the exact same file descriptor
    with (
        mmap.mmap(backing_file.fileno(), TOTAL_STORE_BYTES, access=mmap.ACCESS_WRITE) as writer_mm,
        mmap.mmap(backing_file.fileno(), TOTAL_STORE_BYTES, access=mmap.ACCESS_READ) as reader_mm,
    ):
        print(
            f"  [OS Virtual Memory] Mapped {NUM_RECORDS:,} fixed {RECORD_STRUCT.size}-byte slots "
            f"({TOTAL_STORE_BYTES:,} bytes) directly from kernel Page Cache."
        )

        print("\n--- Diagnostic 1: Zero-Copy In-Place Packing (pack_into) & Cross-Mapping Coherency ---")
        base_ts = time.time_ns()
        for slot in range(NUM_RECORDS):
            byte_offset = slot * RECORD_STRUCT.size
            tag = encode_fixed_tag(f"IND_NODE_{slot:04d}")
            latency = 12.5 + (slot % 40) * 0.75
            # Writes directly into the OS page cache at exact byte offset (zero file.write() syscalls!)
            RECORD_STRUCT.pack_into(writer_mm, byte_offset, slot, base_ts + slot * 1000, latency, tag)

        # Read slot #742 from the SEPARATE read-only mapping without any file.seek() or file.read()!
        target_slot = 742
        target_offset = target_slot * RECORD_STRUCT.size
        rec_id, rec_ts, rec_lat, rec_raw_tag = RECORD_STRUCT.unpack_from(reader_mm, target_offset)

        print(
            f"  → Live Read-Only Mapping Slot #{target_slot} : "
            f"ID={rec_id} | Tag='{decode_fixed_tag(rec_raw_tag)}' | Latency={rec_lat:.2f} ms"
        )

        print("\n--- Diagnostic 2: C-Level Kernel-Page Byte Search via mmap.find() ---")
        needle = b"IND_NODE_0742"
        found_byte_pos = reader_mm.find(needle)
        derived_slot = found_byte_pos // RECORD_STRUCT.size
        print(
            f"  → Raw Pattern {needle!r} located at Byte Offset {found_byte_pos:,} "
            f"-> Slot #{derived_slot} (Exact Match: {derived_slot == target_slot})"
        )

        print("\n--- Diagnostic 3: Surgical 8-Byte In-Place Field Mutation & Read-Only Protection ---")
        # Overwrite ONLY the 8-byte float64 latency field inside Slot #742 without touching other fields!
        surgical_offset = target_offset + LATENCY_FIELD_OFFSET
        LATENCY_STRUCT.pack_into(writer_mm, surgical_offset, 3.125)
        writer_mm.flush()  # Synchronize dirty OS memory pages back to disk

        updated_id, updated_ts, updated_lat, updated_tag = RECORD_STRUCT.unpack_from(reader_mm, target_offset)
        print(
            f"  → Post-Surgical Update Slot #{target_slot}   : "
            f"ID={updated_id} | Tag='{decode_fixed_tag(updated_tag)}' | New Latency={updated_lat:.3f} ms"
        )
        print(f"  → Adjacent Timestamp Preserved Intact? : {updated_ts == rec_ts}")

        # Verify OS-enforced ACCESS_READ memory protection blocks writes on the reader handle
        try:
            LATENCY_STRUCT.pack_into(reader_mm, surgical_offset, 999.0)
        except TypeError as exc:
            print(f"  → [OS Page Protection Verified] Write to ACCESS_READ mapping rejected: {exc}")

print(
    "\nStatus: Python fundamentals verified. Zero-copy page-cache I/O, surgical struct mutations, and mmap.find() scanning executed."
)