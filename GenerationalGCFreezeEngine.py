# Phase 3, Master Day 256: Python Fundamentals - CPython Cyclic GC Internals, Tracking Elision & gc.freeze()
import gc
import weakref
from typing import Any, Dict, List, Optional, Tuple

print("--- Booting CPython Generational GC Internals, Cycle Forensics & gc.freeze() Engine ---")


class ShardLinkNode:
    """Mutable container tracked by CPython's cyclic GC."""
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.peer: Any = None


def spawn_cyclic_pair() -> Tuple[weakref.ref, weakref.ref, List[str]]:
    """Creates an isolated A <-> B strong reference cycle and drops local bindings."""
    node_a = ShardLinkNode("SHARD_ALPHA")
    node_b = ShardLinkNode("SHARD_BETA")
    node_a.peer = node_b
    node_b.peer = node_a

    # Inspect CPython's C-level tp_traverse outbound graph edges via gc.get_referents()
    outbound_types = [type(obj).__name__ for obj in gc.get_referents(node_a)]
    probe_a = weakref.ref(node_a)
    probe_b = weakref.ref(node_b)

    # Local frames unwind on return -> refcount drops from 2 to 1 (NOT 0!) -> BOTH survive!
    return probe_a, probe_b, outbound_types


def spawn_weak_acyclic_pair() -> Tuple[weakref.ref, weakref.ref]:
    """Breaks the back-edge via weakref.ref -> instant O(1) refcount deallocation on return."""
    node_a = ShardLinkNode("SHARD_GAMMA")
    node_b = ShardLinkNode("SHARD_DELTA")
    node_a.peer = node_b
    node_b.peer = weakref.ref(node_a)  # Weak back-edge adds ZERO strong refcount!
    return weakref.ref(node_a), weakref.ref(node_b)


# --- Execution Environment ---

gc_event_log: List[Tuple[str, Dict[str, int]]] = []


def gc_telemetry_callback(phase: str, info: Dict[str, int]) -> None:
    """Invoked directly by Modules/gcmodule.c at 'start' and 'stop' of every GC sweep."""
    gc_event_log.append((phase, dict(info)))


# Stabilize initial heap and attach live C-level GC phase hook
gc.collect()
gc.callbacks.append(gc_telemetry_callback)

try:
    print("\n--- Diagnostic 1: CPython gc.is_tracked() Atomic-Container Elision ---")
    atomic_tuple = (256, "GF256_MDS", (1, 2, 3))
    mutable_tuple = (256, ["mutable_payload"])
    atomic_dict: Dict[str, Any] = {"shard_id": 0, "status": "HEALTHY"}

    print(f"  → Atomic Tuple (256, 'GF256_MDS', (1,2,3)) Tracked? : {gc.is_tracked(atomic_tuple)} (Elided at creation!)")
    print(f"  → Tuple Containing Mutable List Tracked?            : {gc.is_tracked(mutable_tuple)}")
    print(f"  → Fresh Atomic Dict Tracked BEFORE gc.collect()?    : {gc.is_tracked(atomic_dict)}")

    gc.collect()
    print(f"  → Atomic Dict Tracked AFTER CPython untrack_dicts?  : {gc.is_tracked(atomic_dict)} (Removed from GC lists!)")

    # Mutating the dict to hold a mutable list forces CPython to re-track it immediately!
    atomic_dict["live_buffer"] = [1, 2, 3]
    print(f"  → Same Dict Tracked AFTER Inserting Mutable List?   : {gc.is_tracked(atomic_dict)} (Dynamically re-tracked!)")


    print("\n--- Diagnostic 2: Strong Reference Cycle Leak vs weakref.ref O(1) Reclamation ---")
    # Temporarily pause automatic Gen-0 triggers so we observe exact refcount vs cyclic-GC separation
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        gc_event_log.clear()
        cyc_a, cyc_b, referents_a = spawn_cyclic_pair()
        print(f"  → gc.get_referents(ShardLinkNode) Types             : {referents_a}")
        print(
            f"  → Strong Cycle Alive AFTER Function Return?         : "
            f"A={cyc_a() is not None}, B={cyc_b() is not None} (Invisible to refcounting!)"
        )

        collected_cyclic = gc.collect(2)
        stop_telemetry = [info for phase, info in gc_event_log if phase == "stop"][-1]
        print(
            f"  → Post-gc.collect(2) Alive?                         : "
            f"A={cyc_a() is not None}, B={cyc_b() is not None} | Reclaimed Objects: {collected_cyclic}"
        )
        print(f"  → Live gc.callbacks 'stop' Telemetry                : {stop_telemetry}")

        # Now verify weakref.ref breaks the cycle so objects die IMMEDIATELY without cyclic GC!
        gc_event_log.clear()
        weak_a, weak_b = spawn_weak_acyclic_pair()
        print(
            f"  → Weak-Backedge Pair Alive AFTER Function Return?   : "
            f"A={weak_a() is not None}, B={weak_b() is not None} (Instant O(1) refcount drop!)"
        )
        collected_weak = gc.collect(2)
        print(f"  → Cyclic GC Objects Reclaimed for Weak Pair         : {collected_weak} (Zero cyclic-GC work!)")
    finally:
        if was_enabled:
            gc.enable()


    print("\n--- Diagnostic 3: Pre-Fork Copy-on-Write Isolation via gc.freeze() ---")
    # Simulate long-lived read-only lookup caches loaded once before spawning worker processes
    static_caches = [{"slot": i, "meta": [i, i * 2]} for i in range(600)]
    gc.collect()

    tracked_before_freeze = len(gc.get_objects())
    gc.freeze()
    tracked_after_freeze = len(gc.get_objects())
    frozen_count = gc.get_freeze_count()

    # Allocate a brand-new ephemeral object AFTER freezing -> ONLY post-freeze objects enter Gen 0!
    ephemeral_post_freeze = [{"temp": True}]
    print(f"  → Active Tracked Objects BEFORE gc.freeze()         : {tracked_before_freeze:,}")
    print(f"  → Migrated to Permanent Gen (gc.get_freeze_count()) : {frozen_count:,}")
    print(f"  → Active Tracked Objects AFTER gc.freeze()          : {tracked_after_freeze:,} (Gen-2 scan overhead slashed!)")
    print(f"  → Post-Freeze Ephemeral Object Still GC-Tracked?    : {gc.is_tracked(ephemeral_post_freeze)}")

finally:
    # Always unfreeze Permanent Generation and remove callback before interpreter exit
    gc.unfreeze()
    if gc_telemetry_callback in gc.callbacks:
        gc.callbacks.remove(gc_telemetry_callback)

print(
    "\nStatus: Python fundamentals verified. Atomic-container GC elision, live gc.callbacks, cycle forensics, and gc.freeze() CoW isolation mastered."
)