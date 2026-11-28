# Phase 3, Master Day 244: Python Fundamentals - Pickle Stack-VM Forensics, find_class Allowlist & persistent_id
import io
import pickle
import pickletools
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

print("--- Booting CPython Pickle Stack-VM Forensics & Zero-Trust Deserialization Enclave ---")


# 1. Live Local Resource Containing Sensitive Credentials (MUST NEVER touch serialized wire bytes!)
class EnclaveComputeHandle:
    def __init__(self, handle_id: str, secret_api_token: str):
        self.handle_id = handle_id
        self.secret_api_token = secret_api_token

    def __repr__(self) -> str:
        return f"<EnclaveComputeHandle id='{self.handle_id}' token='***REDACTED***'>"


# 2. Explicitly Allowlisted Domain Artifact
@dataclass
class InferenceArtifact:
    model_id: str
    quantization: str
    compute_handle: EnclaveComputeHandle


# 3. Simulated Poisoned Checkpoint Exploiting Pickle's __reduce__ -> REDUCE Opcode
class PoisonedCheckpointPayload:
    def __reduce__(self):
        # Proof-of-concept payload attempting to force the Pickle VM to execute builtins.eval()
        return (eval, ("'RCE_BREACH_IF_UNPROTECTED'",))


# 4. Custom Pickler: Strips live handles into out-of-band persistent IDs (BINPERSID)
class EnclavePickler(pickle.Pickler):
    def persistent_id(self, obj: Any) -> Optional[Tuple[str, str]]:
        if isinstance(obj, EnclaveComputeHandle):
            print(
                f"    [Pickler persistent_id] Stripped live handle '{obj.handle_id}' -> "
                f"Emitting out-of-band BINPERSID tag (zero secret bytes written)."
            )
            return ("ENCLAVE_HANDLE", obj.handle_id)
        return None


# 5. Zero-Trust Unpickler: Strict capability allowlist on find_class() + persistent_load()
class RestrictedEnclaveUnpickler(pickle.Unpickler):
    ALLOWED_GLOBALS: Dict[Tuple[str, str], Any] = {
        (__name__, "InferenceArtifact"): InferenceArtifact,
    }

    def __init__(self, file_obj: io.BytesIO, handle_registry: Dict[str, EnclaveComputeHandle]):
        super().__init__(file_obj)
        self.handle_registry = handle_registry

    def find_class(self, module: str, name: str) -> Any:
        key = (module, name)
        if key not in self.ALLOWED_GLOBALS:
            raise pickle.UnpicklingError(
                f"ZERO-TRUST PICKLE VM BLOCK: Global '{module}.{name}' is not in ALLOWED_GLOBALS!"
            )
        return self.ALLOWED_GLOBALS[key]

    def persistent_load(self, pid: Any) -> Any:
        if isinstance(pid, tuple) and len(pid) == 2 and pid[0] == "ENCLAVE_HANDLE":
            handle_id = pid[1]
            if handle_id in self.handle_registry:
                print(
                    f"    [Unpickler persistent_load] Re-bound tag '{handle_id}' to live local enclave handle."
                )
                return self.handle_registry[handle_id]
        raise pickle.UnpicklingError(f"Unknown or malformed persistent_id tag: {pid!r}")


def inspect_pickle_vm_opcodes(raw_payload: bytes) -> List[str]:
    """Static zero-execution scan via pickletools.genops() returning key VM instructions."""
    flagged_ops: List[str] = []
    watch_set = {"PROTO", "GLOBAL", "STACK_GLOBAL", "BINPERSID", "REDUCE", "NEWOBJ", "STOP"}
    for opcode, arg, pos in pickletools.genops(raw_payload):
        if opcode.name in watch_set:
            arg_str = f" {arg!r}" if arg is not None else ""
            flagged_ops.append(f"@{pos:03d} {opcode.name}{arg_str}")
    return flagged_ops


# --- Execution Environment ---

SECRET_TOKEN = "SK_LIVE_ENCLAVE_9981_DO_NOT_SERIALIZE"
pune_cluster_handle = EnclaveComputeHandle("CDAC_PUNE_POOL_01", SECRET_TOKEN)
LOCAL_ENCLAVE_REGISTRY = {"CDAC_PUNE_POOL_01": pune_cluster_handle}

artifact = InferenceArtifact(
    model_id="sovereign-llm-70b-v2",
    quantization="FP8_E4M3",
    compute_handle=pune_cluster_handle,
)

print("\n--- Diagnostic 1: Out-of-Band persistent_id Serialization & Secret Leak Check ---")
wire_buffer = io.BytesIO()
EnclavePickler(wire_buffer, protocol=4).dump(artifact)
safe_wire_bytes = wire_buffer.getvalue()

secret_leaked = SECRET_TOKEN.encode("utf-8") in safe_wire_bytes
print(f"  → Serialized Wire Size       : {len(safe_wire_bytes)} bytes")
print(f"  → Secret Token Present on Wire? : {secret_leaked} (100% Stripped via persistent_id!)")
print(f"  → Key Stack-VM Opcodes       : {inspect_pickle_vm_opcodes(safe_wire_bytes)}")

rehydrated = RestrictedEnclaveUnpickler(
    io.BytesIO(safe_wire_bytes), LOCAL_ENCLAVE_REGISTRY
).load()
print(f"  → Rehydrated Artifact        : {rehydrated}")
print(f"  → Live Handle Identity Match?: {rehydrated.compute_handle is pune_cluster_handle}")


print("\n--- Diagnostic 2: Static Opcode Forensics & Blocking a Poisoned RCE Payload ---")
poisoned_bytes = pickle.dumps(PoisonedCheckpointPayload(), protocol=4)
print(f"  → Poisoned Payload Opcodes   : {inspect_pickle_vm_opcodes(poisoned_bytes)}")
print("    (Notice STACK_GLOBAL + REDUCE attempting to execute builtins.eval!)")

try:
    # RestrictedEnclaveUnpickler aborts inside find_class() BEFORE REDUCE can fire!
    RestrictedEnclaveUnpickler(io.BytesIO(poisoned_bytes), LOCAL_ENCLAVE_REGISTRY).load()
except pickle.UnpicklingError as exc:
    print(f"  → [Enclave Trap Fired] {exc}")

print(
    "\nStatus: Python fundamentals verified. Pickle stack-VM opcodes audited, RCE blocked via find_class(), and live handles bound via persistent_id."
)