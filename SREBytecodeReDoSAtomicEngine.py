# Phase 3, Master Day 278: Python Fundamentals - CPython _sre NFA VM Bytecode, Atomic/Possessive ReDoS Defense & re.Scanner
import contextlib
import io
import re
import sys
import time
from typing import List, Tuple

print("--- Booting CPython _sre NFA Bytecode VM, Python 3.11+ Atomic/Possessive & Scanner Engine ---")

if sys.version_info < (3, 11):
    raise RuntimeError("Python 3.11+ is required for native _sre atomic groups (?>...) and possessive quantifiers (++).")


def disassemble_sre_bytecode(pattern_str: str, flags: int = 0) -> List[str]:
    """Captures CPython's internal _sre compiler opcode dump via re.DEBUG cleanly."""
    re.purge()  # Ensure fresh compilation rather than hitting re._cache!
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink):
        re.compile(pattern_str, flags | re.DEBUG)
    return [line.strip() for line in sink.getvalue().splitlines() if line.strip()]


# --- Execution Environment ---

# --- Diagnostic 1: Live _sre Bytecode Disassembly (MAX_REPEAT vs POSSESSIVE_REPEAT vs ATOMIC_GROUP) ---
print("\n--- Diagnostic 1: CPython _sre Compiler Opcode Disassembly (re.DEBUG) ---")

PAT_BACKTRACK = r"^(a+)+b$"
PAT_POSSESSIVE = r"^(a++)+b$"
PAT_ATOMIC = r"^(?>a+)+b$"

ops_bt = disassemble_sre_bytecode(PAT_BACKTRACK)
ops_pos = disassemble_sre_bytecode(PAT_POSSESSIVE)
ops_atm = disassemble_sre_bytecode(PAT_ATOMIC)

print(f"  → Backtracking {PAT_BACKTRACK:<14} : {[ln for ln in ops_bt if 'REPEAT' in ln or 'SUBPATTERN' in ln]}")
print(f"  → Possessive   {PAT_POSSESSIVE:<14} : {[ln for ln in ops_pos if 'REPEAT' in ln or 'SUBPATTERN' in ln]}")
print(f"  → Atomic Group {PAT_ATOMIC:<14} : {[ln for ln in ops_atm if 'ATOMIC' in ln or 'REPEAT' in ln]}")


# --- Diagnostic 2: Empirical O(2^N) ReDoS Backtracking Curve vs O(N) Atomic/Possessive Immunity ---
print("\n--- Diagnostic 2: Empirical O(2^N) Catastrophic ReDoS Curve vs O(N) Atomic/Possessive Immunity ---")

rx_bt = re.compile(PAT_BACKTRACK)
rx_pos = re.compile(PAT_POSSESSIVE)
rx_atm = re.compile(PAT_ATOMIC)

# Sanity check: all three patterns agree identically on valid matching input!
valid_sample = "a" * 25 + "b"
assert bool(rx_bt.match(valid_sample)) and bool(rx_pos.match(valid_sample)) and bool(rx_atm.match(valid_sample))

prev_bt_ms = 0.0
for n in (14, 16, 18, 20):
    evil_payload = ("a" * n) + "!"

    t0 = time.perf_counter_ns()
    m_bt = rx_bt.match(evil_payload)
    bt_ms = (time.perf_counter_ns() - t0) / 1_000_000.0

    t1 = time.perf_counter_ns()
    m_pos = rx_pos.match(evil_payload)
    pos_us = (time.perf_counter_ns() - t1) / 1_000.0

    t2 = time.perf_counter_ns()
    m_atm = rx_atm.match(evil_payload)
    atm_us = (time.perf_counter_ns() - t2) / 1_000.0

    assert m_bt is None and m_pos is None and m_atm is None
    ratio_str = f"({bt_ms / prev_bt_ms:.2f}x jump!)" if prev_bt_ms > 0 else "(baseline)"
    prev_bt_ms = bt_ms
    print(
        f"  → N={n:2d} ('a'*N + '!') | Backtrack={bt_ms:7.3f} ms {ratio_str:<14} | "
        f"Possessive={pos_us:5.1f} us | Atomic={atm_us:5.1f} us"
    )

# Stress-test atomic & possessive engines on a 10,000-char payload (would take 2^10000 ops on rx_bt!)
giant_evil = ("a" * 10_000) + "!"
t_g1 = time.perf_counter_ns()
_ = rx_pos.match(giant_evil)
giant_pos_us = (time.perf_counter_ns() - t_g1) / 1_000.0

t_g2 = time.perf_counter_ns()
_ = rx_atm.match(giant_evil)
giant_atm_us = (time.perf_counter_ns() - t_g2) / 1_000.0
print(
    f"  → N=10,000 Giant Attack          : Possessive rejected in {giant_pos_us:.1f} us | "
    f"Atomic rejected in {giant_atm_us:.1f} us (Strict O(N)!)"
)


# --- Diagnostic 3: Zero-Copy pos/endpos Windowing & Lookbehind/Anchor Boundary Asymmetry ---
print("\n--- Diagnostic 3: Zero-Copy search(buf, pos, endpos) & Lookbehind/Anchor Boundary Asymmetry ---")

frame_buf = "PREFIX:TOKEN_278:SUFFIX"
win_start = frame_buf.index("TOKEN_278")
win_end = win_start + len("TOKEN_278")  # Window slices strictly "TOKEN_278" with ZERO string copy!

m_lookbehind = re.compile(r"(?<=PREFIX:)TOKEN_(\d+)").search(frame_buf, win_start, win_end)
m_caret = re.compile(r"^TOKEN_\d+").search(frame_buf, win_start, win_end)
m_dollar = re.compile(r"TOKEN_\d+$").search(frame_buf, win_start, win_end)
m_lookahead = re.compile(r"TOKEN_\d+(?=:SUFFIX)").search(frame_buf, win_start, win_end)

print(
    f"  → Window [{win_start}:{win_end}] ('{frame_buf[win_start:win_end]}') "
    f"| pos={m_lookbehind.pos if m_lookbehind else -1}, endpos={m_lookbehind.endpos if m_lookbehind else -1}, "
    f"regs={m_lookbehind.regs if m_lookbehind else None}"
)
print(
    f"  → Left Boundary  (pos={win_start})       : Lookbehind (?<=PREFIX:)={m_lookbehind is not None} "
    f"| Caret '^'={m_caret is not None} (pos keeps left context!)"
)
print(
    f"  → Right Boundary (endpos={win_end})    : Dollar '$'={m_dollar is not None} "
    f"| Lookahead (?=:SUFFIX)={m_lookahead is not None} (endpos acts as hard EOF!)"
)


# --- Diagnostic 4: Single-Pass C-Compiled re.Scanner & 512-Entry re._cache LRU Forensics ---
print("\n--- Diagnostic 4: Single-Pass C-Compiled re.Scanner Lexer & re._MAXCACHE LRU Forensics ---")

token_scanner = re.Scanner([  # type: ignore[attr-defined]
    (r"\s+", None),
    (r"#[^\n]*", None),
    (r"0x[0-9A-Fa-f]+", lambda _sc, tok: ("HEX", int(tok, 16))),
    (r"\d+", lambda _sc, tok: ("INT", int(tok))),
    (r"[A-Za-z_][A-Za-z0-9_]*", lambda _sc, tok: ("IDENT", tok)),
    (r"[=+\-*/()]", lambda _sc, tok: ("OP", tok)),
])

dsl_line = "quota = (278 * 4) + 0x10 # Day 278 SRE lexer"
tokens, leftover = token_scanner.scan(dsl_line)
print(f"  → Single-Pass re.Scanner Tokens  : {tokens}")
print(f"  → Unconsumed Remainder           : {leftover!r} | Unified C Pattern Branches: {len(token_scanner.lexicon)}")

# Inspect CPython's internal re compilation cache (512 slots -> clears/evicts once exceeded!)
re.purge()
p_first = re.compile(r"DAY_278_CACHE_KEY_\d+")
p_second = re.compile(r"DAY_278_CACHE_KEY_\d+")
cache_identity_hit = (p_first is p_second)

max_cache = getattr(re, "_MAXCACHE", 512)
for idx in range(max_cache + 25):
    re.compile(f"THRASH_PATTERN_{idx}_\\d+")

cache_obj = getattr(re, "_cache", None)
cache_len_after_thrash = len(cache_obj) if cache_obj is not None else -1
re.purge()
cache_len_after_purge = len(cache_obj) if cache_obj is not None else -1

print(
    f"  → CPython re._MAXCACHE Audit     : limit={max_cache} | Cache Identity Hit (p1 is p2)? {cache_identity_hit} "
    f"| Post-{max_cache + 25} Thrash Size={cache_len_after_thrash} -> Post-purge={cache_len_after_purge}"
)

print(
    "\nStatus: Python fundamentals verified. _sre bytecode disassembly, atomic/possessive ReDoS defense, pos/endpos asymmetry, and re.Scanner complete."
)
