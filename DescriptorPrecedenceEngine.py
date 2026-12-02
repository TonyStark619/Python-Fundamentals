# Phase 3, Master Day 248: Python Fundamentals - PyObject_GenericGetAttr Precedence & PEP 487 __set_name__
from typing import Any, Callable, Optional

print("--- Booting CPython PyObject_GenericGetAttr Descriptor Precedence Engine ---")


# 1. TIER-1 INDEFEASIBLE DATA DESCRIPTOR (Defines __get__, __set__, and __delete__)
class BoundedTelemetryField:
    """
    Because this descriptor defines __set__ and __delete__, CPython classifies it as a
    Data Descriptor (Priority #1)—strictly outranking any colliding key inside instance.__dict__!
    """
    def __init__(self, min_val: float, max_val: float):
        self.min_val = min_val
        self.max_val = max_val
        self.public_name: str = ""
        self.backing_key: str = ""
        self.get_invocations: int = 0

    def __set_name__(self, owner: type, name: str) -> None:
        # PEP 487: Automatically invoked by type.__new__ during class construction
        self.public_name = name
        self.backing_key = f"_verified_{name}"
        print(f"  [PEP 487 __set_name__] Bound Data Descriptor '{owner.__name__}.{name}' -> slot '{self.backing_key}'")

    def __get__(self, instance: Optional[object], owner: Optional[type] = None) -> Any:
        if instance is None:
            return self  # Class-level access returns the descriptor object itself
        self.get_invocations += 1
        return instance.__dict__[self.backing_key]

    def __set__(self, instance: object, value: float) -> None:
        if not (self.min_val <= value <= self.max_val):
            raise ValueError(
                f"INVARIANT VIOLATION on '{self.public_name}': {value} outside [{self.min_val}, {self.max_val}]"
            )
        instance.__dict__[self.backing_key] = float(value)

    def __delete__(self, instance: object) -> None:
        raise AttributeError(f"IMMUTABLE SCHEMA: Deleting mandatory field '{self.public_name}' is prohibited!")


# 2. TIER-3 DEFEASIBLE NON-DATA DESCRIPTOR (Defines ONLY __get__ -> Self-Shadowing O(1) Cache)
class SelfShadowingLazyCache:
    """
    Defines ONLY __get__ (no __set__ / __delete__). Because instance.__dict__ (Priority #2)
    outranks Non-Data Descriptors (Priority #3), storing the computed result under the exact
    same attribute name in instance.__dict__ bypasses __get__ completely on all future reads!
    """
    def __init__(self, compute_fn: Callable[[Any], Any]):
        self.compute_fn = compute_fn
        self.attr_name: str = ""
        self.compute_invocations: int = 0

    def __set_name__(self, owner: type, name: str) -> None:
        self.attr_name = name
        print(f"  [PEP 487 __set_name__] Bound Non-Data Cache '{owner.__name__}.{name}' (Defeasible via __dict__)")

    def __get__(self, instance: Optional[object], owner: Optional[type] = None) -> Any:
        if instance is None:
            return self
        self.compute_invocations += 1
        computed_val = self.compute_fn(instance)
        # Shadow this Non-Data Descriptor by writing straight into Tier-2 instance.__dict__!
        instance.__dict__[self.attr_name] = computed_val
        return computed_val


# 3. Host Class Combining Tiers 1, 2, 3, and Tier-4 (__getattr__)
class AcceleratorNodeTelemetry:
    core_temp_c = BoundedTelemetryField(min_val=0.0, max_val=105.0)

    def __init__(self, node_id: str, initial_temp_c: float):
        self.node_id = node_id
        self.core_temp_c = initial_temp_c  # Invokes Tier-1 __set__
        self.fallback_hits = 0

    @SelfShadowingLazyCache
    def thermal_headroom_score(self) -> float:
        # Simulated expensive derivation from verified thermal state
        return round((105.0 - self.core_temp_c) / 105.0, 4)

    def __getattr__(self, name: str) -> str:
        # TIER-4 FALLBACK: Fires ONLY when Tiers 1, 2, and 3 all miss!
        self.fallback_hits += 1
        return f"<DYNAMIC_FALLBACK:{self.node_id}::{name}>"


# --- Execution Environment ---

node = AcceleratorNodeTelemetry("AWS_TRN3_RACK_14", 63.0)
temp_descriptor = AcceleratorNodeTelemetry.core_temp_c
cache_descriptor = AcceleratorNodeTelemetry.thermal_headroom_score

print("\n--- Diagnostic 1: Proving Tier-1 Data Descriptor Beats Tier-2 __dict__ Poisoning ---")
# Directly inject a rogue colliding key with the EXACT name 'core_temp_c' into instance.__dict__!
node.__dict__["core_temp_c"] = 9999.0

observed_temp = node.core_temp_c
print(f"  → Raw instance.__dict__['core_temp_c'] : {node.__dict__['core_temp_c']} (Poisoned entry sits in RAM!)")
print(f"  → Resolved node.core_temp_c            : {observed_temp} (Tier-1 Data Descriptor STILL wins!)")
print(f"  → Data Descriptor __get__ Calls        : {temp_descriptor.get_invocations}")

try:
    node.core_temp_c = 150.0
except ValueError as exc:
    print(f"  → [Tier-1 Guard Verified] Out-of-bounds write rejected: {exc}")


print("\n--- Diagnostic 2: Proving Tier-2 __dict__ Shadows Tier-3 Non-Data Descriptor ---")
# Access thermal_headroom_score 1,000 times in a tight loop
for _ in range(1_000):
    score = node.thermal_headroom_score

print(f"  → 1,000 Consecutive Reads Result       : {score}")
print(f"  → Non-Data __get__ Invocations         : {cache_descriptor.compute_invocations} (999 reads bypassed __get__ in O(1)!)")
print(f"  → Shadow Key Present in __dict__?      : {'thermal_headroom_score' in node.__dict__}")

# Update temperature and invalidate cache by deleting the Tier-2 __dict__ shadow entry
node.core_temp_c = 42.0
del node.thermal_headroom_score  # Un-shadows the Tier-3 Non-Data Descriptor!
recomputed_score = node.thermal_headroom_score
print(
    f"  → Post-Invalidation Recomputed Score   : {recomputed_score} "
    f"(Total __get__ calls now: {cache_descriptor.compute_invocations})"
)


print("\n--- Diagnostic 3: Verifying Tier-4 __getattr__ Isolation ---")
_ = node.node_id  # Satisfied by Tier-2 __dict__ (never hits __getattr__)
missing_val = node.optical_lane_ber  # Misses Tiers 1-3 -> triggers Tier-4 __getattr__
print(f"  → Missing Attribute Resolution         : {missing_val}")
print(f"  → Total __getattr__ Fallback Hits      : {node.fallback_hits}")

print(
    "\nStatus: Python fundamentals verified. 4-tier PyObject_GenericGetAttr descriptor precedence and PEP 487 __set_name__ verified."
)