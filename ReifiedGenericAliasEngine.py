# Phase 3, Master Day 249: Python Fundamentals - PEP 560 __class_getitem__, types.GenericAlias & Reified Generics
import types
import typing
from typing import Any, Dict, Tuple

print("--- Booting CPython PEP 560 GenericAlias & Pre-__init__ Type Reification Engine ---")


# 1. Native C-Level types.GenericAlias (Demonstrating the Post-__init__ __orig_class__ Timing Trap)
class NativeGenericBox:
    __class_getitem__ = classmethod(types.GenericAlias)

    def __init__(self, payload: Any):
        self.payload = payload
        # TRAP: CPython's C ga_call() sets __orig_class__ AFTER __init__() finishes!
        self.orig_class_visible_in_init = hasattr(self, "__orig_class__")


# 2. Custom Reified Generic Proxy (Pre-__init__ Injection + Runtime isinstance() Protocol)
class ReifiedGenericProxy:
    """
    Wraps a real C-level types.GenericAlias so typing.get_origin() / typing.get_args() work seamlessly,
    while intercepting instantiation (__call__) BEFORE __init__ and enabling runtime isinstance() checks.
    """
    __slots__ = ("_native_alias", "__origin__", "__args__")

    def __init__(self, origin: type, type_args: Tuple[type, ...]):
        self._native_alias = types.GenericAlias(origin, type_args)
        self.__origin__ = origin
        self.__args__ = type_args

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        # Split allocation (__new__) from initialization (__init__) to inject reified types FIRST!
        instance = self.__origin__.__new__(self.__origin__)
        instance.__orig_class__ = self._native_alias
        instance._reified_type_args = self.__args__
        self.__origin__.__init__(instance, *args, **kwargs)
        return instance

    def __instancecheck__(self, instance: Any) -> bool:
        # Invoked directly by CPython's PyObject_IsInstance() on isinstance(obj, ReifiedChannel[int])!
        return (
            isinstance(instance, self.__origin__)
            and getattr(instance, "_reified_type_args", None) == self.__args__
        )

    def __repr__(self) -> str:
        arg_names = ", ".join(t.__name__ for t in self.__args__)
        return f"<ReifiedGenericProxy {self.__origin__.__name__}[{arg_names}]>"


# 3. Runtime-Reified Generic Channel with Cached __class_getitem__
class ReifiedTelemetryChannel:
    _alias_cache: Dict[Tuple[type, ...], ReifiedGenericProxy] = {}

    def __class_getitem__(cls, params: Any) -> ReifiedGenericProxy:
        type_args = params if isinstance(params, tuple) else (params,)
        if len(type_args) != 1 or not isinstance(type_args[0], type):
            raise TypeError(f"{cls.__name__}[T] requires a single concrete type argument, got {params!r}")

        if type_args not in cls._alias_cache:
            cls._alias_cache[type_args] = ReifiedGenericProxy(cls, type_args)
        return cls._alias_cache[type_args]

    def __init__(self, channel_name: str, initial_value: Any):
        self.channel_name = channel_name
        # Reified type parameter is ALREADY live inside __init__!
        expected_type = getattr(self, "_reified_type_args", (object,))[0]
        if not isinstance(initial_value, expected_type):
            raise TypeError(
                f"REIFIED CONTRACT VIOLATION on '{channel_name}': expected {expected_type.__name__}, "
                f"got {type(initial_value).__name__} ({initial_value!r})"
            )
        self.value = initial_value


# --- Execution Environment ---

print("\n--- Diagnostic 1: CPython Native types.GenericAlias & Post-__init__ Timing Trap ---")
native_alias = NativeGenericBox[int]
native_box = native_alias(1024)

print(f"  → Native Alias C-Type                : {type(native_alias)} | __origin__={native_alias.__origin__.__name__}, __args__={native_alias.__args__}")
print(f"  → __orig_class__ visible in __init__?: {native_box.orig_class_visible_in_init} (Injected only AFTER __init__!)")
print(f"  → __orig_class__ visible AFTER init? : {hasattr(native_box, '__orig_class__')} -> {native_box.__orig_class__}")

try:
    _ = isinstance(native_box, NativeGenericBox[int])
except TypeError as exc:
    print(f"  → [Native Erasure Limit] isinstance(box, NativeGenericBox[int]) raised: {exc}")


print("\n--- Diagnostic 2: Pre-__init__ Reified Enforcement via Custom __class_getitem__ ---")
int_channel_type = ReifiedTelemetryChannel[int]
str_channel_type = ReifiedTelemetryChannel[str]

# Verify proxy caching (identical subscript returns exact singleton proxy object)
print(f"  → Cached Alias Identity Check        : {ReifiedTelemetryChannel[int] is int_channel_type}")

int_chan = int_channel_type("GPU_CLOCK_MHZ", 2450)
print(f"  → Instantiated Valid Int Channel     : name='{int_chan.channel_name}', value={int_chan.value}")
print(
    f"  → typing.get_origin / get_args Check : origin={typing.get_origin(int_chan.__orig_class__).__name__}, "
    f"args={typing.get_args(int_chan.__orig_class__)}"
)

try:
    # Type violation is trapped IMMEDIATELY inside __init__ before object creation finishes!
    _ = int_channel_type("GPU_CLOCK_MHZ", "NOT_AN_INTEGER")
except TypeError as exc:
    print(f"  → [Pre-__init__ Guard Triggered]     : {exc}")


print("\n--- Diagnostic 3: Runtime Reified isinstance() Dispatch via __instancecheck__ ---")
print(f"  → isinstance(int_chan, ReifiedTelemetryChannel[int]) : {isinstance(int_chan, int_channel_type)}")
print(f"  → isinstance(int_chan, ReifiedTelemetryChannel[str]) : {isinstance(int_chan, str_channel_type)}")
print(f"  → isinstance(int_chan, ReifiedTelemetryChannel)      : {isinstance(int_chan, ReifiedTelemetryChannel)}")

print(
    "\nStatus: Python fundamentals verified. PEP 560 __class_getitem__, __orig_class__ timing, and runtime reified isinstance() mastered."
)