# Phase 3, Master Day 266: Python Fundamentals - CPython codecs Incremental Decoders, Error Hooks, PEP 383 & Registry
import codecs
import struct
from typing import Any, List, Optional, Tuple

print("--- Booting CPython codecs Stateful Incremental Decoder, Error Hook & Custom Registry Engine ---")

QUARANTINE_AUDIT_LOG: List[Tuple[int, int, str]] = []


# 1. Custom C-Boundary Decode Error Handler Registered via codecs.register_error()
def quarantine_hex_error_handler(exc: UnicodeError) -> Tuple[str, int]:
    """
    Invoked directly by CPython's C codec loop whenever invalid bytes appear.
    Logs offending byte coordinates and replaces strictly the corrupted span with an explicit hex tag.
    """
    if not isinstance(exc, UnicodeDecodeError):
        raise exc
    bad_bytes = exc.object[exc.start : exc.end]
    hex_repr = bad_bytes.hex().upper()
    QUARANTINE_AUDIT_LOG.append((exc.start, exc.end, hex_repr))
    return (f"<BAD:0x{hex_repr}>", exc.end)


# 2. Custom Protocol Codec Mounted Directly into CPython's Global Registry via codecs.register()
LEN_HDR = struct.Struct("!H")  # 2-byte Big-Endian payload byte-length prefix


def _len_prefixed_encode(text: str, errors: str = "strict") -> Tuple[bytes, int]:
    payload = text.encode("utf-8", errors=errors)
    if len(payload) > 0xFFFF:
        raise ValueError("Payload exceeds 16-bit frame header ceiling (65,535 bytes).")
    return (LEN_HDR.pack(len(payload)) + payload, len(text))


def _len_prefixed_decode(data: bytes, errors: str = "strict") -> Tuple[str, int]:
    raw_bytes = bytes(data)
    if len(raw_bytes) < LEN_HDR.size:
        raise ValueError("Truncated frame: missing 2-byte length header.")
    expected_len = LEN_HDR.unpack_from(raw_bytes, 0)[0]
    total_frame_len = LEN_HDR.size + expected_len
    if len(raw_bytes) < total_frame_len:
        raise ValueError(
            f"Truncated frame: header declared {expected_len} bytes, only {len(raw_bytes) - LEN_HDR.size} present."
        )
    body = raw_bytes[LEN_HDR.size : total_frame_len]
    return (body.decode("utf-8", errors=errors), total_frame_len)


class LenPrefixedIncrementalDecoder(codecs.IncrementalDecoder):
    def __init__(self, errors: str = "strict") -> None:
        super().__init__(errors)
        self._buf = bytearray()

    def decode(self, input_bytes: bytes, final: bool = False) -> str:
        self._buf.extend(input_bytes)
        if len(self._buf) < LEN_HDR.size:
            if final and self._buf:
                raise ValueError("Incomplete 2-byte length header at EOF.")
            return ""
        expected_len = LEN_HDR.unpack_from(self._buf, 0)[0]
        total_len = LEN_HDR.size + expected_len
        if len(self._buf) < total_len:
            if final:
                raise ValueError("Incomplete length-prefixed payload at EOF.")
            return ""
        frame = bytes(self._buf[:total_len])
        del self._buf[:total_len]
        text, _ = _len_prefixed_decode(frame, self.errors)
        return text

    def reset(self) -> None:
        self._buf.clear()


def len_prefixed_codec_search(normalized_name: str) -> Optional[codecs.CodecInfo]:
    if normalized_name == "len_prefixed_utf8":
        return codecs.CodecInfo(
            name="len_prefixed_utf8",
            encode=_len_prefixed_encode,
            decode=_len_prefixed_decode,
            incrementaldecoder=LenPrefixedIncrementalDecoder,
        )
    return None


# --- Execution Environment ---

codecs.register_error("quarantine_hex", quarantine_hex_error_handler)
codecs.register(len_prefixed_codec_search)

try:
    print("\n--- Diagnostic 1: Multi-Byte UTF-8 Split-Packet Failure vs IncrementalDecoder State Machine ---")
    # Contains 1-byte ASCII, 2-byte 'é', 3-byte '₹' (U+20B9), and 4-byte '🚀' (U+1F680)!
    telemetry_text = "GUJARAT_₹49000Cr_é_🚀_OK"
    wire_bytes = telemetry_text.encode("utf-8")

    # Slice arbitrarily into tiny 2-byte packets so 3-byte and 4-byte UTF-8 sequences split mid-codepoint!
    packets = [wire_bytes[i : i + 2] for i in range(0, len(wire_bytes), 2)]

    naive_crashes = 0
    for pkt in packets:
        try:
            pkt.decode("utf-8")
        except UnicodeDecodeError:
            naive_crashes += 1

    inc_decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    reassembled_parts: List[str] = []
    buffered_snapshots: List[Tuple[int, bytes]] = []

    for idx, pkt in enumerate(packets):
        emitted = inc_decoder.decode(pkt, final=False)
        reassembled_parts.append(emitted)
        pending_bytes, _ = inc_decoder.getstate()
        if pending_bytes:
            buffered_snapshots.append((idx, pending_bytes))
    reassembled_parts.append(inc_decoder.decode(b"", final=True))
    recovered_text = "".join(reassembled_parts)

    print(f"  → Encoded UTF-8 Stream Size        : {len(wire_bytes)} bytes split into {len(packets)} x 2-byte packets")
    print(f"  → Naive Per-Packet .decode() Fails : {naive_crashes} / {len(packets)} packets crashed with UnicodeDecodeError!")
    print(f"  → IncrementalDecoder Partial States: {len(buffered_snapshots)} mid-codepoint holds (e.g., pkt #{buffered_snapshots[0][0]} held {buffered_snapshots[0][1].hex()})")
    print(f"  → Lossless Reassembly Verified?    : {recovered_text == telemetry_text} ({recovered_text!r})")


    print("\n--- Diagnostic 2: Custom codecs.register_error('quarantine_hex') Forensic Recovery ---")
    corrupted_wire = b"NODE_A:\xff\xfe:TEMP=62C:\x80:OK"
    QUARANTINE_AUDIT_LOG.clear()
    quarantined_str = corrupted_wire.decode("utf-8", errors="quarantine_hex")

    print(f"  → Raw Corrupted Wire Bytes         : {corrupted_wire!r}")
    print(f"  → Quarantine-Decoded Output        : {quarantined_str!r}")
    print(f"  → Forensic Audit Log (start,end,hx): {QUARANTINE_AUDIT_LOG}")


    print("\n--- Diagnostic 3: PEP 383 'surrogateescape' Bit-Exact Corrupted-Byte Tunneling ---")
    tunneled_str = corrupted_wire.decode("utf-8", errors="surrogateescape")
    surrogate_codepoints = [f"U+{ord(ch):04X}" for ch in tunneled_str if 0xDC80 <= ord(ch) <= 0xDCFF]
    roundtrip_bytes = tunneled_str.encode("utf-8", errors="surrogateescape")

    print(f"  → Lone Low Surrogates Emitted      : {surrogate_codepoints} (Exact 0xDC00 + bad_byte mapping!)")
    print(f"  → Bit-Exact Byte Roundtrip Match?  : {roundtrip_bytes == corrupted_wire} (Zero bytes lost!)")

    try:
        # Strict UTF-8 forbids emitting lone surrogates -> proves surrogates cannot leak accidentally!
        _ = tunneled_str.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        print(f"  → [Strict Re-Encode Guard Fired]   : {exc.reason} at index {exc.start}")


    print("\n--- Diagnostic 4: Global Codec Registry Dispatch (codecs.register + CodecInfo) ---")
    # Notice hyphenated lookup 'len-prefixed-utf8' auto-normalizes inside CPython to 'len_prefixed_utf8'!
    codec_info = codecs.lookup("len-prefixed-utf8")
    msg = "DAY_266::VOYAGER_₹"
    framed_wire = msg.encode("len-prefixed-utf8")
    decoded_msg = framed_wire.decode("len-prefixed-utf8")

    # Also prove incremental streaming decode through our registered custom CodecInfo!
    custom_inc = codecs.getincrementaldecoder("len-prefixed-utf8")()
    part1 = custom_inc.decode(framed_wire[:5], final=False)
    part2 = custom_inc.decode(framed_wire[5:], final=True)

    print(f"  → Registered CPython CodecInfo     : name={codec_info.name!r}")
    print(f"  → Framed Wire Hex (2B Len + UTF-8) : {framed_wire[:6].hex(' ')} ... ({len(framed_wire)} bytes total)")
    print(f"  → Native str.encode/bytes.decode   : {decoded_msg!r} (Exact Match: {decoded_msg == msg})")
    print(f"  → Custom Incremental Split Decode  : part1={part1!r} -> part2={part2!r} (Exact: {part2 == msg})")

finally:
    if hasattr(codecs, "unregister"):
        codecs.unregister(len_prefixed_codec_search)

print(
    "\nStatus: Python fundamentals verified. Incremental UTF-8 state machines, custom error hooks, PEP 383 tunneling, and global codec registration complete."
)
