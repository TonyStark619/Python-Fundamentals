# Phase 3, Master Day 252: Python Fundamentals - Live PyThreadState Sampling (sys._current_frames) & faulthandler
import faulthandler
import io
import sys
import tempfile
import threading
import time
import traceback
import types
from typing import Dict, List, Optional, Tuple

print("--- Booting CPython Live PyThreadState Sampling & C-Level Faulthandler Engine ---")


# 1. Worker Routine Simulating a Bounded Circular Lock Wait (Cleanly self-recovers after timeout)
def execute_transactional_worker(
    worker_name: str,
    first_lock: threading.Lock,
    first_lock_name: str,
    second_lock: threading.Lock,
    second_lock_name: str,
    my_ready_event: threading.Event,
    peer_ready_event: threading.Event,
    wait_timeout_sec: float,
) -> None:
    """
    Acquires 'first_lock', synchronizes with peer, and blocks attempting to acquire 'second_lock'.
    Notice 'held_resource' and 'awaited_resource' live purely in this frame's f_locals!
    """
    first_lock.acquire()
    try:
        held_resource = first_lock_name
        awaited_resource = second_lock_name

        # Signal watchdog/peer that first lock is held, then wait for peer to hold its lock
        my_ready_event.set()
        peer_ready_event.wait(timeout=1.0)

        # Enter real OS-level lock wait (bounded by timeout so script exits deterministically)
        acquired_second = second_lock.acquire(timeout=wait_timeout_sec)
        if acquired_second:
            second_lock.release()
    finally:
        first_lock.release()


def locate_frame_by_function(top_frame: types.FrameType, target_fn_name: str) -> Optional[types.FrameType]:
    """Walks the C-level PyFrameObject f_back linked list without pausing the target thread."""
    curr: Optional[types.FrameType] = top_frame
    while curr is not None:
        if curr.f_code.co_name == target_fn_name:
            return curr
        curr = curr.f_back
    return None


def detect_coffman_circular_wait(wait_for_edges: Dict[str, str]) -> Optional[List[str]]:
    """Detects a directed cycle in the sampled Resource-Allocation Graph (Worker <-> Resource)."""
    visited: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    for start_node in wait_for_edges:
        if visited.get(start_node, 0) != 0:
            continue
        path: List[str] = []
        path_index: Dict[str, int] = {}
        curr: Optional[str] = start_node

        while curr is not None and curr in wait_for_edges:
            if curr in path_index:
                cycle = path[path_index[curr] :] + [curr]
                return cycle
            if visited.get(curr, 0) == 2:
                break
            visited[curr] = 1
            path_index[curr] = len(path)
            path.append(curr)
            curr = wait_for_edges.get(curr)

        for node in path:
            visited[node] = 2
    return None


# --- Execution Environment ---

lock_gpu_pool = threading.Lock()
lock_wal_ledger = threading.Lock()
worker_a_ready = threading.Event()
worker_b_ready = threading.Event()

# Spawn two workers that acquire opposing locks in opposite order (Classic Coffman AB-BA Circular Wait)
thread_a = threading.Thread(
    name="WORKER_GPU_INGEST",
    target=execute_transactional_worker,
    args=("WORKER_GPU_INGEST", lock_gpu_pool, "LOCK_GPU_POOL", lock_wal_ledger, "LOCK_WAL_LEDGER", worker_a_ready, worker_b_ready, 0.45),
)
thread_b = threading.Thread(
    name="WORKER_LEDGER_SYNC",
    target=execute_transactional_worker,
    args=("WORKER_LEDGER_SYNC", lock_wal_ledger, "LOCK_WAL_LEDGER", lock_gpu_pool, "LOCK_GPU_POOL", worker_b_ready, worker_a_ready, 0.45),
)

thread_a.start()
thread_b.start()

# Wait until BOTH workers hold their first lock and enter the OS-level wait on their second lock
worker_a_ready.wait(timeout=1.0)
worker_b_ready.wait(timeout=1.0)
time.sleep(0.05)

try:
    print("\n--- Diagnostic 1: Zero-Overhead Live PyThreadState Sampling (sys._current_frames) ---")
    live_frames: Dict[int, types.FrameType] = sys._current_frames()
    thread_names: Dict[int, str] = {t.ident: t.name for t in threading.enumerate() if t.ident is not None}

    # Directed Resource-Allocation Graph:
    #   Worker -> Awaited Resource  AND  Held Resource -> Worker
    rag_edges: Dict[str, str] = {}
    sampled_workers: List[Tuple[str, int, str, int]] = []

    for tid, top_frame in live_frames.items():
        t_name = thread_names.get(tid, f"Thread-{tid}")
        worker_frame = locate_frame_by_function(top_frame, "execute_transactional_worker")

        if worker_frame is not None:
            # Extract full call stack and read live local variables straight from the stalled frame!
            stack_summary = traceback.extract_stack(top_frame)
            leaf_call = stack_summary[-1]
            frame_locals = worker_frame.f_locals

            w_name = frame_locals["worker_name"]
            held = frame_locals["held_resource"]
            awaited = frame_locals["awaited_resource"]

            rag_edges[w_name] = awaited
            rag_edges[held] = w_name
            sampled_workers.append((w_name, tid, leaf_call.name, leaf_call.lineno))

            print(
                f"  → Sampled Stalled Thread '{w_name}' (OS TID={tid})\n"
                f"      * Top Active Frame : {leaf_call.name}() at line {leaf_call.lineno}\n"
                f"      * Live f_locals    : HOLDS '{held}' ---> WAITING ON '{awaited}'"
            )

    print("\n--- Diagnostic 2: Automated Coffman Circular-Wait Cycle Resolution ---")
    detected_cycle = detect_coffman_circular_wait(rag_edges)
    if detected_cycle:
        print(f"  → [DEADLOCK CYCLE ISOLATED] {' -> '.join(detected_cycle)}")
    else:
        print("  → No circular wait detected.")

    print("\n--- Diagnostic 3: C-Level OS-FD Traceback Dump via faulthandler.dump_traceback() ---")
    # Prove faulthandler writes straight to an OS file descriptor (rejecting Python-heap io.StringIO!)
    try:
        faulthandler.dump_traceback(file=io.StringIO(), all_threads=True)
    except io.UnsupportedOperation as exc:
        print(f"  → [C-Level FD Boundary Verified] io.StringIO rejected: {exc}")

    # Capture genuine C-level traceback dump via an OS-backed TemporaryFile descriptor
    with tempfile.TemporaryFile(mode="w+b") as os_fd_file:
        os_fd_file.flush()
        faulthandler.dump_traceback(file=os_fd_file, all_threads=True)
        os_fd_file.seek(0)
        raw_c_dump = os_fd_file.read().decode("utf-8", errors="replace")

    dump_lines = [ln for ln in raw_c_dump.splitlines() if ln.strip()]
    thread_headers = [ln for ln in dump_lines if "Thread 0x" in ln]
    worker_hits = sum(1 for ln in dump_lines if "execute_transactional_worker" in ln)

    print(f"  → Captured Raw C-Level Dump Size  : {len(raw_c_dump):,} bytes across {len(thread_headers)} OS threads")
    print(f"  → Worker Frames Verified in C Dump: {worker_hits} blocked worker frames captured cleanly")
    print(f"  → Sample C-Dump Header            : {thread_headers[0] if thread_headers else '<none>'}")

finally:
    # Bounded lock timeouts expire cleanly; join both threads for zero resource leaks
    thread_a.join(timeout=2.0)
    thread_b.join(timeout=2.0)

print(
    "\nStatus: Python fundamentals verified. Live PyThreadState frames sampled, Coffman deadlock isolated, and C-level FD dumps captured."
)