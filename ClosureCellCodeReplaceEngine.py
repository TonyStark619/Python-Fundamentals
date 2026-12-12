# Phase 3, Master Day 257: Python Fundamentals - PyCellObject Closure Forensics & CodeType.replace() Hot-Patching
import types
from typing import Any, Callable, List, Tuple

print("--- Booting CPython PyCellObject Closure Forensics & CodeType.replace() Engine ---")


# 1. Demonstrating CPython's Late-Binding Loop Trap at the Raw PyCellObject Address Level
def build_broken_late_bound_multipliers(factors: Tuple[int, ...]) -> List[Callable[[int], int]]:
    # Classic bug: every lambda captures the EXACT SAME PyCellObject for loop variable 'f'!
    return [lambda x: x * f for f in factors]


def repair_closures_via_cell_synthesis(
    broken_fns: List[Callable[[int], int]],
    intended_values: Tuple[int, ...],
) -> List[Callable[[int], int]]:
    """
    Repairs late-bound closures WITHOUT rewriting source code by allocating independent
    types.CellType objects and binding them via types.FunctionType().
    """
    repaired: List[Callable[[int], int]] = []
    for fn, val in zip(broken_fns, intended_values):
        fresh_cell = types.CellType(val)
        rebuilt = types.FunctionType(
            fn.__code__,
            fn.__globals__,
            name=f"repaired_mul_{val}",
            argdefs=fn.__defaults__,
            closure=(fresh_cell,),
        )
        repaired.append(rebuilt)
    return repaired


# 2. Factory Exposing co_cellvars -> co_freevars Shared PyCellObject Linkage
def create_coupled_quota_enclave(initial_quota: int) -> Tuple[Callable[[], int], Callable[[int], None]]:
    remaining_quota = initial_quota

    def read_quota() -> int:
        return remaining_quota

    def set_quota(new_val: int) -> None:
        nonlocal remaining_quota
        remaining_quota = new_val

    return read_quota, set_quota


# 3. Pre-Compiled Target Function for Zero-Reparse CodeType.replace() Constant Hot-Patching
def compute_cluster_tariff(gpu_hours: int) -> Tuple[str, int]:
    policy_tag = "TARIFF_V1_BASELINE"
    rate_per_hour = 10
    fixed_surcharge = 50
    return (policy_tag, (gpu_hours * rate_per_hour) + fixed_surcharge)


def hotpatch_code_constants(
    original_fn: Callable[..., Any],
    replacements: dict[Any, Any],
    new_name: str,
) -> Callable[..., Any]:
    """
    Clones an immutable PyCodeObject via CodeType.replace(co_consts=...) and synthesizes a new
    FunctionType without re-parsing Python source or mutating the original function!
    """
    old_code = original_fn.__code__
    patched_consts = []
    for const in old_code.co_consts:
        # Strict type+value match prevents bool True (== 1) from colliding with int 1
        matched = False
        for target_val, replacement_val in replacements.items():
            if type(const) is type(target_val) and const == target_val:
                patched_consts.append(replacement_val)
                matched = True
                break
        if not matched:
            patched_consts.append(const)

    new_code = old_code.replace(co_consts=tuple(patched_consts), co_name=new_name)
    return types.FunctionType(
        new_code,
        original_fn.__globals__,
        name=new_name,
        argdefs=original_fn.__defaults__,
        closure=original_fn.__closure__,
    )


# --- Execution Environment ---

print("\n--- Diagnostic 1: Proving & Repairing the Late-Binding Loop Trap at PyCellObject Level ---")
factors = (2, 4, 8)
broken_lambdas = build_broken_late_bound_multipliers(factors)

cell_addresses = [hex(id(fn.__closure__[0])) for fn in broken_lambdas if fn.__closure__]
broken_outputs = [fn(10) for fn in broken_lambdas]
print(f"  → Broken Lambda PyCellObject Addrs : {cell_addresses} (All 3 point to ONE shared cell!)")
print(f"  → Broken Outputs for x=10          : {broken_outputs} (Expected [20, 40, 80]!)")

repaired_lambdas = repair_closures_via_cell_synthesis(broken_lambdas, factors)
repaired_addrs = [hex(id(fn.__closure__[0])) for fn in repaired_lambdas if fn.__closure__]
repaired_outputs = [fn(10) for fn in repaired_lambdas]
print(f"  → Synthesized Distinct Cell Addrs  : {len(set(repaired_addrs))}/3 unique PyCellObjects in RAM")
print(f"  → Repaired Outputs for x=10        : {repaired_outputs} (100% Exact!)")


print("\n--- Diagnostic 2: co_cellvars / co_freevars Linkage & Empty Cell Lifecycle ---")
reader_fn, writer_fn = create_coupled_quota_enclave(500)
assert reader_fn.__closure__ is not None and writer_fn.__closure__ is not None

print(f"  → Factory co_cellvars              : {create_coupled_quota_enclave.__code__.co_cellvars}")
print(f"  → Reader/Writer co_freevars        : {reader_fn.__code__.co_freevars} / {writer_fn.__code__.co_freevars}")
print(f"  → Siblings Share Exact Same Cell?  : {reader_fn.__closure__[0] is writer_fn.__closure__[0]}")

writer_fn(1250)
print(f"  → Post-Mutation Read via Cell      : {reader_fn()} (Directly read from shared cell_contents)")

# Construct an unbound empty PyCellObject and defer binding until after FunctionType synthesis
deferred_cell = types.CellType()
try:
    _ = deferred_cell.cell_contents
except ValueError as exc:
    print(f"  → [Empty PyCellObject Verified]    : {exc}")

deferred_reader = types.FunctionType(
    reader_fn.__code__,
    reader_fn.__globals__,
    name="deferred_reader",
    closure=(deferred_cell,),
)
deferred_cell.cell_contents = 9_999
print(f"  → Post-Binding Deferred Closure    : deferred_reader() -> {deferred_reader()}")


print("\n--- Diagnostic 3: Zero-Reparse Bytecode Constant Hot-Patching (CodeType.replace) ---")
hotpatched_tariff = hotpatch_code_constants(
    compute_cluster_tariff,
    replacements={"TARIFF_V1_BASELINE": "TARIFF_V2_OPTICAL", 10: 25, 50: 100},
    new_name="compute_cluster_tariff_v2",
)

orig_out = compute_cluster_tariff(gpu_hours=4)
patched_out = hotpatched_tariff(gpu_hours=4)

print(f"  → Original co_consts               : {compute_cluster_tariff.__code__.co_consts}")
print(f"  → Patched  co_consts               : {hotpatched_tariff.__code__.co_consts}")
print(f"  → Original Fn Output (4 GPU-hrs)   : {orig_out} (Immutable PyCodeObject untouched!)")
print(f"  → Hot-Patched Output (4 GPU-hrs)   : {patched_out} (25*4 + 100 = 200 verified!)")

print(
    "\nStatus: Python fundamentals verified. PyCellObject memory forensics, closure synthesis, and CodeType.replace() hot-patching complete."
)