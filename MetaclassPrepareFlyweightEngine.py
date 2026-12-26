# Phase 3, Master Day 271: Python Fundamentals - PEP 3115 Metaclass __prepare__, types.new_class & __call__ Flyweight
import types
from typing import Any, Dict, List, Tuple

print("--- Booting CPython PEP 3115 Metaclass Construction Pipeline & Flyweight Interning Engine ---")

LIFECYCLE_TRACE: List[str] = []


# 1. Custom Namespace Mapping Returned by __prepare__() BEFORE Class Body Executes!
class StrictAuditNamespace(dict):
    """
    Replaces the default dict during class-body evaluation (PEP 3115).
    Rejects silent duplicate method/attribute shadowing while recording exact declaration order.
    """
    def __init__(self, class_name: str):
        super().__init__()
        self.class_name = class_name
        self.declared_keys: List[str] = []

    def __setitem__(self, key: str, value: Any) -> None:
        # Allow legitimate @property.setter upgrades while blocking silent duplicate definitions!
        if key in self and not (isinstance(self[key], property) and isinstance(value, property)):
            raise TypeError(
                f"STRICT NAMESPACE GUARD: Duplicate member '{key}' silently shadowed inside class '{self.class_name}'!"
            )
        if not (key.startswith("__") and key.endswith("__")):
            self.declared_keys.append(key)
        super().__setitem__(key, value)


# 2. Metaclass A: Enforces Duplicate-Free Class Bodies via __prepare__ + Stamps __declared_order__
class StrictSchemaMeta(type):
    @classmethod
    def __prepare__(mcs, name: str, bases: Tuple[type, ...], **kwds: Any) -> StrictAuditNamespace:
        LIFECYCLE_TRACE.append(f"1.__prepare__:{name}")
        return StrictAuditNamespace(name)

    def __new__(
        mcs,
        name: str,
        bases: Tuple[type, ...],
        namespace: StrictAuditNamespace,
        **kwds: Any,
    ) -> type:
        LIFECYCLE_TRACE.append(f"3.Meta.__new__:{name}")
        # Materialize standard dict for type.__new__ while preserving declaration order metadata
        plain_dict = dict(namespace)
        plain_dict["__declared_order__"] = tuple(getattr(namespace, "declared_keys", ()))
        return super().__new__(mcs, name, bases, plain_dict, **kwds)


# 3. Metaclass B: Interns Immutable Instances via __call__() Short-Circuiting __new__ & __init__
class FlyweightInternMeta(type):
    def __init__(cls, name: str, bases: Tuple[type, ...], namespace: Dict[str, Any], **kwds: Any) -> None:
        LIFECYCLE_TRACE.append(f"5.Meta.__init__:{name}")
        super().__init__(name, bases, namespace)
        cls._flyweight_cache: Dict[Tuple[Any, ...], Any] = {}
        cls._flyweight_hits: int = 0
        cls._flyweight_misses: int = 0

    def __call__(cls, *args: Any, **kwargs: Any) -> Any:
        cache_key = (args, tuple(sorted(kwargs.items())))
        if cache_key in cls._flyweight_cache:
            # Cache hit: bypasses cls.__new__ AND cls.__init__ completely!
            cls._flyweight_hits += 1
            return cls._flyweight_cache[cache_key]

        cls._flyweight_misses += 1
        instance = super().__call__(*args, **kwargs)
        cls._flyweight_cache[cache_key] = instance
        return instance


# 4. Cooperative Derived Metaclass Resolving Diamond Inheritance Between Meta A & Meta B
class UnifiedEnclaveMeta(StrictSchemaMeta, FlyweightInternMeta):
    """Non-strict subclass of both StrictSchemaMeta and FlyweightInternMeta -> resolves CPython metaclass conflict."""


# --- Execution Environment ---

print("\n--- Diagnostic 1: PEP 3115 __prepare__ Duplicate-Shadowing Trap & Exact 5-Stage Lifecycle ---")
LIFECYCLE_TRACE.clear()


class ProtocolRegistryBase(metaclass=StrictSchemaMeta):
    registry: Dict[str, type] = {}

    def __init_subclass__(cls, protocol_id: str = "", **kwargs: Any) -> None:
        # PEP 487: Fired automatically INSIDE type.__new__ right BEFORE Meta.__init__!
        LIFECYCLE_TRACE.append(f"4.__init_subclass__:{cls.__name__}(protocol={protocol_id!r})")
        super().__init_subclass__(**kwargs)
        if protocol_id:
            ProtocolRegistryBase.registry[protocol_id] = cls


LIFECYCLE_TRACE.clear()


class PQCKemChannel(ProtocolRegistryBase, protocol_id="ML_KEM_1024"):
    LIFECYCLE_TRACE.append("2.class_body_exec:PQCKemChannel")
    cipher_suite = "FIPS_203_ML_KEM_1024"
    key_bytes = 1568

    def encapsulate(self) -> str:
        return f"{self.cipher_suite}({self.key_bytes}B)"


print(f"  → Exact CPython Creation Order   : {' -> '.join(LIFECYCLE_TRACE)}")
print(f"  → Preserved __declared_order__   : {PQCKemChannel.__declared_order__}")
print(f"  → PEP 487 Auto-Registered Plugins: {list(ProtocolRegistryBase.registry.keys())}")

# Prove __prepare__ traps silent duplicate method definitions BEFORE Meta.__new__ even runs!
try:
    class ShadowedBugClass(metaclass=StrictSchemaMeta):
        def handle_packet(self) -> str:
            return "FIRST_HANDLER"

        def handle_packet(self) -> str:  # Silent bug in normal Python -> trapped immediately here!
            return "ACCIDENTAL_OVERWRITE"
except TypeError as exc:
    print(f"  → [__prepare__ Trap Verified]    : {exc}")


print("\n--- Diagnostic 2: Exposing & Resolving Diamond Metaclass Conflict via types.new_class() ---")


class StrictBase(metaclass=StrictSchemaMeta):
    strict_flag = True


class FlyweightBase(metaclass=FlyweightInternMeta):
    init_invocations = 0

    def __init__(self, endpoint: str, port: int):
        type(self).init_invocations += 1
        self.endpoint = endpoint
        self.port = port


# Attempt naive multiple inheritance across unrelated metaclasses -> triggers CPython C conflict!
try:
    class ConflictingNode(StrictBase, FlyweightBase):
        pass
except TypeError as exc:
    print(f"  → [Diamond Conflict Triggered]   : {exc}")

# Resolve cleanly by synthesizing a dynamic class via types.new_class() with UnifiedEnclaveMeta!
LIFECYCLE_TRACE.clear()
resolved_meta, resolved_ns, resolved_kwds = types.prepare_class(
    "DynamicOpticalNode",
    (StrictBase, FlyweightBase),
    {"metaclass": UnifiedEnclaveMeta},
)


def populate_dynamic_body(ns: StrictAuditNamespace) -> None:
    LIFECYCLE_TRACE.append("2.exec_body:DynamicOpticalNode")
    ns["transport_layer"] = "PQC_OPTICAL_1.6T"
    ns["describe"] = lambda self: f"{self.endpoint}:{self.port}[{self.transport_layer}]"


DynamicOpticalNode = types.new_class(
    "DynamicOpticalNode",
    (StrictBase, FlyweightBase),
    {"metaclass": UnifiedEnclaveMeta},
    exec_body=populate_dynamic_body,
)

print(f"  → types.prepare_class() Resolved : meta={resolved_meta.__name__}, ns_type={type(resolved_ns).__name__}")
print(f"  → Dynamic Full 5-Stage Lifecycle : {' -> '.join(LIFECYCLE_TRACE)}")
print(f"  → Dynamic __declared_order__     : {DynamicOpticalNode.__declared_order__}")


print("\n--- Diagnostic 3: Metaclass __call__() Flyweight Interning (Short-Circuiting __init__) ---")
ep_a = DynamicOpticalNode("blr-pqc-gw.internal", 8443)
ep_b = DynamicOpticalNode("blr-pqc-gw.internal", 8443)  # Identical args -> MUST hit flyweight cache!
ep_c = DynamicOpticalNode("hyd-pqc-gw.internal", 8443)  # Distinct args -> fresh allocation

print(f"  → Identity Check (ep_a is ep_b)  : {ep_a is ep_b} (Addr: {hex(id(ep_a))} == {hex(id(ep_b))})")
print(f"  → Distinct Node  (ep_a is ep_c)  : {ep_a is ep_c} | {ep_c.describe()}")
print(
    f"  → Flyweight Telemetry            : Cache Hits={DynamicOpticalNode._flyweight_hits} | "
    f"Misses={DynamicOpticalNode._flyweight_misses} | __init__ Calls={DynamicOpticalNode.init_invocations} "
    f"(Bypassed __init__ cleanly on cache hit!)"
)

print(
    "\nStatus: Python fundamentals verified. PEP 3115 __prepare__, PEP 487 ordering, types.new_class conflict resolution, and __call__ flyweights complete."
)
