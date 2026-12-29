# Phase 3, Master Day 274: Python Fundamentals - ob_refcnt/PEP 683 Immortal Objects, Cyclic gc, PEP 442 & weakref
import gc
import sys
import weakref
from typing import Any, List

print("--- Booting CPython ob_refcnt, PEP 683 Immortalization, Cyclic GC & weakref Forensics Engine ---")
print(f"  [CPython Runtime] Python {sys.version.split()[0]} | Live GC Thresholds: {gc.get_threshold()} | Counts: {gc.get_count()}")


# --- Diagnostic 1: sys.getrefcount() Deltas, gc.is_tracked() Tuple Optimization & PEP 683 Immortal Objects ---
print("\n--- Diagnostic 1: ob_refcnt Alias Deltas, gc.is_tracked() & PEP 683 Immortal Singletons ---")


class RefProbe:
    pass


probe = RefProbe()
rc_base = sys.getrefcount(probe)
alias = probe
rc_aliased = sys.getrefcount(probe)
del alias
rc_restored = sys.getrefcount(probe)
print(
    f"  → Mutable Object refcount Delta  : base={rc_base} -> +alias={rc_aliased} (delta={rc_aliased - rc_base:+d}) "
    f"-> del={rc_restored}"
)

# PEP 683 (Python 3.12+): Immortal singletons never mutate ob_refcnt under aliasing!
rc_none_before = sys.getrefcount(None)
pinned_none_refs = [None] * 1_000
rc_none_after = sys.getrefcount(None)
is_immortal_none = (rc_none_after == rc_none_before)
del pinned_none_refs
print(
    f"  → PEP 683 Immortal None Check    : before={rc_none_before:,} | after +1,000 aliases={rc_none_after:,} "
    f"| Zero Refcount Churn? {is_immortal_none}"
)

# CPython Cyclic-GC Tracking Optimization: immutable-only tuples are untracked to save sweep time!
pure_immutable_tuple = tuple([1, "INTMOSAIC", 3.14])
container_tuple = (1, "INTMOSAIC", [])
gc.collect()
print(
    f"  → gc.is_tracked() Tuple Audit    : pure_primitives={gc.is_tracked(pure_immutable_tuple)} "
    f"| with_mutable_list={gc.is_tracked(container_tuple)}"
)


# --- Diagnostic 2: Strong Reference Cycle Leak vs weakref.ref Instant Refcount Reclamation ---
print("\n--- Diagnostic 2: Strong Reference Cycle (gc.get_referents) vs Weak Back-Pointer ---")


class StrongCycleNode:
    def __init__(self, name: str):
        self.name = name
        self.peer: Any = None


class ParentNode:
    def __init__(self, name: str):
        self.name = name
        self.child: Any = None


class ChildNode:
    def __init__(self, name: str, parent: ParentNode):
        self.name = name
        self.parent_ref = weakref.ref(parent)  # Breaks ownership cycle cleanly!


# 2A. Strong Cycle Island: invisible to pure reference counting!
node_a = StrongCycleNode("NODE_A")
node_b = StrongCycleNode("NODE_B")
node_a.peer = node_b
node_b.peer = node_a
referent_types = [type(r).__name__ for r in gc.get_referents(node_a)]
weak_a = weakref.ref(node_a)
weak_b = weakref.ref(node_b)

gc.collect()
gc.disable()
try:
    del node_a, node_b
    alive_without_gc = (weak_a() is not None, weak_b() is not None)
    collected_objs = gc.collect()
    alive_after_gc = (weak_a() is not None, weak_b() is not None)
finally:
    gc.enable()

print(f"  → gc.get_referents(node_a)       : {referent_types} (tp_traverse exposes __dict__ cycle edge)")
print(
    f"  → Strong Cycle Alive (No GC)?    : {alive_without_gc} (Leaked by refcounting!) "
    f"-> Post gc.collect()={alive_after_gc} (Collected {collected_objs} objs!)"
)

# 2B. Weak Back-Pointer Pair: freed INSTANTLY with zero cyclic GC pause!
parent = ParentNode("PARENT_0")
child = ChildNode("CHILD_0", parent)
parent.child = child
weak_parent = weakref.ref(parent)
weak_child = weakref.ref(child)

gc.disable()
try:
    del parent, child
    alive_acyclic = (weak_parent() is not None, weak_child() is not None)
finally:
    gc.enable()

print(f"  → Weak-Ref Pair Alive (No GC)?   : {alive_acyclic} (Reclaimed synchronously via ob_refcnt == 0!)")


# --- Diagnostic 3: PEP 442 Safe Cycle Finalization, Resurrection Guard & weakref.finalize ---
print("\n--- Diagnostic 3: PEP 442 __del__ Resurrection Guard (gc.is_finalized) & weakref.finalize ---")
del_fire_log: List[str] = []
resurrected_pool: List[Any] = []


class LazarusCycleNode:
    def __init__(self, tag: str):
        self.tag = tag
        self.self_ref: Any = self  # Direct self-cycle containing __del__!

    def __del__(self) -> None:
        del_fire_log.append(self.tag)
        resurrected_pool.append(self)


laz = LazarusCycleNode("LAZ_274")
del laz
gc.collect()

revived = resurrected_pool[0]
finalized_flag = gc.is_finalized(revived)
uncollectable_garbage = len(gc.garbage)

# Break cycle and drop final strong ref -> PEP 442 MUST NOT invoke __del__ a second time!
revived.self_ref = None
del revived
resurrected_pool.clear()
gc.collect()
print(
    f"  → PEP 442 Resurrection Audit     : gc.is_finalized()={finalized_flag} | "
    f"Total __del__ Invocations={len(del_fire_log)} (At-Most-Once!) | gc.garbage={uncollectable_garbage}"
)

# Safer Cycle-Free Alternative: weakref.finalize (supports .alive & explicit .detach())
finalize_events: List[str] = []


class ManagedBufferHandle:
    def __init__(self, handle_id: str):
        self.handle_id = handle_id


handle_active = ManagedBufferHandle("DMA_SLOT_07")
handle_detached = ManagedBufferHandle("DMA_SLOT_08")

fin_active = weakref.finalize(handle_active, finalize_events.append, f"RELEASED:{handle_active.handle_id}")
fin_detached = weakref.finalize(handle_detached, finalize_events.append, f"RELEASED:{handle_detached.handle_id}")

alive_before_del = fin_active.alive
fin_detached.detach()  # Disarm cleanup cleanly (e.g., after manual close!)
del handle_active, handle_detached
gc.collect()

print(
    f"  → weakref.finalize Telemetry     : before_del.alive={alive_before_del} | "
    f"after_del.alive={fin_active.alive} | Events={finalize_events} (Detached hook suppressed!)"
)


# --- Diagnostic 4: Auto-Evicting WeakValueDictionary Cache & Live GC Generational Telemetry ---
print("\n--- Diagnostic 4: WeakValueDictionary Auto-Evicting Cache & GC Generation Stats ---")


class TensorShardDescriptor:
    def __init__(self, shard_id: str, size_mb: int):
        self.shard_id = shard_id
        self.size_mb = size_mb


shard_cache: "weakref.WeakValueDictionary[str, TensorShardDescriptor]" = weakref.WeakValueDictionary()
owner_a = TensorShardDescriptor("HBM4E_SHARD_A", 4096)
owner_b = TensorShardDescriptor("HBM4E_SHARD_B", 4096)
shard_cache["A"] = owner_a
shard_cache["B"] = owner_b
keys_while_owned = sorted(shard_cache.keys())

del owner_a  # Drop sole strong owner of Shard A -> cache self-evicts immediately!
keys_after_drop = sorted(shard_cache.keys())

stats = gc.get_stats()
print(f"  → WeakValueDictionary Lifecycle  : owned={keys_while_owned} -> after del owner_a={keys_after_drop}")
print(f"  → Live GC Generations Tracked    : {len(stats)} gen(s) | Collections per gen: {[s['collections'] for s in stats]}")

print(
    "\nStatus: Python fundamentals verified. ob_refcnt/PEP 683 immortality, cyclic GC, PEP 442 guards, and weakref ownership complete."
)
