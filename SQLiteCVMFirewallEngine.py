# Phase 3, Master Day 250: Python Fundamentals - SQLite C-VM Authorizer Firewall, Opcode Watchdog & Extensions
import re
import sqlite3
from typing import List, Optional

print("--- Booting CPython Embedded SQLite C-VM Firewall & Extension Engine ---")


# 1. Custom Stateful Aggregate Mounted Directly into SQLite's C Query Engine
class TrimmedMeanAggregate:
    """
    Computes an outlier-resistant trimmed mean by discarding the single lowest and
    single highest observation whenever 3 or more non-null values are accumulated.
    """
    def __init__(self) -> None:
        self._values: List[float] = []

    def step(self, value: Optional[float]) -> None:
        if value is not None:
            self._values.append(float(value))

    def finalize(self) -> Optional[float]:
        if not self._values:
            return None
        if len(self._values) < 3:
            return round(sum(self._values) / len(self._values), 3)
        ordered = sorted(self._values)
        core = ordered[1:-1]
        return round(sum(core) / len(core), 3)


# 2. Custom Natural Semantic-Version Collation for SQL ORDER BY
def semver_collation(left: str, right: str) -> int:
    """Orders 'v1.2.9' strictly BEFORE 'v1.10.1' (fixing lexicographic string sorting)."""
    left_parts = tuple(int(part) for part in re.findall(r"\d+", left))
    right_parts = tuple(int(part) for part in re.findall(r"\d+", right))
    if left_parts < right_parts:
        return -1
    if left_parts > right_parts:
        return 1
    return 0


# 3. Compile-Time C-Engine Capability Firewall (sqlite3_set_authorizer)
SQLITE_RECURSIVE_CODE = getattr(sqlite3, "SQLITE_RECURSIVE", 33)
SAFE_READONLY_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    SQLITE_RECURSIVE_CODE,
}


def zero_trust_sql_authorizer(
    action_code: int,
    arg1: Optional[str],
    arg2: Optional[str],
    db_name: Optional[str],
    source_name: Optional[str],
) -> int:
    """
    Invoked by SQLite's C SQL compiler BEFORE execution begins:
      - SQLITE_IGNORE on secret_token replaces the column with NULL without crashing the query.
      - SQLITE_DENY aborts compilation for any write, schema mutation, or PRAGMA call.
    """
    if action_code == sqlite3.SQLITE_READ and arg1 == "cluster_nodes" and arg2 == "secret_token":
        print("    [C-Compiler Firewall] Masked sensitive column 'cluster_nodes.secret_token' -> NULL (SQLITE_IGNORE)")
        return sqlite3.SQLITE_IGNORE

    if action_code in SAFE_READONLY_ACTIONS:
        return sqlite3.SQLITE_OK

    print(
        f"    [C-Compiler Firewall] Denied unauthorized SQL action_code={action_code} "
        f"(target={arg1!r}, detail={arg2!r})"
    )
    return sqlite3.SQLITE_DENY


# 4. Deterministic SQLite C-VM Opcode Budget Watchdog (sqlite3_progress_handler)
class VMOpcodeWatchdog:
    def __init__(self, opcodes_per_tick: int, max_ticks: int):
        self.opcodes_per_tick = opcodes_per_tick
        self.max_ticks = max_ticks
        self.ticks_seen = 0

    def reset(self) -> None:
        self.ticks_seen = 0

    def __call__(self) -> int:
        self.ticks_seen += 1
        if self.ticks_seen > self.max_ticks:
            # Returning non-zero instructs SQLite's C VM to abort immediately!
            return 1
        return 0


# --- Execution Environment ---

conn = sqlite3.connect(":memory:")

try:
    # Phase 1: Bootstrap schema and seed telemetry records BEFORE arming read-only lockdown
    conn.execute(
        """
        CREATE TABLE cluster_nodes (
            node_id      INTEGER PRIMARY KEY,
            cluster_zone TEXT NOT NULL,
            firmware_ver TEXT NOT NULL,
            latency_ms   REAL NOT NULL,
            secret_token TEXT NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO cluster_nodes VALUES (?, ?, ?, ?, ?)",
        [
            (1, "BLR_EDGE", "v1.10.2", 14.2, "TOK_SECRET_ALPHA"),
            (2, "BLR_EDGE", "v1.2.9",  15.0, "TOK_SECRET_BETA"),
            (3, "BLR_EDGE", "v1.2.15", 13.8, "TOK_SECRET_GAMMA"),
            (4, "BLR_EDGE", "v1.9.0",  999.9, "TOK_SECRET_OUTLIER"),  # Extreme spike outlier!
            (5, "MUM_CORE", "v2.0.1",  8.5,  "TOK_SECRET_DELTA"),
        ],
    )

    # Register custom C-boundary aggregate and collation
    conn.create_aggregate("TRIMMED_MEAN", 1, TrimmedMeanAggregate)
    conn.create_collation("SEMVER", semver_collation)

    # Arm compile-time security firewall and C-VM opcode watchdog (check every 500 VM opcodes, abort after 4 ticks)
    conn.set_authorizer(zero_trust_sql_authorizer)
    watchdog = VMOpcodeWatchdog(opcodes_per_tick=500, max_ticks=4)
    conn.set_progress_handler(watchdog, watchdog.opcodes_per_tick)

    print("\n--- Diagnostic 1: Column-Level SQLITE_IGNORE Masking + SEMVER Collation ---")
    watchdog.reset()
    rows = conn.execute(
        """
        SELECT node_id, firmware_ver, latency_ms, secret_token
        FROM cluster_nodes
        ORDER BY firmware_ver COLLATE SEMVER ASC
        """
    ).fetchall()
    for node_id, fw, lat, tok in rows:
        print(f"  → Node #{node_id} | Firmware: {fw:<7} | Latency: {lat:5.1f} ms | secret_token: {tok!r}")

    print("\n--- Diagnostic 2: Stateful Python TRIMMED_MEAN Aggregate Inside C Query Planner ---")
    watchdog.reset()
    agg_row = conn.execute(
        """
        SELECT cluster_zone, ROUND(AVG(latency_ms), 2), TRIMMED_MEAN(latency_ms)
        FROM cluster_nodes
        WHERE cluster_zone = 'BLR_EDGE'
        GROUP BY cluster_zone
        """
    ).fetchone()
    print(
        f"  → Zone '{agg_row[0]}' | Raw AVG (Skewed by 999.9 spike): {agg_row[1]} ms | "
        f"TRIMMED_MEAN (Outliers Discarded): {agg_row[2]} ms"
    )

    print("\n--- Diagnostic 3: Blocking Destructive SQL Injection at C Compile Time (SQLITE_DENY) ---")
    watchdog.reset()
    try:
        conn.execute("DELETE FROM cluster_nodes WHERE node_id = 1")
    except sqlite3.DatabaseError as exc:
        print(f"  → [Blocked Destructive DELETE] {exc}")

    try:
        conn.execute("DROP TABLE cluster_nodes")
    except sqlite3.DatabaseError as exc:
        print(f"  → [Blocked Schema DROP]        {exc}")

    print("\n--- Diagnostic 4: Killing an Infinite Recursive Query via C-VM Opcode Watchdog ---")
    watchdog.reset()
    try:
        conn.execute(
            """
            WITH RECURSIVE infinite_loop(n) AS (
                SELECT 1
                UNION ALL
                SELECT n + 1 FROM infinite_loop
            )
            SELECT COUNT(*) FROM infinite_loop
            """
        ).fetchone()
    except sqlite3.OperationalError as exc:
        budget = watchdog.opcodes_per_tick * watchdog.max_ticks
        print(
            f"  → [C-VM Watchdog Fired] Infinite CTE aborted after ~{budget:,} SQLite VM opcodes: {exc}"
        )

finally:
    conn.set_progress_handler(None, 0)
    conn.set_authorizer(None)
    conn.close()

print(
    "\nStatus: Python fundamentals verified. Compile-time SQL firewall, column masking, VM opcode watchdog, and C extensions mastered."
)