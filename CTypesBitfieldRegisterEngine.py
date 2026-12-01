# Phase 3, Master Day 247: Python Fundamentals - ctypes Sub-Byte Bitfields, Union Registers & C-ABI Padding
import ctypes
import sys

print("--- Booting CPython ctypes Sub-Byte Bitfield & Hardware Register Engine ---")


# 1. Packed Big-Endian (Network Wire Order) 4-Byte Hardware Telemetry Header
class OrbitalTelemetryHeader(ctypes.BigEndianStructure):
    """
    Maps a 4-byte wire frame down to individual bits (MSB -> LSB):
      Byte 0   : [version: 4 bits][priority: 3 bits][rad_alert: 1 bit]
      Byte 1   : [thermal_zone: 8 bits]
      Bytes 2-3: [sequence_id: 16-bit Big-Endian uint16]
    """
    _pack_ = 1
    _fields_ = [
        ("version", ctypes.c_uint8, 4),
        ("priority", ctypes.c_uint8, 3),
        ("rad_alert", ctypes.c_uint8, 1),
        ("thermal_zone", ctypes.c_uint8, 8),
        ("sequence_id", ctypes.c_uint16, 16),
    ]


# 2. IEEE-754 64-Bit Floating-Point Register Overlay (Bit-Level ctypes.Union)
if sys.byteorder == "little":
    class IEEE754DoubleBits(ctypes.LittleEndianStructure):
        _fields_ = [
            ("mantissa", ctypes.c_uint64, 52),  # Bits 0..51
            ("exponent", ctypes.c_uint64, 11),  # Bits 52..62 (Biased by +1023)
            ("sign", ctypes.c_uint64, 1),       # Bit 63
        ]
else:
    class IEEE754DoubleBits(ctypes.BigEndianStructure):
        _fields_ = [
            ("sign", ctypes.c_uint64, 1),
            ("exponent", ctypes.c_uint64, 11),
            ("mantissa", ctypes.c_uint64, 52),
        ]


class IEEE754FloatRegister(ctypes.Union):
    """All three fields occupy the EXACT same 8-byte memory address."""
    _fields_ = [
        ("as_double", ctypes.c_double),
        ("as_uint64", ctypes.c_uint64),
        ("bits", IEEE754DoubleBits),
    ]


# 3. C-ABI Natural Alignment vs. Reordered vs. Tightly Packed Structs
class NaiveUnalignedStruct(ctypes.Structure):
    _fields_ = [
        ("flag_a", ctypes.c_uint8),
        ("timestamp", ctypes.c_uint64),  # Forces 7 hidden padding bytes before offset 8!
        ("flag_b", ctypes.c_uint8),      # Forces 7 trailing tail-padding bytes -> 24 bytes total!
    ]


class ReorderedAlignedStruct(ctypes.Structure):
    _fields_ = [
        ("timestamp", ctypes.c_uint64),  # Offset 0..7
        ("flag_a", ctypes.c_uint8),      # Offset 8
        ("flag_b", ctypes.c_uint8),      # Offset 9 -> 6 tail-padding bytes -> 16 bytes total!
    ]


class TightPackedStruct(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("flag_a", ctypes.c_uint8),
        ("timestamp", ctypes.c_uint64),
        ("flag_b", ctypes.c_uint8),      # Zero padding -> 10 bytes total!
    ]


# --- Execution Environment ---

print("\n--- Diagnostic 1: Zero-Copy Sub-Byte Packet Decoding & In-Place Mutation (from_buffer) ---")
# Raw 4-byte wire frame:
#   0x6B = 0110_101_1 -> version=6, priority=5, rad_alert=1
#   0x2A = 42         -> thermal_zone=42
#   0x04D2 = 1234     -> sequence_id=1234 (Big-Endian)
wire_packet = bytearray(b"\x6B\x2A\x04\xD2")
header_view = OrbitalTelemetryHeader.from_buffer(wire_packet)

print(f"  → Raw Wire Frame (4 bytes)   : 0x{wire_packet.hex().upper()} (sizeof={ctypes.sizeof(OrbitalTelemetryHeader)}B)")
print(
    f"  → Decoded Sub-Byte Fields    : version={header_view.version}, priority={header_view.priority}, "
    f"rad_alert={header_view.rad_alert}, thermal_zone={header_view.thermal_zone}, seq={header_view.sequence_id}"
)

# Mutate individual sub-byte bitfields directly inside wire_packet with ZERO bit-shift boilerplate!
header_view.priority = 7   # 0b111
header_view.rad_alert = 0  # 0b0  -> Byte 0 becomes 0110_111_0 = 0x6E!
header_view.sequence_id = 4096

print(f"  → Mutated Backing bytearray  : 0x{wire_packet.hex().upper()} (Expected Byte 0 = 0x6E, Seq = 0x1000)")

# Inspect CPython's internal CField bitfield descriptor metadata (size = (bit_width << 16) | bit_offset)
prio_field = OrbitalTelemetryHeader.priority
print(
    f"  → CField Descriptor 'priority': byte_offset={prio_field.offset}, "
    f"bit_width={prio_field.size >> 16}, bit_offset={prio_field.size & 0xFFFF}"
)


print("\n--- Diagnostic 2: ctypes.Union IEEE-754 Float64 Bit-Register Dissection ---")
reg = IEEE754FloatRegister(as_double=-13.625)
unbiased_exp = reg.bits.exponent - 1023

print(f"  → Stored Float64 Value       : {reg.as_double}")
print(f"  → Raw 64-Bit Register Hex    : 0x{reg.as_uint64:016X}")
print(
    f"  → Extracted IEEE-754 Bits    : sign={reg.bits.sign} | biased_exp={reg.bits.exponent} "
    f"(2^{unbiased_exp:+d}) | mantissa=0x{reg.bits.mantissa:013X}"
)

# Multiply by -2.0 purely via sub-byte bitfield mutation (zero floating-point ALU math!)
reg.bits.sign = 0
reg.bits.exponent += 1
print(f"  → Post-Bit-Flip Float64 Value: {reg.as_double} (Exact -13.625 * -2 = +27.25!)")


print("\n--- Diagnostic 3: C-ABI Struct Alignment & Hidden Padding Forensics ---")
for cls in (NaiveUnalignedStruct, ReorderedAlignedStruct, TightPackedStruct):
    offsets = {name: getattr(cls, name).offset for name, _ in cls._fields_}
    print(f"  → {cls.__name__:<23} | sizeof = {ctypes.sizeof(cls):2d} bytes | Field Byte Offsets = {offsets}")

print(
    "\nStatus: Python fundamentals verified. Sub-byte bitfields, IEEE-754 register unions, and C-ABI alignment padding inspected in RAM."
)