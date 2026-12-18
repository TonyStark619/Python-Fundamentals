# Phase 3, Master Day 263: Python Fundamentals - Pickle Stack-VM Opcodes, Zero-Trust find_class() & PEP 574 PickleBuffer
import io
import os
import pickle
import pickletools
from typing import Any, List, Set, Tuple

print("--- Booting CPython _pickle Stack-Machine VM, RCE Firewall & PEP 574 Zero-Copy Engine ---")


# 1. Legitimate Allowlisted Domain Object Supporting PEP 574 Protocol 5 Out-of-Band Buffers
class ZeroCopyTensorFrame:
    """
    Demonstrates PEP 574 Protocol 5 out-of-band serialization:
      - Under protocol >= 5, emits a PickleBuffer handle (zero-copy NEXT_BUFFER opcode!).
      - Under older protocols, falls back gracefully to in-band bytes copying.
    """
    def __init__(self, tensor_name: str, shape: Tuple[int, int], raw_buffer: Any):
        self.tensor_name = tensor_name
        self.shape = shape
        # Accepting bytearray, bytes, memoryview, OR pickle.PickleBuffer via PEP 3118 with zero copies!
        self.view = memoryview(raw_buffer)

    def __reduce_ex__(self, protocol: int) -> Tuple[Any, ...]:
        if protocol >= 5:
            return (
                ZeroCopyTensorFrame,
                (self.tensor_name, self.shape, pickle.PickleBuffer(self.view)),
            )
        return (ZeroCopyTensorFrame, (self.tensor_name, self.shape, bytes(self.view)))

    def close(self) -> None:
        if not self.view.released:
            self.view.release()


# 2. Simulated Adversarial RCE Gadgets (Standard Pickle Exploitation Pattern)
class MaliciousShellGadget:
    """Emits STACK_GLOBAL ('os'/'nt', 'system') + REDUCE when pickled!"""
    def __reduce__(self) -> Tuple[Any, ...]:
        return (os.system, ("echo SHOULD_NEVER_EXECUTE",))


class MaliciousEvalGadget:
    """Emits STACK_GLOBAL ('builtins', 'eval') + REDUCE when pickled!"""
    def __reduce__(self) -> Tuple[Any, ...]:
        return (eval, ("__import__('os').getcwd()",))


# 3. Zero-Trust Grammar-Restricted Unpickler (Sidesteps Rice's Theorem via Strict Allowlist!)
class ZeroTrustUnpickler(pickle.Unpickler):
    """
    Overrides CPython's C _pickle find_class() hook so ONLY explicitly allowlisted
    (module, name) constructors can ever be pushed onto the Pickle VM operand stack!
    """
    ALLOWED_GLOBALS: Set[Tuple[str, str]] = {
        (ZeroCopyTensorFrame.__module__, "ZeroCopyTensorFrame"),
    }

    def find_class(self, module: str, name: str) -> Any:
        if (module, name) not in self.ALLOWED_GLOBALS:
            raise pickle.UnpicklingError(
                f"ZERO-TRUST PICKLE FIREWALL BLOCK: Forbidden global '{module}.{name}' rejected BEFORE REDUCE!"
            )
        return super().find_class(module, name)


def inspect_opcode_names(stream: bytes) -> List[str]:
    return [op.name for op, _, _ in pickletools.genops(stream)]


# --- Execution Environment ---

print("\n--- Diagnostic 1: Pickle Stack-VM Bytecode Disassembly & Dead-MEMOIZE Optimization ---")
shared_tag = "IND_DELOITTE_B300_TWIN"
nested_manifest = {
    "primary_zone": shared_tag,
    "backup_zone": shared_tag,  # Shared identity triggers MEMOIZE + BINGET deduplication!
    "active_racks": [101, 102, 103],
}
raw_manifest_pkl = pickle.dumps(nested_manifest, protocol=5)
opt_manifest_pkl = pickletools.optimize(raw_manifest_pkl)

raw_ops = inspect_opcode_names(raw_manifest_pkl)
opt_ops = inspect_opcode_names(opt_manifest_pkl)

print(f"  → Raw Protocol-5 Stream Size     : {len(raw_manifest_pkl)} bytes | MEMOIZE ops: {raw_ops.count('MEMOIZE')} | BINGET ops: {raw_ops.count('BINGET')}")
print(f"  → pickletools.optimize() Size    : {len(opt_manifest_pkl)} bytes | MEMOIZE ops: {opt_ops.count('MEMOIZE')} (Stripped unused memo puts!)")
print(f"  → Optimized Bytecode Sequence    : {' -> '.join(opt_ops[:10])} ... {opt_ops[-1]}")


print("\n--- Diagnostic 2: Zero-Trust Unpickler Blocking RCE Gadgets BEFORE VM REDUCE Fires ---")
for attack_label, gadget in (
    ("OS Shell RCE Gadget", MaliciousShellGadget()),
    ("Builtins Eval Gadget", MaliciousEvalGadget()),
):
    exploit_bytes = pickle.dumps(gadget, protocol=5)
    exploit_ops = inspect_opcode_names(exploit_bytes)
    print(f"  → Crafted {attack_label:<21} | Emitted VM Opcodes: {exploit_ops}")
    try:
        ZeroTrustUnpickler(io.BytesIO(exploit_bytes)).load()
    except pickle.UnpicklingError as exc:
        print(f"      [Blocked Cleanly in find_class()] {exc}")


print("\n--- Diagnostic 3: PEP 574 Protocol-5 Out-of-Band PickleBuffer Zero-Copy Transfer ---")
# Allocate a 256 KiB writable backing tensor on the heap
backing_tensor = bytearray(262_144)
backing_tensor[0] = 0x42
backing_tensor[-1] = 0x99

tx_frame = ZeroCopyTensorFrame("B300_WEIGHT_SHARD_01", (512, 512), backing_tensor)
rx_frame = None

try:
    # A. Standard In-Band Protocol 5 (Copies all 262,144 bytes directly into the pickle stream!)
    in_band_bytes = pickle.dumps(tx_frame, protocol=5)

    # B. Out-of-Band Protocol 5 (Emits 1-byte NEXT_BUFFER opcode + hands zero-copy PickleBuffer to callback!)
    oob_buffers: List[pickle.PickleBuffer] = []
    oob_stream = pickle.dumps(tx_frame, protocol=5, buffer_callback=oob_buffers.append)
    oob_ops = inspect_opcode_names(oob_stream)

    print(f"  → In-Band Protocol-5 Stream      : {len(in_band_bytes):,} bytes (Full 256 KiB payload copied into stream!)")
    print(f"  → Out-of-Band Metadata Stream    : {len(oob_stream):,} bytes ({len(in_band_bytes) / len(oob_stream):.0f}x smaller metadata frame!)")
    print(f"  → Detached Out-of-Band Buffers   : {len(oob_buffers)} PickleBuffer(s) | NEXT_BUFFER opcode present? {'NEXT_BUFFER' in oob_ops}")

    # Hydrate through our Zero-Trust Allowlist Unpickler using the detached out-of-band buffers!
    rx_frame = ZeroTrustUnpickler(io.BytesIO(oob_stream), buffers=oob_buffers).load()
    print(f"  → Reconstructed Allowed Object   : name={rx_frame.tensor_name!r}, shape={rx_frame.shape}, nbytes={rx_frame.view.nbytes:,}")

    # Prove 100% Zero-Copy RAM Aliasing: Mutate backing_tensor[0] and inspect rx_frame.view[0] immediately!
    before_byte = rx_frame.view[0]
    backing_tensor[0] = 0xFE
    after_byte = rx_frame.view[0]
    print(
        f"  → Zero-Copy RAM Aliasing Proof   : backing_tensor[0] mutated 0x{before_byte:02X} -> 0x{after_byte:02X} "
        f"| Reflected live in rx_frame.view[0]? {after_byte == 0xFE}!"
    )

finally:
    tx_frame.close()
    if rx_frame is not None:
        rx_frame.close()

print(
    "\nStatus: Python fundamentals verified. Pickle VM opcodes, zero-trust RCE firewall, and PEP 574 zero-copy PickleBuffer mastered."
)
