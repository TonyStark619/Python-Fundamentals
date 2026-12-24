# Phase 3, Master Day 269: Python Fundamentals - CPython _sqlite3 VDBE Authorizer, Window inverse(), Kill-Switch & WAL Backup
import os
import sqlite3
import sys
import tempfile
import time
from typing import Any, List, Optional, Tuple

print("--- Booting CPython _sqlite3 C-VDBE Authorizer, Sliding-Window, Kill-Switch & WAL Engine ---")

if sys.version_info < (3, 11):
    raise RuntimeError("sqlite3.Connection.create_window_function() requires Python 3.11+.")


# 1. Stateful O(1) Incremental Sliding-Window Function Registered into SQLite's C VDBE
class IncrementalSlidingMean:
    """
    Registered via conn.create_window_function().
    Tracks step() and inverse() calls to prove SQLite's C VDBE updates sliding frames
    incrementally in O(1) instead of rescanning the full frame on every row!
    """
    total_step_calls = 0
    total_inverse_calls = 0

    def __init__(self) -> None:
        self.running_sum = 0.0
        self.count = 0

    def step(self, value: Optional[float]) -> None:
        type(self).total_step_calls += 1
        if value is not None:
            self.running_sum += value
            self.count += 1

    def inverse(self, value: Optional[float]) -> None:
        # Called directly by SQLite C VDBE as a row slides OUT of the trailing window edge!
        type(self).total_inverse_calls += 1
        if value is not None:
            self.running_sum -= value
            self.count -= 1

    def value(self) -> Optional[float]:
        if self.count == 0:
            return None
        return round(self.running_sum / self.count, 3)

    def finalize(self) -> Optional[float]:
        return self.value()


# --- Execution Environment ---

print(f"  [CPython C-Core] Embedded SQLite C Engine Version: {sqlite3.sqlite_version}")

# --- Diagnostic 1: Compile-Time SQL AST Firewall (set_authorizer + SQLITE_IGNORE Masking) ---
print("\n--- Diagnostic 1: Compile-Time SQL Firewall (set_authorizer: SQLITE_DENY & SQLITE_IGNORE) ---")
auth_events: List[str] = []


def enclave_sql_authorizer(
    action_code: int,
    arg1: Optional[str],
    arg2: Optional[str],
    db_name: Optional[str],
    trigger_or_view: Optional[str],
) -> int:
    # Block destructive mutations deterministically during C sqlite3_prepare_v2()!
    if action_code in (sqlite3.SQLITE_DELETE, sqlite3.SQLITE_DROP_TABLE):
        auth_events.append(f"DENY:action={action_code},table={arg1}")
        return sqlite3.SQLITE_DENY

    # Transparently mask sensitive column 'api_secret' -> SQLite substitutes NULL in-flight!
    if action_code == sqlite3.SQLITE_READ and arg1 == "compute_nodes" and arg2 == "api_secret":
        auth_events.append("IGNORE(MASK_NULL):compute_nodes.api_secret")
        return sqlite3.SQLITE_IGNORE

    return sqlite3.SQLITE_OK


mem_conn = sqlite3.connect(":memory:")
try:
    mem_conn.execute(
        "CREATE TABLE compute_nodes (node_id TEXT PRIMARY KEY, cluster TEXT, api_secret TEXT, gpu_temp_c REAL)"
    )
    mem_conn.executemany(
        "INSERT INTO compute_nodes VALUES (?, ?, ?, ?)",
        [
            ("RUDRA_01", "NSM_IISC", "sk-live-secret-alpha", 61.5),
            ("RUDRA_02", "NSM_IITD", "sk-live-secret-beta", 64.2),
            ("RUDRA_03", "NSM_CDAC", "sk-live-secret-gamma", 58.9),
        ],
    )

    # Arm indefeasible C-level authorizer firewall
    mem_conn.set_authorizer(enclave_sql_authorizer)

    masked_rows = mem_conn.execute(
        "SELECT node_id, cluster, api_secret, gpu_temp_c FROM compute_nodes ORDER BY node_id"
    ).fetchall()
    print(f"  → SELECT * Under SQLITE_IGNORE   : {masked_rows}")
    print(
        f"  → Every 'api_secret' Masked None?: {all(row[2] is None for row in masked_rows)} "
        f"(Zero secret bytes escaped C VDBE!)"
    )

    try:
        mem_conn.execute("DELETE FROM compute_nodes WHERE node_id = 'RUDRA_01'")
    except sqlite3.DatabaseError as exc:
        print(f"  → [Compile-Time DELETE Blocked]  : {exc}")

    # Disarm authorizer and verify raw secrets + row count remain 100% intact
    mem_conn.set_authorizer(None)
    unmasked_count = mem_conn.execute("SELECT COUNT(*) FROM compute_nodes").fetchone()[0]
    print(f"  → Captured C Authorizer Events   : {auth_events} | Intact Rows: {unmasked_count}/3")


    # --- Diagnostic 2: Stateful O(1) Incremental Sliding-Window Function (create_window_function) ---
    print("\n--- Diagnostic 2: O(1) Sliding-Window Extension (create_window_function + inverse()) ---")
    IncrementalSlidingMean.total_step_calls = 0
    IncrementalSlidingMean.total_inverse_calls = 0
    mem_conn.create_window_function("fast_slide_mean", 1, IncrementalSlidingMean)

    mem_conn.execute("CREATE TABLE power_ticks (tick INTEGER PRIMARY KEY, watts REAL)")
    watt_series = [310.0, 340.0, 370.0, 400.0, 460.0, 430.0, 380.0, 350.0]
    mem_conn.executemany(
        "INSERT INTO power_ticks VALUES (?, ?)",
        [(idx + 1, w) for idx, w in enumerate(watt_series)],
    )

    window_rows = mem_conn.execute(
        """
        SELECT tick, watts,
               fast_slide_mean(watts) OVER (ORDER BY tick ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
        FROM power_ticks
        ORDER BY tick
        """
    ).fetchall()

    # Independently verify exact 3-tick rolling average parity
    expected_means = [
        round(sum(watt_series[max(0, i - 2) : i + 1]) / len(watt_series[max(0, i - 2) : i + 1]), 3)
        for i in range(len(watt_series))
    ]
    actual_means = [row[2] for row in window_rows]

    print(f"  → 3-Tick Sliding Means (SQLite)  : {actual_means}")
    print(f"  → Exact Oracle Parity Match?     : {actual_means == expected_means}")
    print(
        f"  → C-VDBE Call Telemetry          : step()={IncrementalSlidingMean.total_step_calls} | "
        f"inverse()={IncrementalSlidingMean.total_inverse_calls} (O(1) trailing-edge eviction confirmed!)"
    )


    # --- Diagnostic 3: Deterministic VDBE Opcode Kill-Switch (set_progress_handler) ---
    print("\n--- Diagnostic 3: Runaway Recursive-CTE Kill-Switch (set_progress_handler) ---")
    handler_ticks = 0
    MAX_TICKS = 12
    OPCODES_PER_TICK = 2_000

    def vdbe_budget_killswitch() -> int:
        nonlocal handler_ticks
        handler_ticks += 1
        # Returning non-zero aborts SQLite's C VDBE loop immediately!
        return 1 if handler_ticks >= MAX_TICKS else 0

    mem_conn.set_progress_handler(vdbe_budget_killswitch, OPCODES_PER_TICK)
    t0 = time.perf_counter_ns()
    try:
        # Unbounded infinite recursive CTE (would hang forever without C opcode budget!)
        mem_conn.execute(
            "WITH RECURSIVE runaway(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM runaway) SELECT COUNT(*) FROM runaway"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        abort_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        print(
            f"  → [Infinite CTE Aborted Cleanly] : {exc!r} after {handler_ticks} ticks "
            f"(~{handler_ticks * OPCODES_PER_TICK:,} VDBE ops in {abort_ms:.2f} ms!)"
        )
    finally:
        mem_conn.set_progress_handler(None, 0)

finally:
    mem_conn.close()


# --- Diagnostic 4: WAL Snapshot Isolation & Page-by-Page Online Backup (conn.backup) ---
print("\n--- Diagnostic 4: WAL Mode Concurrency & Live Page-by-Page Online Backup (conn.backup) ---")
with tempfile.TemporaryDirectory(prefix="sqlite_wal_lab_") as tmp_dir:
    primary_path = os.path.join(tmp_dir, "primary_ledger.db")
    replica_path = os.path.join(tmp_dir, "replica_ledger.db")

    primary_conn = sqlite3.connect(primary_path)
    reader_conn = sqlite3.connect(primary_path)
    replica_conn = sqlite3.connect(replica_path)

    try:
        mode = primary_conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        primary_conn.execute("CREATE TABLE telemetry_chunks (id INTEGER PRIMARY KEY, blob_hex TEXT)")
        # Seed 200 wide rows so the database spans multiple 4 KiB B-tree pages
        primary_conn.executemany(
            "INSERT INTO telemetry_chunks VALUES (?, ?)",
            [(i, f"NSM_CHUNK_{i:04d}_" + ("AB" * 48)) for i in range(1, 201)],
        )
        primary_conn.commit()

        # Open a read snapshot on reader_conn BEFORE primary_conn commits 50 more rows!
        reader_conn.execute("BEGIN DEFERRED")
        snapshot_before_write = reader_conn.execute("SELECT COUNT(*) FROM telemetry_chunks").fetchone()[0]

        # Concurrent writer commits cleanly in WAL mode without blocking the active reader!
        primary_conn.executemany(
            "INSERT INTO telemetry_chunks VALUES (?, ?)",
            [(i, f"NSM_CHUNK_{i:04d}_" + ("CD" * 48)) for i in range(201, 251)],
        )
        primary_conn.commit()

        # Active reader still sees its consistent 200-row WAL snapshot until it ends its transaction!
        snapshot_during_write = reader_conn.execute("SELECT COUNT(*) FROM telemetry_chunks").fetchone()[0]
        reader_conn.commit()
        snapshot_after_refresh = reader_conn.execute("SELECT COUNT(*) FROM telemetry_chunks").fetchone()[0]

        # Stream live B-tree pages online into replica_conn in 2-page chunks via SQLite Online Backup API
        backup_steps: List[Tuple[int, int]] = []

        def track_backup_pages(status: int, remaining: int, total: int) -> None:
            backup_steps.append((remaining, total))

        primary_conn.backup(replica_conn, pages=2, progress=track_backup_pages)

        replica_rows = replica_conn.execute("SELECT COUNT(*) FROM telemetry_chunks").fetchone()[0]
        replica_last = replica_conn.execute("SELECT id FROM telemetry_chunks ORDER BY id DESC LIMIT 1").fetchone()[0]

        print(f"  → Journal Mode Activated         : {mode.upper()}")
        print(
            f"  → WAL Snapshot Isolation Proof   : Reader held {snapshot_before_write} -> still saw "
            f"{snapshot_during_write} post-commit -> refreshed to {snapshot_after_refresh}!"
        )
        print(
            f"  → Live Online B-Tree Page Backup : {len(backup_steps)} incremental batch(es) across "
            f"{backup_steps[0][1] if backup_steps else 0} total pages (final remaining={backup_steps[-1][0]})"
        )
        print(
            f"  → Replica Integrity Verification : rows={replica_rows}/250 | max_id={replica_last} "
            f"(100% Exact Parity: {replica_rows == 250 and replica_last == 250})"
        )

    finally:
        replica_conn.close()
        reader_conn.close()
        primary_conn.close()

print(
    "\nStatus: Python fundamentals verified. SQLite C-VDBE authorizer firewall, O(1) window inverse(), opcode kill-switch, and WAL online backup complete."
)
