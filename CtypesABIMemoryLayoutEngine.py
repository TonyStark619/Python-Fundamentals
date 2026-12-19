# Phase 3, Master Day 264: Python Fundamentals - ctypes C-ABI Padding Forensics, Bitfield Unions & Zero-Copy Overlays
import ctypes
import struct
import sys
from typing import Type

print("--- Booting CPython ctypes C-ABI Alignment Padding, Bitfield Union & Zero-Copy Engine ---")

if sys.byteorder != "little":
    raise RuntimeError("This hardware register bit-layout demonstration targets little-endian x86-64/ARM64 ABIs.")


# 1A. Poorly Ordered C Struct -> Triggers Heavy Natural Alignment & Tail Padding!
class PoorlyOrderedTelemetry(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint8),        # 1B + 7B hidden padding before 8B uint64!
        ("timestamp_ns", ctypes.c_uint64),
        ("node_id", ctypes.c_uint16),     # 2B + 2B hidden padding before 4B uint32!
        ("voltage_mv", ctypes.c_uint32),
        ("status", ctypes.c_uint8),       # 1B + 7B hidden trailing tail padding!
    ]


# 1B. Naturally Aligned Optimal Ordering -> Zero Padding AND Zero Unaligned CPU Penalty!
class AlignedOrderedTelemetry(ctypes.Structure):
    _fields_ = [
        ("timestamp_ns", ctypes.c_uint64),
        ("voltage_mv", ctypes.c_uint32),
        ("node_id", ctypes.c_uint16),
        ("flags", ctypes.c_uint8),
        ("status", ctypes.c_uint8),
    ]


# 1C. Wire-Packed Struct (_pack_ = 1) -> Keeps Original Field Order with Zero Padding!
class PackedWireTelemetry(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("flags", ctypes.c_uint8),
        ("timestamp_ns", ctypes.c_uint64),
        ("node_id", ctypes.c_uint16),
        ("voltage_mv", ctypes.c_uint32),
        ("status", ctypes.c_uint8),
    ]


# 2. Overlapping 32-Bit Hardware Control Register (ctypes.Union + C Bitfields)
class ControlRegisterBits(ctypes.Structure):
    _fields_ = [
        ("enable", ctypes.c_uint32, 1),       # Bit  0
        ("power_state", ctypes.c_uint32, 3),  # Bits 1..3
        ("ecc_mode", ctypes.c_uint32, 2),     # Bits 4..5
        ("queue_depth", ctypes.c_uint32, 10), # Bits 6..15
        ("device_tag", ctypes.c_uint32, 16),  # Bits 16..31
    ]


class AcceleratorControlRegister(ctypes.Union):
    _fields_ = [
        ("raw_u32", ctypes.c_uint32),
        ("bits", ControlRegisterBits),
    ]


def audit_struct_abi_layout(struct_cls: Type[ctypes.Structure]) -> int:
    total_size = ctypes.sizeof(struct_cls)
    align_req = ctypes.alignment(struct_cls)
    payload_bytes = 0
    cursor = 0
    padding_gaps = []

    for field_name, _ in struct_cls._fields_:
        descriptor = getattr(struct_cls, field_name)
        off = descriptor.offset
        sz = descriptor.size
        if off > cursor:
            padding_gaps.append(f"+{off - cursor}B pad@{cursor}")
        payload_bytes += sz
        cursor = off + sz

    if total_size > cursor:
        padding_gaps.append(f"+{total_size - cursor}B tail_pad@{cursor}")

    wasted_bytes = total_size - payload_bytes
    gap_summary = ", ".join(padding_gaps) if padding_gaps else "ZERO PADDING!"
    print(
        f"  → {struct_cls.__name__:<24} | sizeof={total_size:2d}B (align={align_req}B) | "
        f"Payload={payload_bytes:2d}B | Wasted={wasted_bytes:2d}B ({gap_summary})"
    )
    return total_size


# --- Execution Environment ---

print("\n--- Diagnostic 1: C-ABI Natural Alignment vs Field Reordering vs _pack_ = 1 Forensics ---")
poor_sz = audit_struct_abi_layout(PoorlyOrderedTelemetry)
aligned_sz = audit_struct_abi_layout(AlignedOrderedTelemetry)
packed_sz = audit_struct_abi_layout(PackedWireTelemetry)
print(
    f"  → Memory Footprint Reduction     : {poor_sz}B -> {aligned_sz}B "
    f"({(1.0 - aligned_sz / poor_sz) * 100:.1f}% RAM saved purely by descending field order!)"
)

# Inspect exact field offsets of PoorlyOrderedTelemetry vs PackedWireTelemetry
poor_offsets = {name: getattr(PoorlyOrderedTelemetry, name).offset for name, _ in PoorlyOrderedTelemetry._fields_}
packed_offsets = {name: getattr(PackedWireTelemetry, name).offset for name, _ in PackedWireTelemetry._fields_}
print(f"  → PoorlyOrdered Offsets (Bytes)  : {poor_offsets}")
print(f"  → PackedWire    Offsets (Bytes)  : {packed_offsets}")


print("\n--- Diagnostic 2: Overlapping 32-Bit Hardware Register Decoding (ctypes.Union + Bitfields) ---")
reg = AcceleratorControlRegister()
initial_word = 0xA5C3012B
reg.raw_u32 = initial_word

# Verify bitfield extraction matches manual bit-shift arithmetic identically
assert reg.bits.enable == ((initial_word >> 0) & 0x1)
assert reg.bits.power_state == ((initial_word >> 1) & 0x7)
assert reg.bits.ecc_mode == ((initial_word >> 4) & 0x3)
assert reg.bits.queue_depth == ((initial_word >> 6) & 0x3FF)
assert reg.bits.device_tag == ((initial_word >> 16) & 0xFFFF)

print(
    f"  → Loaded Raw Register 0x{reg.raw_u32:08X} | enable={reg.bits.enable}, power_state={reg.bits.power_state}, "
    f"ecc_mode={reg.bits.ecc_mode}, queue_depth={reg.bits.queue_depth}, device_tag=0x{reg.bits.device_tag:04X}"
)

# Mutate a single 3-bit hardware field in place -> flips bits 1..3 from 5 (101) to 7 (111) directly in RAM!
reg.bits.power_state = 7
raw_ram_bytes = ctypes.string_at(ctypes.addressof(reg), ctypes.sizeof(reg))
print(
    f"  → After reg.bits.power_state = 7 : raw_u32 mutated to 0x{reg.raw_u32:08X} "
    f"(Expected 0xA5C3012F: {reg.raw_u32 == 0xA5C3012F}) | Little-Endian RAM Bytes: {raw_ram_bytes.hex(' ')}"
)


print("\n--- Diagnostic 3: Zero-Copy Typed C-Array Overlay (from_buffer vs from_buffer_copy) ---")
SLOTS = 4
WIRE_FMT = "<BQHIB"  # Exact match for PackedWireTelemetry (1 + 8 + 2 + 4 + 1 = 16 bytes)
assert struct.calcsize(WIRE_FMT) == packed_sz

raw_dma_ring = bytearray(SLOTS * packed_sz)
RingArrayType = PackedWireTelemetry * SLOTS

# Zero-copy live overlay directly on raw_dma_ring memory!
live_ring = RingArrayType.from_buffer(raw_dma_ring)
isolated_copy = RingArrayType.from_buffer_copy(raw_dma_ring)

# Populate Slot #2 through the typed C struct overlay
live_ring[2].flags = 0x05
live_ring[2].timestamp_ns = 1_766_186_700_000_000_000
live_ring[2].node_id = 264
live_ring[2].voltage_mv = 875
live_ring[2].status = 0x01

# Independently unpack the exact same offset straight from raw_dma_ring to prove zero-copy mutation!
unpacked_slot2 = struct.unpack_from(WIRE_FMT, raw_dma_ring, offset=2 * packed_sz)
stride_bytes = ctypes.addressof(live_ring[2]) - ctypes.addressof(live_ring[1])

print(f"  → Typed Ring Base Address        : {hex(ctypes.addressof(live_ring))} | Slot Stride: {stride_bytes} bytes")
print(f"  → Unpacked Directly from Raw RAM : flags=0x{unpacked_slot2[0]:02X}, ts={unpacked_slot2[1]}, "
      f"node_id={unpacked_slot2[2]}, voltage_mv={unpacked_slot2[3]}, status=0x{unpacked_slot2[4]:02X}")
print(
    f"  → Zero-Copy Parity Verified?     : {unpacked_slot2 == (0x05, 1_766_186_700_000_000_000, 264, 875, 0x01)}"
)
print(
    f"  → Isolated from_buffer_copy()    : isolated_copy[2].node_id={isolated_copy[2].node_id} "
    f"(Unaffected by live_ring write!)"
)

# Release live_ring view cleanly
del live_ring

print(
    "\nStatus: Python fundamentals verified. C-ABI padding forensics, bitfield Union decoding, and zero-copy from_buffer() overlays complete."
)
