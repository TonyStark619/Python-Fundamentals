# Phase 3, Master Day 275: Python Fundamentals - PEP 451 sys.meta_path, Signed Virtual Loader & LazyLoader Internals
import hashlib
import hmac
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import sys
import types
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

print("--- Booting CPython PEP 451 Import System, Signed Zero-Disk Loader & LazyLoader Engine ---")


@dataclass(frozen=True)
class SignedSourceEntry:
    source_code: str
    expected_sha256: str
    is_package: bool = False
    lazy: bool = False


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Trace log proving exact PEP 451 phase order & deferred LazyLoader activation!
IMPORT_LIFECYCLE_LOG: List[str] = []


# 1. PEP 451 Cryptographically Verified In-Memory Loader (Zero Files on Disk!)
class SignedMemoryLoader(importlib.abc.Loader):
    def __init__(self, entry: SignedSourceEntry) -> None:
        self._entry = entry

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> Optional[types.ModuleType]:
        # Returning None tells CPython to allocate a standard types.ModuleType (required for LazyLoader __class__ swap!)
        IMPORT_LIFECYCLE_LOG.append(f"create_module:{spec.name}")
        return None

    def exec_module(self, module: types.ModuleType) -> None:
        mod_name = module.__name__
        # Proof of Two-Phase Binding: CPython ALREADY registered 'module' in sys.modules BEFORE exec_module runs!
        already_in_sys_modules = (sys.modules.get(mod_name) is module)
        IMPORT_LIFECYCLE_LOG.append(f"exec_module_enter:{mod_name}(in_sys_modules={already_in_sys_modules})")

        actual_digest = sha256_hex(self._entry.source_code)
        if not hmac.compare_digest(actual_digest, self._entry.expected_sha256):
            IMPORT_LIFECYCLE_LOG.append(f"exec_module_BLOCKED:{mod_name}(SHA256_MISMATCH)")
            raise ImportError(
                f"PEREMPTORY IMPORT GATE BLOCK: '{mod_name}' digest mismatch "
                f"(got {actual_digest[:12]}..., expected {self._entry.expected_sha256[:12]}...)",
                name=mod_name,
            )

        origin = module.__spec__.origin if module.__spec__ else f"signed-mem://{mod_name}"
        compiled_code = compile(self._entry.source_code, origin or "<signed-mem>", "exec")
        exec(compiled_code, module.__dict__)
        IMPORT_LIFECYCLE_LOG.append(f"exec_module_done:{mod_name}")


# 2. PEP 451 MetaPathFinder Mounted Directly at the Front of sys.meta_path
class SignedMemoryFinder(importlib.abc.MetaPathFinder):
    def __init__(self, manifest: Dict[str, SignedSourceEntry]) -> None:
        self._manifest = manifest

    def find_spec(
        self,
        fullname: str,
        path: Optional[Sequence[str]],
        target: Optional[types.ModuleType] = None,
    ) -> Optional[importlib.machinery.ModuleSpec]:
        entry = self._manifest.get(fullname)
        if entry is None:
            return None

        IMPORT_LIFECYCLE_LOG.append(f"find_spec:{fullname}(lazy={entry.lazy})")
        base_loader: importlib.abc.Loader = SignedMemoryLoader(entry)
        loader: importlib.abc.Loader = (
            importlib.util.LazyLoader(base_loader) if entry.lazy else base_loader
        )
        return importlib.util.spec_from_loader(
            fullname,
            loader,
            origin=f"signed-mem://{fullname}",
            is_package=entry.is_package,
        )


# --- Execution Environment ---

# Diagnostic 1: Inspect CPython's Live Bootstrap sys.meta_path Chain & Stdlib ModuleSpec
print("\n--- Diagnostic 1: Live CPython Bootstrap sys.meta_path & Stdlib ModuleSpec Audit ---")
bootstrap_finders = [getattr(f, "__name__", type(f).__name__) for f in sys.meta_path]
json_spec = importlib.util.find_spec("json")
assert json_spec is not None
print(f"  → Active sys.meta_path Chain     : {bootstrap_finders}")
print(
    f"  → Stdlib 'json' ModuleSpec       : loader={type(json_spec.loader).__name__} | "
    f"is_pkg={json_spec.submodule_search_locations is not None} | has_cached_pyc={json_spec.cached is not None}"
)


# Prepare In-Memory Signed Virtual Package Manifest (Zero files written to disk!)
PKG_INIT_SRC = 'PACKAGE_VERSION = "275.0-VERIFIED"\n'
ECC_CORE_SRC = (
    "import sys\n"
    "BOOT_IN_SYS_MODULES = (__name__ in sys.modules)\n"
    "def compute_parity_tag(data: bytes) -> int:\n"
    "    acc = 0\n"
    "    for b in data:\n"
    "        acc ^= b\n"
    "    return acc\n"
)
# Tampered module: source code altered AFTER manifest digest was signed!
SIGNED_CLEAN_SRC = "TRUSTED_RATE = 42\n"
TAMPERED_PAYLOAD_SRC = "TRUSTED_RATE = 999999  # Malicious injection!\n"

# Lazy module: records an explicit side-effect in global flag ONLY when its body actually executes!
LAZY_EXEC_COUNTER: List[str] = []
LAZY_KERNEL_SRC = (
    "import sys\n"
    "LAZY_TAG = 'ACTIVATED_ON_FIRST_ATTR_READ'\n"
    "def compute_pod_score(x: int) -> int:\n"
    "    return x * 9600\n"
)

MANIFEST: Dict[str, SignedSourceEntry] = {
    "enclave_vpkg": SignedSourceEntry(PKG_INIT_SRC, sha256_hex(PKG_INIT_SRC), is_package=True),
    "enclave_vpkg.ecc_core": SignedSourceEntry(ECC_CORE_SRC, sha256_hex(ECC_CORE_SRC)),
    "enclave_vpkg.tampered_mod": SignedSourceEntry(TAMPERED_PAYLOAD_SRC, sha256_hex(SIGNED_CLEAN_SRC)),
    "enclave_vpkg.lazy_kernel": SignedSourceEntry(LAZY_KERNEL_SRC, sha256_hex(LAZY_KERNEL_SRC), lazy=True),
}

finder = SignedMemoryFinder(MANIFEST)
sys.meta_path.insert(0, finder)

try:
    # Diagnostic 2: Verified Zero-Disk Submodule Import & Two-Phase sys.modules Binding Proof
    print("\n--- Diagnostic 2: Zero-Disk Signed Virtual Package & Two-Phase sys.modules Binding ---")
    IMPORT_LIFECYCLE_LOG.clear()
    ecc_mod = importlib.import_module("enclave_vpkg.ecc_core")

    tag_val = ecc_mod.compute_parity_tag(b"TPU_8T_RS63")
    print(f"  → Imported Virtual Submodule     : {ecc_mod.__name__} | origin={ecc_mod.__spec__.origin}")
    print(f"  → Visible in sys.modules Mid-Exec: {ecc_mod.BOOT_IN_SYS_MODULES} | parity_tag=0x{tag_val:02X}")
    print(f"  → Exact PEP 451 Lifecycle Trace  : {' -> '.join(IMPORT_LIFECYCLE_LOG)}")


    # Diagnostic 3: Peremptory SHA-256 Tamper Rejection & Automatic sys.modules Rollback Proof
    print("\n--- Diagnostic 3: Peremptory Tampered-Module Rejection & Automatic sys.modules Rollback ---")
    IMPORT_LIFECYCLE_LOG.clear()
    try:
        importlib.import_module("enclave_vpkg.tampered_mod")
    except ImportError as exc:
        print(f"  → [Tampered Bytecode Blocked]    : {exc}")

    # Verify CPython evicted the failed module from sys.modules so zero half-built ghost stays cached!
    lingered_in_cache = "enclave_vpkg.tampered_mod" in sys.modules
    print(f"  → Failed Module in sys.modules?  : {lingered_in_cache} (Automatic PEP 451 rollback verified!)")
    print(f"  → Blocked Execution Trace        : {' -> '.join(IMPORT_LIFECYCLE_LOG)}")


    # Diagnostic 4: importlib.util.LazyLoader Deferred Execution & Atomic __class__ Swap!
    print("\n--- Diagnostic 4: importlib.util.LazyLoader (_LazyModule -> ModuleType __class__ Swap) ---")
    IMPORT_LIFECYCLE_LOG.clear()
    lazy_mod = importlib.import_module("enclave_vpkg.lazy_kernel")

    type_before_access = type(lazy_mod).__name__
    in_sys_before = "enclave_vpkg.lazy_kernel" in sys.modules
    exec_fired_before = any(ev.startswith("exec_module_done:enclave_vpkg.lazy_kernel") for ev in IMPORT_LIFECYCLE_LOG)

    # First attribute read triggers _LazyModule.__getattribute__ -> executes body -> swaps __class__ back!
    pod_val = lazy_mod.compute_pod_score(2)
    type_after_access = type(lazy_mod).__name__
    exec_fired_after = any(ev.startswith("exec_module_done:enclave_vpkg.lazy_kernel") for ev in IMPORT_LIFECYCLE_LOG)

    print(
        f"  → Immediately After import()     : class={type_before_access!r} | in sys.modules={in_sys_before} | "
        f"Body Executed Yet? {exec_fired_before}"
    )
    print(
        f"  → After 1st Attr Read (score={pod_val:,}): class={type_after_access!r} | "
        f"Body Executed Now? {exec_fired_after} (Atomic __class__ swap back to ModuleType!)"
    )

finally:
    # Cleanly unmount custom finder and purge virtual package entries from sys.modules
    if finder in sys.meta_path:
        sys.meta_path.remove(finder)
    for key in [k for k in list(sys.modules) if k == "enclave_vpkg" or k.startswith("enclave_vpkg.")]:
        del sys.modules[key]
    importlib.invalidate_caches()

print(
    f"  → Post-Teardown Cleanliness      : finder mounted={finder in sys.meta_path} | "
    f"enclave_vpkg cached={'enclave_vpkg' in sys.modules}"
)
print(
    "\nStatus: Python fundamentals verified. PEP 451 meta_path finders, signed rollback loading, and LazyLoader __class__ swaps complete."
)
