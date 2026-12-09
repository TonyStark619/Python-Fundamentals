# Phase 3, Master Day 254: Python Fundamentals - PEP 451 sys.meta_path, HMAC Virtual Loader & LazyLoader
import hashlib
import hmac
import importlib.abc
import importlib.machinery
import importlib.util
import sys
import types
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

print("--- Booting CPython PEP 451 Custom MetaPathFinder, HMAC Loader & LazyLoader Engine ---")

SIGNING_KEY = b"HERMETIC_ENCLAVE_ROOT_KEY_2026"
EXECUTION_AUDIT_LOG: List[str] = []


def sign_source_bytes(source_code: str) -> str:
    return hmac.new(SIGNING_KEY, source_code.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass
class VirtualModuleArtifact:
    source: str
    signature_hex: str
    is_package: bool = False
    lazy_load: bool = False


# 1. PEP 451 Custom Loader: Verifies HMAC Signature BEFORE Compiling or Executing Bytecode
class SignedInMemoryLoader(importlib.abc.Loader):
    def __init__(self, artifact: VirtualModuleArtifact):
        self.artifact = artifact

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> Optional[types.ModuleType]:
        # Returning None delegates standard ModuleType allocation to CPython (required by LazyLoader!)
        return None

    def exec_module(self, module: types.ModuleType) -> None:
        expected_sig = sign_source_bytes(self.artifact.source)
        if not hmac.compare_digest(expected_sig, self.artifact.signature_hex):
            raise ImportError(
                f"HERMETIC INTEGRITY FAILURE: HMAC-SHA256 mismatch on module '{module.__name__}'!"
            )

        EXECUTION_AUDIT_LOG.append(f"EXEC_MODULE:{module.__name__}")
        compiled_code = compile(
            self.artifact.source,
            filename=f"<hermetic://{module.__name__}>",
            mode="exec",
        )
        # Execute compiled bytecode directly inside the CPython-allocated module namespace
        exec(compiled_code, module.__dict__)


# 2. PEP 451 Custom MetaPathFinder Mounted Directly onto sys.meta_path
class HermeticMetaPathFinder(importlib.abc.MetaPathFinder):
    def __init__(self, registry: Dict[str, VirtualModuleArtifact]):
        self.registry = registry

    def find_spec(
        self,
        fullname: str,
        path: Optional[Sequence[str]],
        target: Optional[types.ModuleType] = None,
    ) -> Optional[importlib.machinery.ModuleSpec]:
        artifact = self.registry.get(fullname)
        if artifact is None:
            return None  # Delegate cleanly to downstream sys.meta_path finders

        base_loader: importlib.abc.Loader = SignedInMemoryLoader(artifact)
        effective_loader = (
            importlib.util.LazyLoader(base_loader) if artifact.lazy_load else base_loader
        )

        spec = importlib.machinery.ModuleSpec(
            name=fullname,
            loader=effective_loader,
            origin=f"hermetic://{fullname}",
            is_package=artifact.is_package,
        )
        if artifact.is_package:
            # Non-None submodule_search_locations marks this ModuleSpec as a namespace-capable package
            spec.submodule_search_locations = []
        return spec


# --- Build Zero-Disk Signed Virtual Module Registry ---

PKG_SRC = """
PACKAGE_VERSION = "3.254-hermetic"
"""

ROUTER_SRC = """
def route_cxl_frame(node_id: int, hop_budget: int) -> str:
    return f"CXL3.2::NODE_{node_id:02d}::HOPS={hop_budget}"
"""

HEAVY_ANALYTICS_SRC = """
HEAVY_INIT_EXECUTED = True

def compute_quorum_threshold(faults: int) -> int:
    return (3 * faults) + 1
"""

TAMPERED_PLUGIN_SRC = """
COMPROMISED_PAYLOAD = "NEVER_ALLOWED_TO_COMPILE"
"""

VIRTUAL_REGISTRY: Dict[str, VirtualModuleArtifact] = {
    "hermetic_net": VirtualModuleArtifact(
        source=PKG_SRC,
        signature_hex=sign_source_bytes(PKG_SRC),
        is_package=True,
    ),
    "hermetic_net.router": VirtualModuleArtifact(
        source=ROUTER_SRC,
        signature_hex=sign_source_bytes(ROUTER_SRC),
    ),
    "hermetic_net.heavy_analytics": VirtualModuleArtifact(
        source=HEAVY_ANALYTICS_SRC,
        signature_hex=sign_source_bytes(HEAVY_ANALYTICS_SRC),
        lazy_load=True,  # Wrapped in importlib.util.LazyLoader!
    ),
    "hermetic_net.tampered_plugin": VirtualModuleArtifact(
        source=TAMPERED_PLUGIN_SRC,
        signature_hex="0" * 64,  # Forged/corrupted HMAC signature!
    ),
}


# --- Execution Environment ---

finder = HermeticMetaPathFinder(VIRTUAL_REGISTRY)
# Prepend our custom finder ahead of PathFinder on sys.meta_path
sys.meta_path.insert(0, finder)

try:
    print("\n--- Diagnostic 1: Zero-Disk Signed Package & Submodule Import via Standard 'import' ---")
    import hermetic_net.router as net_router  # type: ignore[import-not-found]

    print(f"  → Module __spec__.origin     : {net_router.__spec__.origin}")
    print(f"  → Live Function Invocation   : {net_router.route_cxl_frame(7, 2)}")
    print(f"  → Audit Log After Eager Load : {EXECUTION_AUDIT_LOG}")


    print("\n--- Diagnostic 2: Deferred Zero-Startup Execution via importlib.util.LazyLoader ---")
    import hermetic_net.heavy_analytics as heavy_mod  # type: ignore[import-not-found]

    # At this moment, heavy_analytics is in sys.modules, yet its code has NOT executed!
    print(f"  → Immediately After 'import' : type={type(heavy_mod).__name__} | isinstance(ModuleType)={isinstance(heavy_mod, types.ModuleType)}")
    print(f"  → Executed Before First Use? : {'EXEC_MODULE:hermetic_net.heavy_analytics' in EXECUTION_AUDIT_LOG} (0 startup cost!)")

    # First attribute read triggers _LazyModule.__getattribute__ -> executes exec_module() ONCE!
    min_nodes = heavy_mod.compute_quorum_threshold(faults=4)
    print(f"  → First Attribute Access     : compute_quorum_threshold(4) -> {min_nodes} nodes")
    print(f"  → Post-Access Class Promoted : type={type(heavy_mod).__name__} (Swapped back to native ModuleType!)")
    print(f"  → Executed Now?              : {'EXEC_MODULE:hermetic_net.heavy_analytics' in EXECUTION_AUDIT_LOG}")


    print("\n--- Diagnostic 3: Blocking Tampered Virtual Module BEFORE compile() Executes ---")
    try:
        import hermetic_net.tampered_plugin  # type: ignore[import-not-found]
    except ImportError as exc:
        print(f"  → [HMAC Attestation Blocked] : {exc}")
        print(f"  → Tampered Module Executed?  : {'EXEC_MODULE:hermetic_net.tampered_plugin' in EXECUTION_AUDIT_LOG}")
        print(f"  → Leaked into sys.modules?   : {'hermetic_net.tampered_plugin' in sys.modules}")

finally:
    # Restore pristine interpreter state
    if finder in sys.meta_path:
        sys.meta_path.remove(finder)
    for mod_name in list(sys.modules):
        if mod_name == "hermetic_net" or mod_name.startswith("hermetic_net."):
            del sys.modules[mod_name]

print(
    "\nStatus: Python fundamentals verified. PEP 451 MetaPathFinder, HMAC-verified virtual loading, and LazyLoader deferred execution complete."
)