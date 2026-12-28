# Phase 3, Master Day 273: Python Fundamentals - PEP 654 ExceptionGroup/except*, TaskGroup & Cancellation Counters
import asyncio
import sys
from typing import List, Tuple

print("--- Booting CPython PEP 654 ExceptionGroup, asyncio.TaskGroup & Cancellation-Counter Engine ---")

if sys.version_info < (3, 11):
    raise RuntimeError("PEP 654 ExceptionGroup/except*, asyncio.TaskGroup, and task.cancelling() require Python 3.11+.")


# --- Diagnostic 1: Imbricated ExceptionGroup Algebra (.split() / .subgroup()) & Multi-Branch except* ---
def run_exception_group_algebra_diagnostics() -> None:
    print("\n--- Diagnostic 1: Imbricated ExceptionGroup Tree Splitting & Multi-Branch except* Dispatch ---")

    imbricated_faults = ExceptionGroup(
        "CLUSTER_BATCH_DISPATCH",
        [
            ValueError("ROOT_TENSOR_SHAPE_ERR"),
            ExceptionGroup(
                "OPTICAL_SHARD_SUBTREE",
                [
                    TimeoutError("LANE_04_HEARTBEAT_TIMEOUT"),
                    KeyError("MISSING_HBM4E_SHARD_KEY"),
                    ValueError("SHARD_NAN_GRADIENT"),
                ],
            ),
        ],
    )

    # 1A. Structural split(): preserves nested OPTICAL_SHARD_SUBTREE hierarchy in BOTH halves!
    val_matched, remainder = imbricated_faults.split(ValueError)
    assert val_matched is not None and remainder is not None
    print(f"  → .split(ValueError) Matched Tree : {val_matched!r}")
    print(f"  → .split(ValueError) Residual Tree: {remainder!r}")

    # 1B. Multi-Branch except*: ALL matching branches execute on ONE raised ExceptionGroup!
    handled_log: List[Tuple[str, List[str]]] = []
    propagated_unhandled: List[str] = []

    try:
        try:
            raise imbricated_faults
        except* ValueError as eg_val:
            # Flatten nested ValueError leaves cleanly
            leaves = [str(e) for e in _iter_leaf_exceptions(eg_val)]
            handled_log.append(("except* ValueError", leaves))
        except* TimeoutError as eg_to:
            leaves = [str(e) for e in _iter_leaf_exceptions(eg_to)]
            handled_log.append(("except* TimeoutError", leaves))
        # Notice KeyError is intentionally NOT caught here -> propagates automatically in preserved tree!
    except* KeyError as eg_key:
        propagated_unhandled = [repr(e) for e in _iter_leaf_exceptions(eg_key)]

    for branch_name, items in handled_log:
        print(f"  → Fired Branch {branch_name:<22}: {items}")
    print(f"  → Unmatched Leaf Propagated Outer : {propagated_unhandled} (Zero silent fault loss!)")


def _iter_leaf_exceptions(exc: BaseException) -> List[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        out: List[BaseException] = []
        for sub in exc.exceptions:
            out.extend(_iter_leaf_exceptions(sub))
        return out
    return [exc]


# --- Diagnostic 2: asyncio.TaskGroup Structured Concurrency & Multi-Fault Preservation ---
async def run_taskgroup_structured_concurrency() -> None:
    print("\n--- Diagnostic 2: asyncio.TaskGroup Sibling Cancellation & Multi-Fault Preservation ---")
    sibling_2_armed = asyncio.Event()
    sibling_3_armed = asyncio.Event()
    lifecycle_events: List[str] = []

    async def failing_primary_worker() -> None:
        # Wait until BOTH siblings are deterministically suspended before injecting primary fault
        await sibling_2_armed.wait()
        await sibling_3_armed.wait()
        await asyncio.sleep(0)
        lifecycle_events.append("WORKER_1:RAISING_PRIMARY_VALUE_ERROR")
        raise ValueError("SHARD_1_CRC_CHECKSUM_FAIL")

    async def clean_cancellable_sibling() -> None:
        sibling_2_armed.set()
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            # TaskGroup awaits this cleanup block BEFORE exiting the async-with context!
            lifecycle_events.append("WORKER_2:CANCELLED_AND_CLEANED_UP")
            raise

    async def secondary_cleanup_fault_sibling() -> None:
        sibling_3_armed.set()
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            # Simulates a secondary rollback failure during cancellation -> preserved alongside Worker 1's fault!
            lifecycle_events.append("WORKER_3:SECONDARY_WAL_FLUSH_FAULT")
            raise OSError("SHARD_3_WAL_FLUSH_IO_ERROR")

    caught_primary: List[str] = []
    caught_secondary: List[str] = []

    try:
        async with asyncio.TaskGroup() as tg:
            t1 = tg.create_task(failing_primary_worker(), name="primary")
            t2 = tg.create_task(clean_cancellable_sibling(), name="clean_sibling")
            t3 = tg.create_task(secondary_cleanup_fault_sibling(), name="faulty_rollback_sibling")
    except* ValueError as eg_v:
        caught_primary = [str(e) for e in _iter_leaf_exceptions(eg_v)]
    except* OSError as eg_io:
        caught_secondary = [str(e) for e in _iter_leaf_exceptions(eg_io)]

    all_done = t1.done() and t2.done() and t3.done()
    print(f"  → Structured Lifecycle Trace      : {' -> '.join(lifecycle_events)}")
    print(f"  → Primary Fault Preserved         : {caught_primary}")
    print(f"  → Secondary Cleanup Fault Kept    : {caught_secondary} (Never overwrote primary ValueError!)")
    print(f"  → Zero Orphaned Tasks Post-Exit?  : {all_done} (t1={t1.done()}, t2={t2.done()}, t3={t3.done()})")


# --- Diagnostic 3: CPython task.cancelling() / task.uncancel() Counter & asyncio.timeout() Disambiguation ---
async def run_cancellation_counter_forensics() -> None:
    print("\n--- Diagnostic 3: CPython task.cancelling() / task.uncancel() & asyncio.timeout() Forensics ---")

    # 3A. How asyncio.timeout() converts strictly its OWN cancel (cancelling: 1 -> 0) into TimeoutError
    current = asyncio.current_task()
    assert current is not None
    observed_inner_cancel_count = -1
    timeout_converted = False

    try:
        async with asyncio.timeout(0.02):
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                observed_inner_cancel_count = current.cancelling()
                raise
    except TimeoutError:
        timeout_converted = True

    print(
        f"  → [asyncio.timeout Internal]      : inside except CancelledError -> cancelling()={observed_inner_cancel_count} "
        f"| post-__aexit__ uncancel() -> cancelling()={current.cancelling()} | TimeoutError raised? {timeout_converted}"
    )

    # 3B. Nested External Cancellation Precedence: cancelling() reaches 2 -> single uncancel() leaves 1!
    inner_caught_first = asyncio.Event()
    cleanup_started = asyncio.Event()
    telemetry = {"after_first": -1, "after_second": -1, "after_one_uncancel": -1, "reraised_outer": False}

    async def nested_cancellable_worker() -> None:
        me = asyncio.current_task()
        assert me is not None
        try:
            await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            # First cancellation (e.g., local soft-timeout) arrives -> cancelling() == 1
            telemetry["after_first"] = me.cancelling()
            inner_caught_first.set()

            # Enter async cleanup phase where a SECOND external hard-shutdown cancel arrives!
            try:
                cleanup_started.set()
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                telemetry["after_second"] = me.cancelling()  # Incremented to 2!
                # Inner soft-timeout attempts to absorb ONLY its 1 own cancel via uncancel()!
                remaining = me.uncancel()
                telemetry["after_one_uncancel"] = remaining
                if remaining > 0:
                    # External shutdown is STILL pending -> MUST re-raise CancelledError!
                    telemetry["reraised_outer"] = True
                    raise

    worker = asyncio.create_task(nested_cancellable_worker(), name="nested_cancel_probe")
    await asyncio.sleep(0.01)

    # Inject Cancellation #1 (Soft local timeout)
    worker.cancel("INNER_SOFT_TIMEOUT")
    await inner_caught_first.wait()
    await cleanup_started.wait()
    await asyncio.sleep(0.01)

    # Inject Cancellation #2 while worker is awaiting cleanup (Outer hard shutdown!)
    worker.cancel("OUTER_HARD_SHUTDOWN")

    outer_propagated = False
    try:
        await worker
    except asyncio.CancelledError:
        outer_propagated = True

    print(
        f"  → [Nested Cancel Counter Proof]   : Cancel #1 -> cancelling()={telemetry['after_first']} "
        f"| Cancel #2 -> cancelling()={telemetry['after_second']} "
        f"| After 1 uncancel() -> remaining={telemetry['after_one_uncancel']}!"
    )
    print(
        f"  → External Hard-Kill Preserved?   : worker reraised={telemetry['reraised_outer']} | "
        f"caller caught CancelledError={outer_propagated} (Zero swallowed shutdowns!)"
    )


async def main() -> None:
    run_exception_group_algebra_diagnostics()
    await run_taskgroup_structured_concurrency()
    await run_cancellation_counter_forensics()


if __name__ == "__main__":
    asyncio.run(main())
    print(
        "\nStatus: Python fundamentals verified. PEP 654 ExceptionGroup/except*, TaskGroup, and cancellation counters complete."
    )
