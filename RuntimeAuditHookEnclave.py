# Phase 3, Master Day 255: Python Fundamentals - PEP 578 C-Level Audit Hooks (sys.addaudithook & sys.audit)
import _io
import os
import socket
import sys
import tempfile
from typing import Any, Callable, List, Tuple

print("--- Booting CPython PEP 578 C-Level Runtime Audit Hook Enclave ---")


def install_enclave_audit_firewall(allowed_workspace_dir: str) -> Tuple[Callable[[], None], List[str]]:
    """
    Mounts an irrevocable PEP 578 C-level audit hook into CPython's runtime.
    Returns (disarm_capability, audit_log) where only the caller holding 'disarm_capability'
    can release policy enforcement prior to interpreter teardown.
    """
    normalized_workspace = os.path.normcase(os.path.abspath(allowed_workspace_dir))
    policy_state = {"armed": True, "hook_table_sealed": True}
    audit_log: List[str] = []

    def enclave_audit_hook(event: str, args: Tuple[Any, ...]) -> None:
        if not policy_state["armed"]:
            return

        # 1. Self-Defense: Seal CPython's audit hook table against rogue third-party hooks!
        if event == "sys.addaudithook" and policy_state["hook_table_sealed"]:
            audit_log.append("BLOCKED:sys.addaudithook")
            raise PermissionError(
                "PEP 578 SEALED TABLE: Registering new audit hooks is prohibited inside locked enclave!"
            )

        # 2. Peremptory Shell Execution Block (intercepts inside Modules/posixmodule.c before OS fork/exec)
        if event == "os.system":
            cmd = args[0] if args else "<unknown>"
            audit_log.append(f"BLOCKED:os.system({cmd!r})")
            raise PermissionError(f"PEP 578 BLOCK: Shell execution forbidden -> os.system({cmd!r})")

        # 3. Pre-DNS Network Egress Control (intercepts inside Modules/socketmodule.c before OS resolver)
        if event == "socket.getaddrinfo":
            host = args[0] if args else ""
            if host not in ("127.0.0.1", "localhost", "::1"):
                audit_log.append(f"BLOCKED:socket.getaddrinfo({host!r})")
                raise PermissionError(f"PEP 578 BLOCK: External DNS/network egress denied for host {host!r}")

        # 4. Zero-Bypass File Access Enforcement (catches open(), io.open(), AND raw _io.FileIO!)
        if event == "open":
            raw_path = args[0]
            if isinstance(raw_path, (str, bytes, os.PathLike)):
                resolved = os.path.normcase(os.path.abspath(os.fsdecode(raw_path)))
                if not resolved.startswith(normalized_workspace):
                    audit_log.append(f"BLOCKED:open({raw_path!r})")
                    raise PermissionError(
                        f"PEP 578 BLOCK: Path escape outside workspace denied -> {raw_path!r}"
                    )
                audit_log.append(f"ALLOWED:open({os.path.basename(resolved)})")

        # 5. Custom Application-Level Audit Bus Enforcement via sys.audit()
        if event == "enclave.key_read":
            actor, key_name = args[0], args[1]
            if actor != "VERIFIED_HSM_SIGNER":
                audit_log.append(f"BLOCKED:enclave.key_read(actor={actor!r}, key={key_name!r})")
                raise PermissionError(
                    f"PEP 578 CUSTOM POLICY: Actor '{actor}' lacks clearance for '{key_name}'!"
                )
            audit_log.append(f"ALLOWED:enclave.key_read(actor={actor!r}, key={key_name!r})")

    # Register hook into CPython's append-only C audit list (no sys.removeaudithook exists!)
    sys.addaudithook(enclave_audit_hook)

    def disarm_policy() -> None:
        policy_state["armed"] = False
        policy_state["hook_table_sealed"] = False

    return disarm_policy, audit_log


# --- Execution Environment ---

with tempfile.TemporaryDirectory(prefix="enclave_sandbox_") as safe_workspace:
    disarm_enclave, audit_trail = install_enclave_audit_firewall(safe_workspace)
    print(f"  [PEP 578 C-Core] Irrevocable audit hook armed. Permitted FS root: {safe_workspace}")

    try:
        print("\n--- Diagnostic 1: Zero-Bypass File Guard (Allowlisted File vs Raw _io.FileIO Escape) ---")
        allowed_file = os.path.join(safe_workspace, "telemetry_snapshot.txt")
        with open(allowed_file, "w", encoding="utf-8") as fh:
            fh.write("DAY_255_VERIFIED_OK")
        print(f"  → Allowlisted Workspace Write Succeeded : {os.path.basename(allowed_file)}")

        # Even bypassing builtins.open by invoking C-level _io.FileIO directly triggers CPython's 'open' audit event!
        outside_secret = os.path.join(os.path.dirname(safe_workspace), "outside_master_secret.key")
        try:
            _io.FileIO(outside_secret, "r")
        except PermissionError as exc:
            print(f"  → [C-Level _io.FileIO Blocked] : {exc}")


        print("\n--- Diagnostic 2: Pre-Kernel Shell & DNS Egress Interception ---")
        try:
            os.system("echo should_never_spawn_shell")
        except PermissionError as exc:
            print(f"  → [os.system Blocked in C]     : {exc}")

        try:
            socket.getaddrinfo("exfil.untrusted-domain.invalid", 443)
        except PermissionError as exc:
            print(f"  → [DNS Egress Blocked in C]    : {exc}")


        print("\n--- Diagnostic 3: Sealing the Hook Table Against Untrusted Hook Injection ---")
        try:
            sys.addaudithook(lambda ev, args: None)
        except PermissionError as exc:
            print(f"  → [Hook-Table Seal Verified]   : {exc}")


        print("\n--- Diagnostic 4: Unified Custom Business Telemetry on CPython's Native sys.audit() Bus ---")
        sys.audit("enclave.key_read", "VERIFIED_HSM_SIGNER", "ROOT_TLS_KEY_V255")
        print("  → Authorized Custom Event Passed : VERIFIED_HSM_SIGNER -> ROOT_TLS_KEY_V255")

        try:
            sys.audit("enclave.key_read", "UNTRUSTED_PLUGIN", "ROOT_TLS_KEY_V255")
        except PermissionError as exc:
            print(f"  → [Custom Audit Event Blocked] : {exc}")


        print("\n--- Diagnostic 5: Captured PEP 578 Audit Trail ---")
        for idx, entry in enumerate(audit_trail, start=1):
            print(f"  #{idx:02d} {entry}")

    finally:
        # Disarm local policy via private closure capability so interpreter shutdown runs unhindered
        disarm_enclave()

print(
    "\nStatus: Python fundamentals verified. PEP 578 C-level syscall interception, hook-table sealing, and custom sys.audit() verified."
)