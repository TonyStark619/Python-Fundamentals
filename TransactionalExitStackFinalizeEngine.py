# Phase 3, Master Day 245: Python Fundamentals - ExitStack LIFO Unwinding, pop_all() Transfer & weakref.finalize
import contextlib
import gc
import weakref
from typing import List, Tuple

print("--- Booting CPython Transactional ExitStack & weakref.finalize Lifecycle Engine ---")

EVENT_TRACE: List[str] = []


# 1. Simulated Hardware/Network Resource Context Manager with Optional Exception Suppression
class ManagedShardHandle:
    def __init__(self, shard_id: str, fail_on_open: bool = False, suppress_timeout: bool = False):
        self.shard_id = shard_id
        self.fail_on_open = fail_on_open
        self.suppress_timeout = suppress_timeout
        self.is_open = False

    def __enter__(self) -> "ManagedShardHandle":
        if self.fail_on_open:
            EVENT_TRACE.append(f"OPEN_FAIL:{self.shard_id}")
            raise ConnectionError(f"Handshake refused by shard '{self.shard_id}'")
        self.is_open = True
        EVENT_TRACE.append(f"OPEN:{self.shard_id}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.is_open = False
        EVENT_TRACE.append(f"CLOSE:{self.shard_id}(exc={exc_type.__name__ if exc_type else 'None'})")
        # Returning True inside __exit__ instructs ExitStack to suppress the exception down the chain!
        if self.suppress_timeout and exc_type is TimeoutError:
            EVENT_TRACE.append(f"SUPPRESSED:{self.shard_id}:TimeoutError")
            return True
        return False


# 2. Transactional Multi-Resource Session Using pop_all() Ownership Transfer + weakref.finalize Guard
class DistributedShardPool:
    def __init__(self, shard_specs: List[Tuple[str, bool]]):
        self.handles: List[ManagedShardHandle] = []

        # Local transactional ExitStack: automatically rolls back everything if ANY shard fails!
        with contextlib.ExitStack() as init_stack:
            for shard_id, should_fail in shard_specs:
                handle = init_stack.enter_context(ManagedShardHandle(shard_id, fail_on_open=should_fail))
                self.handles.append(handle)

            # Register a custom LIFO teardown callback executed before handles close
            init_stack.callback(lambda: EVENT_TRACE.append("CALLBACK:FLUSH_WAL_BUFFERS"))

            # ATOMIC OWNERSHIP TRANSFER:
            # All shards initialized cleanly -> move callbacks into a new persistent ExitStack!
            # The local 'init_stack' exits empty, keeping every handle alive after __init__ returns.
            self._owned_stack = init_stack.pop_all()

        # Cycle-safe, exactly-once fallback guard if the caller forgets to call pool.close()
        self._finalizer = weakref.finalize(self, self._owned_stack.close)

    def close(self) -> None:
        """Idempotent deterministic teardown via weakref.finalize() (guaranteed exactly once)."""
        self._finalizer()

    @property
    def is_alive(self) -> bool:
        return self._finalizer.alive


# --- Execution Environment ---

print("\n--- Diagnostic 1: Partial-Initialization Crash -> Automatic LIFO Rollback ---")
EVENT_TRACE.clear()
try:
    # Shard 0 and Shard 1 open cleanly; Shard 2 crashes mid-constructor!
    _broken_pool = DistributedShardPool([
        ("SHARD_00", False),
        ("SHARD_01", False),
        ("SHARD_02_CORRUPT", True),
    ])
except ConnectionError as exc:
    print(f"  → [Caught Init Fault] {exc}")
    print(f"  → Verified Strict LIFO Rollback Order : {EVENT_TRACE}")


print("\n--- Diagnostic 2: Successful Init -> pop_all() Ownership Transfer & weakref.finalize GC Guard ---")
EVENT_TRACE.clear()
live_pool = DistributedShardPool([
    ("SHARD_ALPHA", False),
    ("SHARD_BETA", False),
])

print(f"  → Post-__init__ Open Handles         : {[h.shard_id for h in live_pool.handles if h.is_open]}")
print(f"  → Finalizer Armed (is_alive)?        : {live_pool.is_alive}")

# Simulate a caller dropping the reference WITHOUT explicitly calling live_pool.close()!
del live_pool
gc.collect()
print(f"  → Automatic GC Finalizer Trace       : {EVENT_TRACE}")


print("\n--- Diagnostic 3: ExitStack __exit__ Exception-Suppression Chaining ---")
EVENT_TRACE.clear()
with contextlib.ExitStack() as chain_stack:
    # Outer handle sees NO exception if inner handle suppresses TimeoutError!
    chain_stack.enter_context(ManagedShardHandle("OUTER_GUARD", suppress_timeout=False))
    chain_stack.enter_context(ManagedShardHandle("INNER_TIMEOUT_ABSORBER", suppress_timeout=True))
    raise TimeoutError("Transient packet stall inside inner critical section")

print("  → Execution resumed cleanly outside 'with' block (TimeoutError absorbed by inner __exit__!)")
print(f"  → Propagation & Suppression Trace    : {EVENT_TRACE}")

print(
    "\nStatus: Python fundamentals verified. Dynamic LIFO rollback, pop_all() transfer, and weakref.finalize guards verified."
)