# Phase 3, Master Day 276: Python Fundamentals - ast.NodeTransformer, symtable Scope Audit & PEP 659 Adaptive Specialization
import ast
import dis
import operator
import symtable
import sys
from typing import Any, Callable, Dict, List, Tuple

print("--- Booting CPython Compiler Frontend (ast / symtable) & PEP 659 Adaptive Bytecode Engine ---")

if sys.version_info < (3, 11):
    raise RuntimeError("PEP 659 adaptive bytecode inspection (dis adaptive=True) requires Python 3.11+.")


# 1. Compile-Time AST Constant Propagator, Arithmetic Folder & Dead-Branch Pruner
SAFE_BIN_OPS: Dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Pow: operator.pow,
    ast.LShift: operator.lshift,
    ast.BitXor: operator.xor,
}


class CompileTimeConstFolder(ast.NodeTransformer):
    """
    Rewrites an AST before CPython's bytecode compiler runs:
      1. Substitutes immutable known compile-time constants (eliminating LOAD_GLOBAL lookups).
      2. Folds pure constant BinOp trees bottom-up into single ast.Constant literals.
      3. Prunes dead 'if <const-false>:' branches completely out of the control-flow graph.
    """
    def __init__(self, known_consts: Dict[str, Any]):
        self.known_consts = known_consts
        self.folded_ops = 0
        self.pruned_branches = 0

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if isinstance(node.ctx, ast.Load) and node.id in self.known_consts:
            return ast.copy_location(ast.Constant(value=self.known_consts[node.id]), node)
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        op_fn = SAFE_BIN_OPS.get(type(node.op))
        if (
            op_fn is not None
            and isinstance(node.left, ast.Constant)
            and isinstance(node.right, ast.Constant)
            and type(node.left.value) in (int, float)
            and type(node.right.value) in (int, float)
        ):
            self.folded_ops += 1
            folded_val = op_fn(node.left.value, node.right.value)
            return ast.copy_location(ast.Constant(value=folded_val), node)
        return node

    def visit_If(self, node: ast.If) -> Any:
        self.generic_visit(node)
        if isinstance(node.test, ast.Constant):
            self.pruned_branches += 1
            surviving = node.body if bool(node.test.value) else node.orelse
            return surviving if surviving else [ast.copy_location(ast.Pass(), node)]
        return node


# --- Execution Environment ---

# Diagnostic 1: Compile-Time AST Rewriting & Bytecode Shrinkage Verification
print("\n--- Diagnostic 1: ast.NodeTransformer Compile-Time Constant Folding & Dead-Branch Pruning ---")

TARGET_KERNEL_SRC = """
def score_wafer_lot(wafers):
    stride = (TILE_SIZE * LANES) + (1 << SHIFT_BITS)
    if DEBUG_TRACE:
        audit_payload = wafers * 9999 + stride
        return audit_payload
    return (wafers * stride) + BASE_OFFSET
"""

KNOWN_CONFIG = {
    "TILE_SIZE": 64,
    "LANES": 16,
    "SHIFT_BITS": 8,
    "BASE_OFFSET": 276,
    "DEBUG_TRACE": False,
}

# Compile unoptimized AST directly (CPython MUST emit LOAD_GLOBAL + arithmetic + dead branch jumps!)
raw_tree = ast.parse(TARGET_KERNEL_SRC, filename="<raw_ast>")
raw_ns: Dict[str, Any] = dict(KNOWN_CONFIG)
exec(compile(raw_tree, "<raw_ast>", "exec"), raw_ns)
raw_fn = raw_ns["score_wafer_lot"]

# Transform AST with CompileTimeConstFolder -> fix_missing_locations -> compile!
opt_tree = ast.parse(TARGET_KERNEL_SRC, filename="<folded_ast>")
folder = CompileTimeConstFolder(KNOWN_CONFIG)
opt_tree = folder.visit(opt_tree)
ast.fix_missing_locations(opt_tree)
opt_ns: Dict[str, Any] = {}  # Notice ZERO globals needed at runtime!
exec(compile(opt_tree, "<folded_ast>", "exec"), opt_ns)
opt_fn = opt_ns["score_wafer_lot"]

raw_insns = list(dis.get_instructions(raw_fn))
opt_insns = list(dis.get_instructions(opt_fn))
parity_ok = all(raw_fn(w) == opt_fn(w) for w in range(1, 25))

print(
    f"  → AST Transforms Applied         : {folder.folded_ops} BinOp(s) folded | "
    f"{folder.pruned_branches} dead branch(es) pruned"
)
print(
    f"  → Emitted Bytecode Instructions  : Raw={len(raw_insns)} ops -> Folded={len(opt_insns)} ops "
    f"({(1.0 - len(opt_insns) / len(raw_insns)) * 100:.1f}% bytecode reduction!)"
)
print(f"  → Folded co_consts Pool          : {opt_fn.__code__.co_consts} (Computed stride 64*16 + 256 = 1280 at compile time!)")
print(f"  → Runtime Output Parity (24 lots): {parity_ok} | score_wafer_lot(10) = {opt_fn(10):,}")


# Diagnostic 2: CPython C-Compiler Symbol Table Scope & Closure Analysis (Python/symtable.c)
print("\n--- Diagnostic 2: symtable.symtable() C-Compiler Lexical Scope & Closure Forensics ---")

SCOPE_SAMPLE_SRC = """
import math
GLOBAL_CAP = 97

def outer_scheduler(seed):
    captured_budget = seed + GLOBAL_CAP
    local_only = 42

    def inner_worker(delta):
        nonlocal captured_budget
        captured_budget += delta
        return math.floor(captured_budget)

    return inner_worker
"""

root_symtab = symtable.symtable(SCOPE_SAMPLE_SRC, "<symtable_lab>", "exec")


def walk_symtable(table: symtable.SymbolTable, depth: int = 0) -> None:
    indent = "  " * depth
    kind = table.get_type()
    name = table.get_name()
    if kind == "function":
        fn_tab = table
        assert isinstance(fn_tab, symtable.Function)
        print(
            f"  → {indent}[{kind}:{name}] locals={fn_tab.get_locals()} | "
            f"frees={fn_tab.get_frees()} | globals={fn_tab.get_globals()}"
        )
        for sym in fn_tab.get_symbols():
            flags = [
                tag for tag, cond in (
                    ("LOCAL", sym.is_local()),
                    ("FREE", sym.is_free()),
                    ("GLOBAL", sym.is_global()),
                    ("PARAM", sym.is_parameter()),
                    ("ASSIGNED", sym.is_assigned()),
                )
                if cond
            ]
            print(f"      {indent}* {sym.get_name():<16} -> {', '.join(flags)}")
    for child in table.get_children():
        walk_symtable(child, depth + 1)


walk_symtable(root_symtab)


# Diagnostic 3: PEP 659 Live Adaptive Specializing Interpreter & Type-Feedback Re-Specialization
print("\n--- Diagnostic 3: PEP 659 Live Adaptive Specialization & Type-Feedback De-Optimization ---")

GLOBAL_BIAS = 5


class SlottedSensor:
    __slots__ = ("scale",)

    def __init__(self, scale: Any):
        self.scale = scale


def adaptive_hot_kernel(a: Any, b: Any, sensor: SlottedSensor) -> Any:
    return (a + b) + sensor.scale + GLOBAL_BIAS


def diff_specialized_opcodes(fn: Callable[..., Any]) -> List[Tuple[int, str, str]]:
    base = list(dis.get_instructions(fn, adaptive=False))
    adapt = list(dis.get_instructions(fn, adaptive=True))
    return [
        (b_ins.offset, b_ins.opname, a_ins.opname)
        for b_ins, a_ins in zip(base, adapt)
        if b_ins.opname != a_ins.opname
    ]


inline_cache_slots = sum(
    1 for ins in dis.get_instructions(adaptive_hot_kernel, show_caches=True) if ins.opname == "CACHE"
)
spec_cold = diff_specialized_opcodes(adaptive_hot_kernel)

# Warm up on pure (int, int, SlottedSensor(int)) -> PEP 659 quickens bytecode IN-PLACE!
int_sensor = SlottedSensor(3)
for i in range(250):
    _ = adaptive_hot_kernel(i, i + 1, int_sensor)
spec_after_int = diff_specialized_opcodes(adaptive_hot_kernel)

# Shift workload cleanly to floats -> PEP 659 inline caches re-specialize dynamically!
float_sensor = SlottedSensor(3.5)
for i in range(250):
    _ = adaptive_hot_kernel(float(i), 1.25, float_sensor)
spec_after_float = diff_specialized_opcodes(adaptive_hot_kernel)

print(f"  → Inline PEP 659 CACHE Entries   : {inline_cache_slots} inline cache slot(s) embedded in PyCodeObject")
print(f"  → Cold (0 Calls) Specializations : {spec_cold} (Unquickened generic bytecode)")
print("  → Warm (250 int Calls) Quickened :")
for off, orig_op, spec_op in spec_after_int:
    print(f"      * offset {off:3d}: {orig_op:<16} -> {spec_op}")
print("  → Post-Shift (250 float Calls)   :")
for off, orig_op, spec_op in spec_after_float:
    print(f"      * offset {off:3d}: {orig_op:<16} -> {spec_op}")

print(
    "\nStatus: Python fundamentals verified. AST constant folding, symtable scope audit, and PEP 659 live adaptive specialization complete."
)
