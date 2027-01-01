# Phase 3, Master Day 277: Python Fundamentals - PEP 412 Split-Table PyDictObject, hash(-1)==-2 & MappingProxyType
from decimal import Decimal
from fractions import Fraction
import sys
import types
from typing import Dict, List, Tuple

print("--- Booting CPython PyDictObject PEP 412 Split-Table, Mersenne-Hash & MappingProxy Engine ---")


# 1. Uniform-Schema Class Leveraging PEP 412 Shared PyDictKeysObject Across Instances
class ClusterRackTelemetry:
    def __init__(self, rack_id: int, power_kw: int, temp_c: float, hbm_tb: int, region: str):
        self.rack_id = rack_id
        self.power_kw = power_kw
        self.temp_c = temp_c
        self.hbm_tb = hbm_tb
        self.region = region


# --- Execution Environment ---

# --- Diagnostic 1: PEP 412 Key-Sharing Split-Table vs Forced Combined-Table Unsplit Penalty ---
print("\n--- Diagnostic 1: PEP 412 Key-Sharing Split-Table (__dict__) vs Forced Unsplit RAM Penalty ---")

shared_inst = ClusterRackTelemetry(101, 140, 54.5, 64, "VIZAG_GW1")
unsplit_inst = ClusterRackTelemetry(101, 140, 54.5, 64, "VIZAG_GW1")

# Trigger CPython's C-level split -> combined conversion cleanly via a non-Unicode key, then delete it!
# Both __dict__ objects now contain IDENTICAL 5 key-value pairs, yet unsplit_inst is permanently combined!
unsplit_inst.__dict__[0] = "FORCE_COMBINED_TABLE"  # type: ignore[index]
del unsplit_inst.__dict__[0]                       # type: ignore[misc]

plain_combined_dict = dict(shared_inst.__dict__)

shared_dict_bytes = sys.getsizeof(shared_inst.__dict__)
unsplit_dict_bytes = sys.getsizeof(unsplit_inst.__dict__)
plain_dict_bytes = sys.getsizeof(plain_combined_dict)

assert shared_inst.__dict__ == unsplit_inst.__dict__ == plain_combined_dict

# Measure aggregate RAM across 4,000 uniform vs 4,000 unsplit instances!
COUNT = 4_000
uniform_fleet = [ClusterRackTelemetry(i, 140, 55.0, 64, "IND_CORE") for i in range(COUNT)]
divergent_fleet = [ClusterRackTelemetry(i, 140, 55.0, 64, "IND_CORE") for i in range(COUNT)]
for idx, rec in enumerate(divergent_fleet):
    # Divergent dynamic attributes per instance break PEP 412 key sharing in production code!
    setattr(rec, f"adhoc_probe_{idx % 12}", idx)

uniform_dict_ram = sum(sys.getsizeof(r.__dict__) for r in uniform_fleet)
divergent_dict_ram = sum(sys.getsizeof(r.__dict__) for r in divergent_fleet)

print(
    f"  → Identical 5-Key __dict__ Sizes : Split={shared_dict_bytes} B | "
    f"Forced-Combined={unsplit_dict_bytes} B | Standalone dict={plain_dict_bytes} B"
)
print(
    f"  → Content Equality Verified?     : {shared_inst.__dict__ == unsplit_inst.__dict__} "
    f"(Combined is {unsplit_dict_bytes / shared_dict_bytes:.2f}x heavier for identical data!)"
)
print(
    f"  → 4,000-Instance __dict__ Fleet  : Uniform PEP-412={uniform_dict_ram:,} B vs "
    f"Dynamic-Attr={divergent_dict_ram:,} B ({divergent_dict_ram / uniform_dict_ram:.2f}x bloat!)"
)


# --- Diagnostic 2: sys.hash_info, SipHash-1-3, hash(-1)==-2 Sentinel & Mersenne-Prime Equivalence ---
print("\n--- Diagnostic 2: sys.hash_info, C-API hash(-1)==-2 Sentinel & Cross-Type Mersenne Hashing ---")
hi = sys.hash_info
P = hi.modulus  # 2**61 - 1 on 64-bit CPython (2**31 - 1 on 32-bit)

print(
    f"  → Active CPython Hash ABI        : algo={hi.algorithm!r} | width={hi.width}-bit | "
    f"Mersenne Modulus P=2^{P.bit_length()}-1 ({P:,})"
)
print(
    f"  → C-API Error-Sentinel Proof     : hash(-1) == {hash(-1)} | hash(-2) == {hash(-2)} "
    f"(C PyObject_Hash reserves -1 for PyErr!)"
)
print(
    f"  → Mersenne Modular Reduction     : hash(P)={hash(P)} | hash(P*777 + 277)={hash(P * 777 + 277)} "
    f"| hash(inf)={hash(float('inf')):,} (hi.inf={hi.inf:,})"
)

# Prove universal cross-type equality-hash invariant across 5 numeric types (and modular inverse for 1/2!)
equiv_int_values = [10, 10.0, Decimal("10.00"), Fraction(20, 2), complex(10, 0)]
int_hashes = {hash(v) for v in equiv_int_values}

equiv_half_values = [0.5, Decimal("0.5"), Fraction(1, 2)]
half_hashes = {hash(v) for v in equiv_half_values}
expected_inv_two = pow(2, -1, P)

print(f"  → 5-Type Integer Hash Parity     : all equal 10 -> unique hashes={int_hashes} (Exact 1 hash!)")
print(
    f"  → 3-Type Rational (1/2) Parity   : hashes={half_hashes} | "
    f"Matches pow(2, -1, P)={expected_inv_two:,}? {half_hashes == {expected_inv_two}}"
)


# --- Diagnostic 3: Compact Dict 2/3-Load Resize Cliffs & DKIX_DUMMY Tombstone Retention ---
print("\n--- Diagnostic 3: Compact PyDictObject 2/3-Load Resize Cliffs & Tombstone Non-Shrinking ---")
growing: Dict[int, int] = {}
resize_cliffs: List[Tuple[int, int, int]] = []
prev_sz = sys.getsizeof(growing)

for k in range(1, 50):
    growing[k] = k * 10
    cur_sz = sys.getsizeof(growing)
    if cur_sz != prev_sz:
        resize_cliffs.append((k, prev_sz, cur_sz))
        prev_sz = cur_sz

size_at_49 = sys.getsizeof(growing)
# Delete 48 of 49 keys -> CPython writes DKIX_DUMMY tombstones and does NOT shrink the backing array!
for k in range(1, 49):
    del growing[k]
size_after_48_deletes = sys.getsizeof(growing)
growing.clear()
size_after_clear = sys.getsizeof(growing)

print(f"  → Compact Dict Growth Cliffs     : {resize_cliffs} (len, old_bytes, new_bytes)")
print(
    f"  → Tombstone Retention Audit      : 49 keys={size_at_49} B -> after 48 dels (1 key left)="
    f"{size_after_48_deletes} B (No shrink!) -> .clear()={size_after_clear} B"
)


# --- Diagnostic 4: O(1) Zero-Copy Live Immutable Views via types.MappingProxyType ---
print("\n--- Diagnostic 4: Zero-Copy Live Immutable Dict Views (types.MappingProxyType) ---")
large_policy_backing: Dict[str, int] = {f"RULE_{i:05d}": i for i in range(10_000)}
large_policy_backing["RAISE_INCIDENT_HOURS"] = 72
read_only_view = types.MappingProxyType(large_policy_backing)

backing_bytes = sys.getsizeof(large_policy_backing)
proxy_bytes = sys.getsizeof(read_only_view)

# Mutate backing dict directly -> zero-copy proxy reflects live update immediately!
large_policy_backing["RAISE_INCIDENT_HOURS"] = 48
live_reflected = read_only_view["RAISE_INCIDENT_HOURS"]

try:
    read_only_view["RAISE_INCIDENT_HOURS"] = 999  # type: ignore[index]
except TypeError as exc:
    blocked_msg = str(exc)

print(
    f"  → Zero-Copy Footprint Proof      : Backing 10,001-key dict={backing_bytes:,} B vs "
    f"MappingProxyType={proxy_bytes} B (Constant O(1) wrapper!)"
)
print(f"  → Live Coherency After Backing Up: read_only_view['RAISE_INCIDENT_HOURS'] = {live_reflected} (Zero stale copy!)")
print(f"  → [External Write Blocked]       : {blocked_msg}")

print(
    "\nStatus: Python fundamentals verified. PEP 412 split-table dicts, Mersenne-prime hashing, resize cliffs, and MappingProxyType complete."
)
