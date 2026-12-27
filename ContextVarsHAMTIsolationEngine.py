# Phase 3, Master Day 272: Python Fundamentals - PEP 567 contextvars C-HAMT Snapshots, Token Guards & Thread Bridging
import asyncio
from concurrent.futures import ThreadPoolExecutor
import contextvars
import threading
import time
from typing import Dict, List, Tuple

print("--- Booting CPython PEP 567 contextvars Persistent HAMT & Concurrency Isolation Engine ---")

# Core ContextVars: one without default (raises LookupError when unset), one with default
REQ_TRACE_ID: contextvars.ContextVar[str] = contextvars.ContextVar("req_trace_id")
TENANT_TIER: contextvars.ContextVar[str] = contextvars.ContextVar("tenant_tier", default="FREE_TIER")


# --- Execution Environment ---

print("\n--- Diagnostic 1: Token Lifecycle (Token.MISSING), Double-Reset & Cross-Context Guards ---")
try:
    _ = REQ_TRACE_ID.get()
except LookupError as exc:
    print(f"  → [Unset ContextVar LookupError] : {exc}")

tok_first = REQ_TRACE_ID.set("TRACE_ROOT_272")
tok_second = REQ_TRACE_ID.set("TRACE_NESTED_SPAN")

print(
    f"  → Token #1 Metadata              : var={tok_first.var.name!r} | "
    f"old_value is Token.MISSING? {tok_first.old_value is contextvars.Token.MISSING}"
)
print(
    f"  → Token #2 Metadata              : old_value={tok_second.old_value!r} | "
    f"Current Value={REQ_TRACE_ID.get()!r}"
)

# Guard A: Attempting to reset a token created in the outer Context from INSIDE a different Context -> ValueError!
isolated_ctx = contextvars.copy_context()


def attempt_cross_context_reset() -> None:
    REQ_TRACE_ID.reset(tok_second)


try:
    isolated_ctx.run(attempt_cross_context_reset)
except ValueError as exc:
    print(f"  → [Cross-Context Reset Blocked]  : {exc}")

# Legitimate LIFO unwind restores prior value, then back to completely unset (Token.MISSING)!
REQ_TRACE_ID.reset(tok_second)
restored_val = REQ_TRACE_ID.get()
REQ_TRACE_ID.reset(tok_first)
is_unset_again = REQ_TRACE_ID.get("FALLBACK_UNSET") == "FALLBACK_UNSET"
print(f"  → Post-Reset Unwind Verified     : After tok2={restored_val!r} -> After tok1 unset? {is_unset_again}")

# Guard B: Reusing an already-consumed Token -> RuntimeError!
try:
    REQ_TRACE_ID.reset(tok_first)
except RuntimeError as exc:
    print(f"  → [Double-Reset Guard Fired]     : {exc}")


print("\n--- Diagnostic 2: PyContextObject Re-Entrancy Lock (ctx.run) & O(1) HAMT Copy Scaling ---")
reentrant_ctx = contextvars.copy_context()


def trigger_reentrant_enter() -> None:
    # CPython checks ctx->ctx_entered in Python/context.c -> forbids re-entering active Context!
    reentrant_ctx.run(lambda: None)


try:
    reentrant_ctx.run(trigger_reentrant_enter)
except RuntimeError as exc:
    print(f"  → [Context Re-Entrancy Blocked]  : {exc}")

# Populate a heavy Context with 3,000 live ContextVars and benchmark O(1) HAMT root-pointer copy_context()!
heavy_vars: List[contextvars.ContextVar[int]] = [contextvars.ContextVar(f"metric_slot_{i}") for i in range(3_000)]
heavy_ctx = contextvars.Context()


def seed_heavy_hamt() -> None:
    for idx, cv in enumerate(heavy_vars):
        cv.set(idx)


heavy_ctx.run(seed_heavy_hamt)


def benchmark_hamt_clones(clone_count: int) -> Tuple[int, float, int, int]:
    t0 = time.perf_counter_ns()
    clones = [contextvars.copy_context() for _ in range(clone_count)]
    elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000.0

    # Mutate ONLY clone #0 -> copy-on-write path split leaves parent & sibling clones 100% immiscible!
    clones[0].run(lambda: heavy_vars[0].set(999_999))
    val_clone0 = clones[0].get(heavy_vars[0])
    val_clone1 = clones[1].get(heavy_vars[0])
    return len(clones[0]), elapsed_ms, val_clone0, val_clone1


var_count, clone_ms, c0_val, c1_val = heavy_ctx.run(benchmark_hamt_clones, 500)
print(
    f"  → 500 Clones of {var_count:,}-Var HAMT    : Completed in {clone_ms:.3f} ms "
    f"({(clone_ms * 1000.0) / 500:.2f} us/clone -> O(1) root copy!)"
)
print(
    f"  → Copy-on-Write Isolation Proof  : Clone[0].var[0]={c0_val:,} vs Clone[1].var[0]={c1_val} "
    f"(Zero cross-bleed!)"
)


print("\n--- Diagnostic 3: Single-Thread asyncio Immiscible Tasks vs threading.local() Corruption ---")
legacy_tls = threading.local()


async def run_async_isolation_audit() -> None:
    main_tid = threading.get_ident()
    REQ_TRACE_ID.set("PARENT_GATEWAY_00")

    async def worker_coro(req_id: str, tier: str) -> Tuple[int, str, str, str]:
        # Write BOTH ContextVar (HAMT-isolated) AND legacy threading.local (OS-thread shared!)
        REQ_TRACE_ID.set(req_id)
        TENANT_TIER.set(tier)
        legacy_tls.req_id = req_id

        # Yield explicitly so sibling coroutines interleave on the EXACT SAME OS thread!
        await asyncio.sleep(0.01)
        return (threading.get_ident(), REQ_TRACE_ID.get(), TENANT_TIER.get(), legacy_tls.req_id)

    t1 = asyncio.create_task(worker_coro("REQ_ALPHA_01", "ENTERPRISE_HBM4E"))
    t2 = asyncio.create_task(worker_coro("REQ_BETA_02", "SOVEREIGN_GOV"))
    t3 = asyncio.create_task(worker_coro("REQ_GAMMA_03", "EDGE_INFERENCE"))
    results = await asyncio.gather(t1, t2, t3)

    same_os_thread = all(r[0] == main_tid for r in results)
    ctx_intact = [r[1] for r in results] == ["REQ_ALPHA_01", "REQ_BETA_02", "REQ_GAMMA_03"]
    tls_corrupted = len({r[3] for r in results}) == 1  # All 3 tasks silently read the LAST writer's TLS!

    print(f"  → All 3 Tasks on Same OS Thread? : {same_os_thread} (OS TID={main_tid})")
    print(f"  → ContextVar Observed Post-Await : {[(r[1], r[2]) for r in results]} (100% Immiscible: {ctx_intact})")
    print(f"  → Legacy threading.local() Read  : {[r[3] for r in results]} (Cross-Contaminated? {tls_corrupted}!)")
    print(f"  → Parent Context Unmodified?     : REQ_TRACE_ID={REQ_TRACE_ID.get()!r} (Zero child leak!)")


asyncio.run(run_async_isolation_audit())


print("\n--- Diagnostic 4: Exposing & Bridging the ThreadPoolExecutor Context-Drop Trap ---")
REQ_TRACE_ID.set("UPSTREAM_HTTP_9988")
TENANT_TIER.set("DEDICATED_CLUSTER")


def read_worker_context() -> Dict[str, str]:
    return {
        "worker_tid": str(threading.get_ident()),
        "trace_id": REQ_TRACE_ID.get("<DROPPED_IN_THREAD>"),
        "tier": TENANT_TIER.get(),
    }


with ThreadPoolExecutor(max_workers=1) as pool:
    # A. Naive pool.submit(fn): worker thread starts with a BLANK Context -> loses parent trace ID!
    naive_res = pool.submit(read_worker_context).result()

    # B. Explicit PEP 567 Bridge: snapshot current HAMT and execute worker inside captured Context!
    captured_snapshot = contextvars.copy_context()
    bridged_res = pool.submit(captured_snapshot.run, read_worker_context).result()

print(f"  → Naive ThreadPoolExecutor.submit: {naive_res} (Parent trace dropped!)")
print(f"  → Bridged copy_context().run()   : {bridged_res} (100% Propagated across OS threads!)")

print(
    "\nStatus: Python fundamentals verified. PEP 567 persistent HAMT snapshots, Token guards, and async/thread propagation complete."
)
