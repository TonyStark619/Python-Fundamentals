# Phase 3, Master Day 258: Python Fundamentals - CPython _sre VM Backtracking, Atomic Groups & Possessive Lexing
import contextlib
import io
import re
import sys
import time
from typing import List, Tuple

print("--- Booting CPython _sre Bytecode VM Backtracking & Zero-Copy Lexer Engine ---")

if sys.version_info < (3, 11):
    raise RuntimeError("Native SRE atomic groups (?>...) and possessive quantifiers (++/*+) require Python 3.11+.")


def capture_sre_debug_opcodes(pattern_str: str) -> List[str]:
    """Captures CPython's public re.DEBUG compiled SRE bytecode AST into clean lines."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        re.compile(pattern_str, re.DEBUG)
    return [line.rstrip() for line in buf.getvalue().splitlines() if line.strip()]


def benchmark_regex_ms(compiled: re.Pattern[str], payload: str) -> Tuple[bool, float]:
    start_ns = time.perf_counter_ns()
    matched = compiled.match(payload) is not None
    elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
    return matched, elapsed_ms


# --- Execution Environment ---

VULNERABLE_PATTERN_STR = r"^(a+)+b$"
ATOMIC_PATTERN_STR = r"^(?>a+)+b$"
POSSESSIVE_PATTERN_STR = r"^(a++)+b$"

vulnerable_re = re.compile(VULNERABLE_PATTERN_STR)
atomic_re = re.compile(ATOMIC_PATTERN_STR)
possessive_re = re.compile(POSSESSIVE_PATTERN_STR)

print("\n--- Diagnostic 1: CPython _sre Bytecode Disassembly (re.DEBUG Opcode Audit) ---")
for label, pat in (
    ("Vulnerable Nested (MAX_REPEAT)", VULNERABLE_PATTERN_STR),
    ("Atomic Group   (ATOMIC_GROUP)", ATOMIC_PATTERN_STR),
    ("Possessive (POSSESSIVE_REPEAT)", POSSESSIVE_PATTERN_STR),
):
    opcodes = capture_sre_debug_opcodes(pat)
    key_ops = [op.strip() for op in opcodes if any(tok in op for tok in ("REPEAT", "ATOMIC_GROUP"))]
    print(f"  → {label:<31} | SRE Key Opcodes: {key_ops}")


print("\n--- Diagnostic 2: Empirical O(2^N) ReDoS Cliff vs O(N) Atomic/Possessive Pruning ---")
# Notice how every +2 characters roughly QUADRUPLES runtime on the vulnerable NFA!
for length in (16, 18, 20, 22):
    adversarial_input = ("a" * length) + "c"  # Trailing 'c' forces full backtrack exhaustion
    _, vuln_ms = benchmark_regex_ms(vulnerable_re, adversarial_input)
    _, atom_ms = benchmark_regex_ms(atomic_re, adversarial_input)
    _, poss_ms = benchmark_regex_ms(possessive_re, adversarial_input)
    print(
        f"  Input len={length + 1:2d} | Vulnerable: {vuln_ms:8.3f} ms | "
        f"Atomic (?>a+): {atom_ms:6.4f} ms | Possessive (a++): {poss_ms:6.4f} ms"
    )

# Stress test atomic & possessive patterns on a 50,000-character adversarial payload!
massive_attack = ("a" * 50_000) + "c"
_, atom_50k_ms = benchmark_regex_ms(atomic_re, massive_attack)
_, poss_50k_ms = benchmark_regex_ms(possessive_re, massive_attack)
print(
    f"  Input len=50,001 (Massive ReDoS) | Atomic (?>a+): {atom_50k_ms:.3f} ms | "
    f"Possessive (a++): {poss_50k_ms:.3f} ms (Zero Backtrack Hang!)"
)


print("\n--- Diagnostic 3: Zero-Copy Windowed Single-Pass Lexer (pos/endpos + match.lastgroup) ---")
# Possessive quantifiers (++ / *+) lock every token cleanly inside a single master alternation
MASTER_LEXER = re.compile(
    r"(?P<HEX_ADDR>0x[0-9A-Fa-f]++)"
    r"|(?P<FLOAT_VAL>\d++\.\d++)"
    r"|(?P<INT_VAL>\d++)"
    r"|(?P<IDENT>[A-Za-z_][A-Za-z0-9_]*+)"
    r"|(?P<OP>==|!=|<=|>=|[=+\-*/()])"
    r"|(?P<SKIP>[ \t\n]++)"
    r"|(?P<MISMATCH>.)"
)

FULL_STREAM_BUFFER = "HEADER_IGNORE:: NODE_ID = 0x1A4F + 72 * 3.1415 ::FOOTER_IGNORE"
# Scan ONLY the interior slice [16, 47) directly inside FULL_STREAM_BUFFER with ZERO string slicing!
WINDOW_START = FULL_STREAM_BUFFER.index("NODE_ID")
WINDOW_END = FULL_STREAM_BUFFER.index("::FOOTER")

tokens: List[Tuple[str, Tuple[int, int], str]] = []
for match in MASTER_LEXER.finditer(FULL_STREAM_BUFFER, WINDOW_START, WINDOW_END):
    kind = match.lastgroup  # O(1) winning named-group lookup (no groupdict() allocation!)
    if kind == "SKIP":
        continue
    if kind == "MISMATCH":
        raise SyntaxError(f"Unexpected token {match.group()!r} at offset {match.start()}")
    assert kind is not None
    tokens.append((kind, match.span(), match.group()))

print(f"  → Scanned Window [{WINDOW_START}:{WINDOW_END}] in-place (Zero Substring Copies)")
for tok_kind, span, lexeme in tokens:
    print(f"      * {tok_kind:<10} | Span {str(span):<9} | Lexeme: {lexeme!r}")

print(
    "\nStatus: Python fundamentals verified. _sre ReDoS eliminated via atomic/possessive opcodes and windowed single-pass lexing complete."
)