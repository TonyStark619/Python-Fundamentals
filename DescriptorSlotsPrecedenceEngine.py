# Phase 3, Master Day 268: Python Fundamentals - Descriptor 4-Tier Precedence, cached_property & __slots__ Forensics
import functools
import sys
import types
from typing import Any, List, Optional, Type

print("--- Booting CPython Descriptor Protocol, 4-Tier Attribute Precedence & __slots__ C-ABI Engine ---")


# 1. Tier-1 Data Descriptor (Defines __get__, __set__, __delete__ + PEP 487 __set_name__)
class BoundedMetricDescriptor:
    """
    Data Descriptor enforcing hardware voltage/range invariants at write time.
    Because it defines __set__, CPython's _PyObject_GenericGetAttrWithDict checks it BEFORE obj.__dict__!
    """
    def __init__(self, low: int, high: int):
        self.low = low
        self.high = high
        self.public_name = ""
        self.storage_key = ""

    def __set_name__(self, owner: Type[Any], name: str) -> None:
        # Invoked automatically by type.__new__ during class creation (PEP 487)
        self.public_name = name
        self.storage_key = f"_validated_{name}"

    def __get__(self, instance: Optional[Any], owner: Type[Any]) -> Any:
        if instance is None:
            return self  # Class-level access returns the descriptor object itself
        return instance.__dict__[self.storage_key]

    def __set__(self, instance: Any, value: int) -> None:
        if not isinstance(value, int) or not (self.low <= value <= self.high):
            raise ValueError(
                f"DESCRIPTOR GUARD: '{self.public_name}'={value!r} outside [{self.low}, {self.high}]!"
            )
        instance.__dict__[self.storage_key] = value

    def __delete__(self, instance: Any) -> None:
        instance.__dict__.pop(self.storage_key, None)


# 2. Tier-3 Non-Data Descriptor (Defines ONLY __get__ -> Shadowed cleanly by instance __dict__!)
class NonDataDefaultDescriptor:
    def __init__(self, default_value: str):
        self.default_value = default_value

    def __get__(self, instance: Optional[Any], owner: Type[Any]) -> Any:
        if instance is None:
            return self
        return f"NON_DATA_DEFAULT({self.default_value})"


# 3. Class Demonstrating All 4 Tiers of object.__getattribute__ Simultaneously
class GaNPowerController:
    voltage_v = BoundedMetricDescriptor(low=0, high=650)       # Tier 1: Data Descriptor
    firmware_tag = NonDataDefaultDescriptor("GAN_650V_REV1")   # Tier 3: Non-Data Descriptor

    def __init__(self, rail_id: str, voltage_v: int):
        self.rail_id = rail_id
        self.voltage_v = voltage_v
        self.heavy_eval_calls = 0

    def sample_rail(self) -> str:
        return f"{self.rail_id}@{self.voltage_v}V"

    @functools.cached_property
    def thermal_envelope_w(self) -> float:
        # Standard-library Non-Data Descriptor: writes result into self.__dict__ to shadow itself!
        self.heavy_eval_calls += 1
        return round(self.voltage_v * 1.45, 2)

    def __getattr__(self, missing_name: str) -> str:
        # Tier 4: Called ONLY when Data Descriptors, __dict__, and Non-Data Descriptors all miss!
        return f"TIER4_FALLBACK_SYNTHETIC('{missing_name}')"


# 4. __slots__ C-Level MemberDescriptorType Footprint Comparison & Subclassing Trap
class DictTelemetryNode:
    """Standard Python class: allocates a separate per-instance hash table (__dict__) on the heap."""
    def __init__(self, node_id: int, voltage_v: int, temp_c: int, status_flags: int):
        self.node_id = node_id
        self.voltage_v = voltage_v
        self.temp_c = temp_c
        self.status_flags = status_flags


class SlottedTelemetryNode:
    """Slotted class: compiles fields into fixed C-struct member_descriptors with ZERO __dict__!"""
    __slots__ = ("node_id", "voltage_v", "temp_c", "status_flags")

    def __init__(self, node_id: int, voltage_v: int, temp_c: int, status_flags: int):
        self.node_id = node_id
        self.voltage_v = voltage_v
        self.temp_c = temp_c
        self.status_flags = status_flags


class LeakySlottedSubclass(SlottedTelemetryNode):
    """CLASSIC TRAP: Omitting __slots__ silently re-introduces a full __dict__ on every child instance!"""


class SealedSlottedSubclass(SlottedTelemetryNode):
    """PROPER SUBCLASS: Declaring __slots__ keeps C-struct packing intact with ZERO __dict__!"""
    __slots__ = ("rack_zone",)

    def __init__(self, node_id: int, voltage_v: int, temp_c: int, status_flags: int, rack_zone: str):
        super().__init__(node_id, voltage_v, temp_c, status_flags)
        self.rack_zone = rack_zone


def measure_instance_ram(obj: Any) -> int:
    total = sys.getsizeof(obj)
    if hasattr(obj, "__dict__"):
        total += sys.getsizeof(obj.__dict__)
    return total


# --- Execution Environment ---

print("\n--- Diagnostic 1: Proving CPython's Exact 4-Tier _PyObject_GenericGetAttrWithDict Precedence ---")
ctrl = GaNPowerController("CYIENT_GAN_01", voltage_v=600)

# Tier 1 Proof: Forcefully poison ctrl.__dict__ with a same-named 'voltage_v' key!
ctrl.__dict__["voltage_v"] = 999_999
print(
    f"  → [Tier 1 > Tier 2] Poisoned __dict__['voltage_v']=999999 | "
    f"ctrl.voltage_v still reads: {ctrl.voltage_v}V (Data Descriptor wins!)"
)

try:
    ctrl.voltage_v = 750  # Exceeds 650V GaN ceiling
except ValueError as exc:
    print(f"  → [PEP 487 __set_name__ Guard]   : {exc}")

# Tier 2 vs Tier 3 Proof: Non-Data Descriptor yields immediately once instance __dict__ gets a key!
before_shadow = ctrl.firmware_tag
ctrl.__dict__["firmware_tag"] = "INSTANCE_OVERRIDE_REV2"
after_shadow = ctrl.firmware_tag
print(f"  → [Tier 3 -> Tier 2 Shadowing]   : Before={before_shadow!r} -> After={after_shadow!r}")

# functools.cached_property Self-Shadowing Proof
in_dict_before = "thermal_envelope_w" in ctrl.__dict__
val_1 = ctrl.thermal_envelope_w
in_dict_after = "thermal_envelope_w" in ctrl.__dict__
val_2 = ctrl.thermal_envelope_w
print(
    f"  → [cached_property Self-Shadow]  : in __dict__ before={in_dict_before}, after={in_dict_after} | "
    f"val1={val_1}W, val2={val_2}W | Compute Calls={ctrl.heavy_eval_calls} (Zero descriptor calls after #1!)"
)

# Plain Functions Are Non-Data Descriptors Synthesizing Bound Methods via __get__
raw_fn = GaNPowerController.__dict__["sample_rail"]
manual_bound = raw_fn.__get__(ctrl, GaNPowerController)
print(
    f"  → [Function __get__ Synthesis]   : type={type(manual_bound).__name__} | "
    f"manual_bound == ctrl.sample_rail? {manual_bound == ctrl.sample_rail} -> {manual_bound()}"
)

# Tier 4 Fallback Proof
print(f"  → [Tier 4 __getattr__ Fallback]  : ctrl.unmapped_register -> {ctrl.unmapped_register}")


print("\n--- Diagnostic 2: __slots__ C-Level MemberDescriptorType & 10,000-Instance RAM Forensics ---")
slot_desc = SlottedTelemetryNode.voltage_v
print(
    f"  → Class-Level Slot Descriptor    : {slot_desc!r} | "
    f"is types.MemberDescriptorType? {isinstance(slot_desc, types.MemberDescriptorType)}"
)

COUNT = 10_000
dict_nodes: List[DictTelemetryNode] = [DictTelemetryNode(i, 650, 48, 0x01) for i in range(COUNT)]
slot_nodes: List[SlottedTelemetryNode] = [SlottedTelemetryNode(i, 650, 48, 0x01) for i in range(COUNT)]

dict_total_bytes = sum(measure_instance_ram(x) for x in dict_nodes)
slot_total_bytes = sum(measure_instance_ram(x) for x in slot_nodes)
ram_saved_pct = (1.0 - slot_total_bytes / dict_total_bytes) * 100.0

print(
    f"  → 10,000 Dict-Backed Instances   : {dict_total_bytes:,} bytes ({dict_total_bytes // COUNT} B/obj incl. __dict__)"
)
print(
    f"  → 10,000 __slots__ Instances     : {slot_total_bytes:,} bytes ({slot_total_bytes // COUNT} B/obj, ZERO __dict__!)"
)
print(f"  → Net Per-Instance RAM Eliminated: {dict_total_bytes - slot_total_bytes:,} bytes ({ram_saved_pct:.1f}% smaller!)")

try:
    slot_nodes[0].arbitrary_dynamic_attr = 123  # type: ignore[attr-defined]
except AttributeError as exc:
    print(f"  → [__slots__ Dynamic-Attr Guard] : {exc}")


print("\n--- Diagnostic 3: Exposing the __slots__ Inheritance __dict__ Leak Trap ---")
leaky_child = LeakySlottedSubclass(1, 650, 45, 0x01)
sealed_child = SealedSlottedSubclass(1, 650, 45, 0x01, "HYD_RACK_04")
print(
    f"  → LeakySlottedSubclass  (No __slots__): has __dict__? {hasattr(leaky_child, '__dict__')} | "
    f"RAM={measure_instance_ram(leaky_child)} B"
)
print(
    f"  → SealedSlottedSubclass (__slots__ ok): has __dict__? {hasattr(sealed_child, '__dict__')} | "
    f"RAM={measure_instance_ram(sealed_child)} B (Dict-free preserved!)"
)

print(
    "\nStatus: Python fundamentals verified. 4-tier descriptor precedence, cached_property self-shadowing, and __slots__ C-ABI layout mastered."
)
