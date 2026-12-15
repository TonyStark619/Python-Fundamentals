# Phase 3, Master Day 260: Python Fundamentals - C libmpdec (_decimal) Signals, Traps & Async localcontext Isolation
import asyncio
import decimal
from decimal import Decimal
from typing import Dict, List, Tuple

print("--- Booting CPython C-Accelerated libmpdec (_decimal) Signal, Trap & Isolation Engine ---")


def verify_c_libmpdec_backend() -> bool:
    """Confirms CPython is executing the C libmpdec accelerator rather than pure-Python _pydecimal."""
    try:
        import _decimal  # type: ignore[import-not-found]
        return Decimal is _decimal.Decimal
    except ImportError:
        return False


async def run_isolated_precision_task(
    task_name: str,
    precision: int,
    rounding_mode: str,
    numerator: str,
    denominator: str,
    yield_steps: int,
) -> Tuple[str, int, str, str, bool]:
    """
    Executes inside a private decimal.localcontext() across multiple 'await asyncio.sleep(0)'
    context switches on the EXACT same OS thread to prove zero cross-coroutine context bleed.
    """
    with decimal.localcontext() as ctx:
        ctx.prec = precision
        ctx.rounding = rounding_mode
        ctx.clear_flags()

        observed_precs = set()
        observed_modes = set()
        quotient = Decimal(0)

        for _ in range(yield_steps):
            # Yield explicitly to force the event loop to interleave sibling coroutines!
            await asyncio.sleep(0)
            active = decimal.getcontext()
            observed_precs.add(active.prec)
            observed_modes.add(active.rounding)
            quotient = Decimal(numerator) / Decimal(denominator)

        inexact_flag = decimal.getcontext().flags[decimal.Inexact]
        assert observed_precs == {precision}, f"Precision bleed in {task_name}: {observed_precs}"
        assert observed_modes == {rounding_mode}, f"Rounding bleed in {task_name}: {observed_modes}"
        return (task_name, precision, rounding_mode, str(quotient), inexact_flag)


# --- Execution Environment ---

print(f"  [CPython C-Core] Native libmpdec (_decimal) Accelerator Active? : {verify_c_libmpdec_backend()}")

print("\n--- Diagnostic 1: IEEE-754 Binary Float Forensics vs Exact Base-10 Accumulation ---")
exact_float_representation = Decimal.from_float(0.1)
float_accum = 0.0
dec_accum = Decimal("0.00")
for _ in range(10_000):
    float_accum += 0.07
    dec_accum += Decimal("0.07")

print(f"  → Exact IEEE-754 float(0.1) in RAM : {exact_float_representation}")
print(f"  → 10,000 x 0.07 (Binary float)     : {float_accum:.15f} (Silent drift: {float_accum - 700.0:+.2e})")
print(f"  → 10,000 x 0.07 (libmpdec Decimal) : {dec_accum} (Zero binary representation error!)")


print("\n--- Diagnostic 2: Sticky C Signal Registers (ctx.flags) vs Hard Trap Escalation (ctx.traps) ---")
with decimal.localcontext() as ctx:
    ctx.prec = 12
    ctx.clear_flags()

    # Non-terminating division flips sticky hardware-style C status registers without raising
    val_third = Decimal("1") / Decimal("3")
    active_signals = [sig.__name__ for sig, is_set in ctx.flags.items() if is_set]
    print(f"  → 1 / 3 (Default Soft Signals)     : {val_third} | Sticky C Flags Set: {active_signals}")

    # Arm hard C-level traps for ANY silent precision loss (Inexact / Rounded)
    ctx.traps[decimal.Inexact] = True
    ctx.traps[decimal.Rounded] = True
    ctx.clear_flags()

    # Exact base-10 division passes with zero trap!
    exact_div = Decimal("10.00") / Decimal("4")
    exact_quant = Decimal("42.500").quantize(Decimal("0.01"))
    print(f"  → Armed Inexact Trap | Exact 10/4  : {exact_div} | Exact Quantize(42.500): {exact_quant} (Passed!)")

    # Non-terminating division triggers hard C libmpdec exception IMMEDIATELY
    try:
        _ = Decimal("10.00") / Decimal("3")
    except decimal.Inexact as exc:
        print(f"  → [C Trap Blocked 10/3]            : {type(exc).__name__} caught before silent truncation!")

    # Lossy cent-rounding inside .quantize() is also caught deterministically
    try:
        _ = Decimal("12.345").quantize(Decimal("0.01"))
    except decimal.Inexact as exc:
        print(f"  → [C Trap Blocked Lossy Quantize]  : {type(exc).__name__} caught on 12.345 -> 0.01!")


print("\n--- Diagnostic 3: Statistical Rounding-Bias Audit (ROUND_HALF_UP vs Banker's ROUND_HALF_EVEN) ---")
# 1,000 exact half-cent midpoints: 0.005, 0.015, 0.025, ..., 9.995
midpoints: List[Decimal] = [Decimal(f"{cents}.5") / Decimal("100") for cents in range(1_000)]
exact_true_sum = sum(midpoints, Decimal("0"))

with decimal.localcontext() as ctx:
    ctx.rounding = decimal.ROUND_HALF_UP
    half_up_sum = sum((m.quantize(Decimal("0.01")) for m in midpoints), Decimal("0"))

    ctx.rounding = decimal.ROUND_HALF_EVEN
    banker_sum = sum((m.quantize(Decimal("0.01")) for m in midpoints), Decimal("0"))

print(f"  → Exact True Sum (1,000 Midpoints) : ${exact_true_sum}")
print(f"  → ROUND_HALF_UP Total              : ${half_up_sum} (Systematic Bias: ${half_up_sum - exact_true_sum:+.2f}!)")
print(f"  → ROUND_HALF_EVEN (Banker's) Total : ${banker_sum} (Systematic Bias: ${banker_sum - exact_true_sum:+.2f}!)")


print("\n--- Diagnostic 4: Concurrent asyncio Task Isolation via PEP 567-Backed localcontext() ---")
async def verify_concurrent_contexts() -> None:
    results = await asyncio.gather(
        run_isolated_precision_task("TASK_LOW_FLOOR", 6, decimal.ROUND_FLOOR, "10", "3", yield_steps=5),
        run_isolated_precision_task("TASK_HIGH_CEIL", 22, decimal.ROUND_CEILING, "10", "3", yield_steps=5),
        run_isolated_precision_task("TASK_EXACT_DIV", 10, decimal.ROUND_HALF_EVEN, "9", "4", yield_steps=5),
    )
    for name, prec, mode, out, inexact in results:
        print(f"  → {name:<15} | prec={prec:2d} | mode={mode:<15} | out={out:<24} | InexactFlag={inexact}")

asyncio.run(verify_concurrent_contexts())

print(
    "\nStatus: Python fundamentals verified. C libmpdec signal/trap registers, Banker's rounding, and async localcontext isolation complete."
)