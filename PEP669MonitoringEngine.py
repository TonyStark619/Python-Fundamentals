# Phase 3, Master Day 270: Python Fundamentals - PEP 669 sys.monitoring, Surgical Bytecode DISABLE & settrace() Audit
import sys
import time
import types
from typing import Any, List, Set, Tuple

print("--- Booting CPython PEP 669 (sys.monitoring) Low-Impact Bytecode Instrumentation Engine ---")

if sys.version_info < (3, 12):
    raise RuntimeError("PEP 669 sys.monitoring requires Python 3.12 or newer.")

mon = sys.monitoring
EV = mon.events


def acquire_free_tool_id(tool_name: str) -> int:
    """Claims an unused PEP 669 VM monitoring slot (0..5) without colliding with active debuggers."""
    for candidate_id in (mon.COVERAGE_ID, mon.PROFILER_ID, mon.OPTIMIZER_ID, 4, 5, mon.DEBUGGER_ID):
        if mon.get_tool(candidate_id) is None:
            mon.use_tool_id(candidate_id, tool_name)
            return candidate_id
    raise RuntimeError("All 6 PEP 669 sys.monitoring tool slots are currently occupied.")


# Target Hot-Loop Kernel (Used for exact coverage + wall-clock comparison vs legacy sys.settrace)
def compute_rans_crc_workload(iterations: int) -> int:
    acc = 0x13579BDF
    for i in range(iterations):
        acc = ((acc * 33) ^ i) & 0xFFFFFFFF
        if (i & 1) == 0:
            acc ^= 0x5A5A5A5A
    return acc


# Unmonitored Sibling Function (Proves set_local_events triggers ZERO callbacks outside target_code!)
def unmonitored_sibling_kernel(n: int) -> int:
    total = 0
    for i in range(n):
        total += i * 3
    return total


# Exception-Raising Routine for Global RAISE + Localized PY_START / PY_RETURN Forensics
def guarded_agent_transaction(amount: int) -> str:
    if amount <= 0:
        raise ValueError(f"Non-positive transfer rejected: {amount}")
    return f"SETTLED_INR_{amount}"


# --- Execution Environment ---

TOOL_ID = acquire_free_tool_id("day270_pep669_engine")
ITERATIONS = 120_000

try:
    print(f"  [PEP 669 VM Slot] Acquired Tool ID={TOOL_ID} -> Active Name={mon.get_tool(TOOL_ID)!r}")

    # --- Diagnostic 1: Surgical set_local_events + Permanent Bytecode De-Instrumentation (DISABLE) ---
    print("\n--- Diagnostic 1: Surgical Local LINE Coverage + In-Place Bytecode DISABLE vs Restart ---")
    covered_lines: Set[int] = set()
    pep669_line_callbacks = 0

    def on_line_oneshot(code: types.CodeType, line_number: int) -> Any:
        nonlocal pep669_line_callbacks
        pep669_line_callbacks += 1
        covered_lines.add(line_number)
        # Returning DISABLE tells Python/instrumentation.c to rewrite this exact bytecode offset back to native!
        return mon.DISABLE

    mon.register_callback(TOOL_ID, EV.LINE, on_line_oneshot)
    mon.set_local_events(TOOL_ID, compute_rans_crc_workload.__code__, EV.LINE)

    # First, call the unmonitored sibling -> MUST produce 0 callbacks!
    _ = unmonitored_sibling_kernel(5_000)
    callbacks_after_sibling = pep669_line_callbacks

    # Now execute 120,000 iterations of the monitored target kernel!
    t0 = time.perf_counter_ns()
    pep669_result = compute_rans_crc_workload(ITERATIONS)
    pep669_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
    callbacks_run1 = pep669_line_callbacks

    # Second run while bytecode offsets remain DISABLED -> fires ZERO callbacks!
    _ = compute_rans_crc_workload(ITERATIONS)
    callbacks_run2_disabled = pep669_line_callbacks - callbacks_run1

    # Re-arm all DISABLED bytecode offsets globally via restart_events() -> fires once per line again!
    mon.restart_events()
    _ = compute_rans_crc_workload(50)
    callbacks_after_restart = pep669_line_callbacks - callbacks_run1

    mon.set_local_events(TOOL_ID, compute_rans_crc_workload.__code__, 0)
    mon.register_callback(TOOL_ID, EV.LINE, None)

    print(f"  → Unmonitored Sibling Callbacks  : {callbacks_after_sibling} (Strictly isolated to target PyCodeObject!)")
    print(
        f"  → Run #1 (120,000 iters) Fires   : {callbacks_run1} total LINE callbacks "
        f"(Covered unique lines: {sorted(covered_lines)})"
    )
    print(f"  → Run #2 (Bytecode DISABLED)     : {callbacks_run2_disabled} callbacks (100% native de-instrumented speed!)")
    print(f"  → Post-restart_events() Re-Arm   : {callbacks_after_restart} callbacks re-fired cleanly!")


    # --- Diagnostic 2: Head-to-Head Wall-Clock Benchmark (Native vs PEP 669 DISABLE vs Legacy sys.settrace) ---
    print("\n--- Diagnostic 2: Empirical Wall-Clock Audit (Native vs PEP 669 DISABLE vs Legacy sys.settrace) ---")
    # 1. Pure Native Uninstrumented Baseline
    t_nat = time.perf_counter_ns()
    native_result = compute_rans_crc_workload(ITERATIONS)
    native_ms = (time.perf_counter_ns() - t_nat) / 1_000_000.0

    # 2. Legacy sys.settrace() Line Coverage (Must fire Python callback on EVERY loop line iteration!)
    legacy_lines: Set[int] = set()
    legacy_line_callbacks = 0

    def legacy_trace_hook(frame: types.FrameType, event: str, arg: Any) -> Any:
        nonlocal legacy_line_callbacks
        if frame.f_code is not compute_rans_crc_workload.__code__:
            return None
        if event == "line":
            legacy_line_callbacks += 1
            legacy_lines.add(frame.f_lineno)
        return legacy_trace_hook

    sys.settrace(legacy_trace_hook)
    t_leg = time.perf_counter_ns()
    try:
        legacy_result = compute_rans_crc_workload(ITERATIONS)
    finally:
        sys.settrace(None)
    legacy_ms = (time.perf_counter_ns() - t_leg) / 1_000_000.0

    assert native_result == pep669_result == legacy_result
    assert covered_lines == legacy_lines

    print(f"  → Pure Native CPython Baseline   : {native_ms:7.2f} ms | Callbacks: 0")
    print(f"  → PEP 669 sys.monitoring+DISABLE : {pep669_ms:7.2f} ms | Callbacks: {callbacks_run1:,}")
    print(f"  → Legacy sys.settrace() Coverage : {legacy_ms:7.2f} ms | Callbacks: {legacy_line_callbacks:,}")
    print(
        f"  → Measured PEP 669 Speedup       : {legacy_ms / max(0.01, pep669_ms):.1f}x faster than sys.settrace() "
        f"with 100% identical coverage ({len(covered_lines)} lines)!"
    )


    # --- Diagnostic 3: Unified Local PY_START/PY_RETURN + Global RAISE Exception Lifecycle Telemetry ---
    print("\n--- Diagnostic 3: Unified PY_START / PY_RETURN & Global RAISE Lifecycle Forensics ---")
    lifecycle_trace: List[Tuple[str, str, Any]] = []
    target_tx_code = guarded_agent_transaction.__code__

    def on_py_start(code: types.CodeType, offset: int) -> None:
        lifecycle_trace.append(("PY_START", code.co_name, f"bc_offset={offset}"))

    def on_py_return(code: types.CodeType, offset: int, retval: Any) -> None:
        lifecycle_trace.append(("PY_RETURN", code.co_name, retval))

    def on_global_raise(code: types.CodeType, offset: int, exc: BaseException) -> None:
        # Global RAISE fires for exceptions -> filter surgically to our target code object!
        if code is target_tx_code:
            lifecycle_trace.append(("RAISE", code.co_name, f"{type(exc).__name__}({exc})"))

    mon.register_callback(TOOL_ID, EV.PY_START, on_py_start)
    mon.register_callback(TOOL_ID, EV.PY_RETURN, on_py_return)
    mon.register_callback(TOOL_ID, EV.RAISE, on_global_raise)

    # Local events strictly on target_tx_code + global RAISE event
    mon.set_local_events(TOOL_ID, target_tx_code, EV.PY_START | EV.PY_RETURN)
    mon.set_events(TOOL_ID, EV.RAISE)

    try:
        _ = guarded_agent_transaction(25_000)
        try:
            _ = guarded_agent_transaction(-500)
        except ValueError:
            pass
    finally:
        mon.set_local_events(TOOL_ID, target_tx_code, 0)
        mon.set_events(TOOL_ID, 0)
        mon.register_callback(TOOL_ID, EV.PY_START, None)
        mon.register_callback(TOOL_ID, EV.PY_RETURN, None)
        mon.register_callback(TOOL_ID, EV.RAISE, None)

    for idx, (ev_name, fn_name, detail) in enumerate(lifecycle_trace, start=1):
        print(f"  → Event #{idx} | {ev_name:<9} | {fn_name}() -> {detail}")

finally:
    # Always clear events and release the PEP 669 tool slot cleanly
    mon.set_events(TOOL_ID, 0)
    mon.free_tool_id(TOOL_ID)

print(
    "\nStatus: Python fundamentals verified. PEP 669 sys.monitoring local events, bytecode DISABLE patching, and RAISE telemetry complete."
)
