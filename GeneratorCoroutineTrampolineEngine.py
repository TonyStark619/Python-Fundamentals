# Phase 3, Master Day 267: Python Fundamentals - PyGenObject State Machine, PEP 380 yield from & Cooperative Trampoline
from collections import defaultdict, deque
import inspect
from typing import Any, Deque, Dict, Generator, List, Tuple

print("--- Booting CPython PyGenObject State-Machine, PEP 380 yield from & Cooperative Kernel ---")


# 1. Resumable Frame Lifecycle Probe (Inspects live GEN_CREATED / GEN_RUNNING / GEN_SUSPENDED / GEN_CLOSED)
def stateful_pipeline_generator() -> Generator[Tuple[str, int], int, str]:
    acc = 0
    for step in range(1, 3):
        # Yield current step and wait for caller to inject an integer via gen.send(val)
        injected = yield (f"STEP_{step}_WAITING", acc)
        acc += injected
    return f"FINAL_SUM={acc}"


# 2. Broken Cleanup Generator Violating PEP 342's GeneratorExit Shutdown Contract
def illegal_close_trap_generator() -> Generator[str, None, None]:
    try:
        yield "LIVE_RESOURCE_HELD"
    except GeneratorExit:
        # ILLEGAL IN CPYTHON: Yielding inside 'except GeneratorExit' triggers RuntimeError in Objects/genobject.c!
        yield "ILLEGAL_POST_CLOSE_FRAME"


# 3. PEP 380 Transparent Subgenerator Delegation (Bidirectional send(), throw() & return value unwrapping)
def inner_accumulator_subgen(tag: str) -> Generator[str, int, Tuple[str, int, int]]:
    total = 0
    faults_recovered = 0
    while True:
        try:
            incoming = yield f"{tag}:READY(total={total})"
        except ValueError:
            # Caught directly after outer_delegator.throw(ValueError(...)) tunneled straight through yield from!
            faults_recovered += 1
            continue
        if incoming < 0:
            # Return value rides out via StopIteration.value straight into the outer 'result = yield from ...'!
            return (tag, total, faults_recovered)
        total += incoming


def outer_delegator_gen(tag: str) -> Generator[str, int, Dict[str, Any]]:
    sub_tag, sub_total, sub_faults = yield from inner_accumulator_subgen(tag)
    return {"subgenerator": sub_tag, "total": sub_total, "recovered_throws": sub_faults}


# 4. Zero-asyncio Pure-Python Cooperative Trampoline Scheduler with Bounded-Channel Backpressure
class CooperativeTrampolineKernel:
    """
    Schedules concurrent generator tasks cooperatively over a single OS thread via gen.send().
    Supported yield syscalls:
      - ("YIELD",)             -> Voluntary cooperative yield to back of run queue
      - ("SEND", ch, payload)  -> Bounded-channel send (parks sender when channel hits capacity!)
      - ("RECV", ch)           -> Bounded-channel receive (parks receiver when empty; wakes parked senders!)
    """
    def __init__(self, channel_capacity: int = 2):
        self.channel_capacity = channel_capacity
        self.ready: Deque[Tuple[str, Generator[Any, Any, Any], Any]] = deque()
        self.buffers: Dict[str, Deque[Any]] = defaultdict(deque)
        self.waiting_senders: Dict[str, Deque[Tuple[str, Generator[Any, Any, Any], Any]]] = defaultdict(deque)
        self.waiting_receivers: Dict[str, Deque[Tuple[str, Generator[Any, Any, Any]]]] = defaultdict(deque)
        self.return_values: Dict[str, Any] = {}
        self.backpressure_parks = 0
        self.context_switches = 0

    def spawn(self, name: str, gen: Generator[Any, Any, Any]) -> None:
        self.ready.append((name, gen, None))

    def run_until_complete(self) -> Dict[str, Any]:
        while self.ready:
            name, gen, send_val = self.ready.popleft()
            self.context_switches += 1
            try:
                syscall = gen.send(send_val)
            except StopIteration as finished:
                self.return_values[name] = finished.value
                continue

            op = syscall[0]
            if op == "YIELD":
                self.ready.append((name, gen, None))

            elif op == "SEND":
                _, ch, payload = syscall
                if self.waiting_receivers[ch]:
                    # Zero-buffer direct handoff to a waiting consumer
                    rx_name, rx_gen = self.waiting_receivers[ch].popleft()
                    self.ready.append((rx_name, rx_gen, payload))
                    self.ready.append((name, gen, True))
                elif len(self.buffers[ch]) < self.channel_capacity:
                    self.buffers[ch].append(payload)
                    self.ready.append((name, gen, True))
                else:
                    # Channel full -> enforce backpressure by parking sender off the run queue!
                    self.backpressure_parks += 1
                    self.waiting_senders[ch].append((name, gen, payload))

            elif op == "RECV":
                _, ch = syscall
                if self.buffers[ch]:
                    item = self.buffers[ch].popleft()
                    self.ready.append((name, gen, item))
                    # Freeing a buffer slot immediately wakes the oldest parked sender!
                    if self.waiting_senders[ch]:
                        tx_name, tx_gen, tx_payload = self.waiting_senders[ch].popleft()
                        self.buffers[ch].append(tx_payload)
                        self.ready.append((tx_name, tx_gen, True))
                elif self.waiting_senders[ch]:
                    tx_name, tx_gen, tx_payload = self.waiting_senders[ch].popleft()
                    self.ready.append((tx_name, tx_gen, True))
                    self.ready.append((name, gen, tx_payload))
                else:
                    self.waiting_receivers[ch].append((name, gen))
            else:
                raise RuntimeError(f"Unknown kernel syscall from task '{name}': {syscall!r}")

        return self.return_values


def producer_task(channel: str, payloads: List[int]) -> Generator[Tuple[Any, ...], Any, str]:
    for val in payloads:
        yield ("SEND", channel, val)
    return f"EMITTED_{len(payloads)}_FRAMES"


def consumer_task(channel: str, count: int) -> Generator[Tuple[Any, ...], Any, int]:
    # Deliberately yield 3 ticks upfront so the producer fills the capacity-2 buffer and triggers backpressure!
    for _ in range(3):
        yield ("YIELD",)
    checksum = 0
    for idx in range(count):
        item = yield ("RECV", channel)
        checksum += item
        if idx % 2 == 1:
            yield ("YIELD",)
    return checksum


# --- Execution Environment ---

print("\n--- Diagnostic 1: PyGenObject Lifecycle, Inchoate GEN_CREATED Guard & gi_frame.f_lasti ---")
gen = stateful_pipeline_generator()
print(
    f"  → Initial State                  : {inspect.getgeneratorstate(gen)} | "
    f"gi_frame.f_lasti={gen.gi_frame.f_lasti if gen.gi_frame else None}"
)

try:
    # Sending non-None into an inchoate GEN_CREATED generator violates CPython's entry invariant!
    gen.send(42)
except TypeError as exc:
    print(f"  → [GEN_CREATED Guard Fired]      : {exc}")

out1 = next(gen)
lasti_1 = gen.gi_frame.f_lasti if gen.gi_frame else -1
out2 = gen.send(100)
lasti_2 = gen.gi_frame.f_lasti if gen.gi_frame else -1
print(f"  → After Prime & First .send(100) : state={inspect.getgeneratorstate(gen)} | out1={out1}, out2={out2} | f_lasti={lasti_1} -> {lasti_2}")

try:
    gen.send(167)
except StopIteration as done:
    print(
        f"  → Final Return via StopIteration : value={done.value!r} | "
        f"state={inspect.getgeneratorstate(gen)} | gi_frame={gen.gi_frame}"
    )


print("\n--- Diagnostic 2: PEP 342 GeneratorExit Teardown Contract Enforcement (gen.close) ---")
bad_gen = illegal_close_trap_generator()
_ = next(bad_gen)
try:
    bad_gen.close()
except RuntimeError as exc:
    print(f"  → [CPython C-Core Blocked Yield] : {exc}")
finally:
    # Second close cleanly terminates the generator past its except block so GC stays silent
    bad_gen.close()
print(f"  → Post-Cleanup Generator State   : {inspect.getgeneratorstate(bad_gen)}")


print("\n--- Diagnostic 3: PEP 380 'yield from' Transparent Tunneling (gi_yieldfrom + throw) ---")
delegator = outer_delegator_gen("SUBGEN_CORE")
banner = next(delegator)
active_subgen = delegator.gi_yieldfrom

print(f"  → Primed Outer Delegator         : {banner!r}")
print(f"  → Live C-Core gi_yieldfrom Target: {active_subgen.gi_code.co_name if active_subgen else None}() (Direct C tunnel!)")

_ = delegator.send(200)
# Inject ValueError into OUTER delegator -> PEP 380 tunnels it straight into INNER subgenerator!
after_throw = delegator.throw(ValueError("TRANSIENT_CRC_GLITCH"))
_ = delegator.send(67)

try:
    delegator.send(-1)  # Triggers subgenerator 'return' -> unwrapped into outer return value!
except StopIteration as final_res:
    print(f"  → After Tunneled throw() Recovery: {after_throw!r}")
    print(f"  → Unwrapped PEP 380 Return Value : {final_res.value} (200 + 67 = 267, 1 recovered throw!)")


print("\n--- Diagnostic 4: Zero-asyncio Pure-Python Cooperative Trampoline Scheduler ---")
kernel = CooperativeTrampolineKernel(channel_capacity=2)
kernel.spawn("PRODUCER_DMA", producer_task("metrics_ring", [10, 20, 30, 40, 50]))
kernel.spawn("CONSUMER_AGG", consumer_task("metrics_ring", 5))
task_outputs = kernel.run_until_complete()

print(f"  → Cooperative Context Switches   : {kernel.context_switches} ticks (Single OS Thread, Zero asyncio!)")
print(f"  → Bounded-Channel Backpressure   : {kernel.backpressure_parks} sender park/wake cycle(s) enforced")
print(f"  → Final Task Return Values       : {task_outputs} (Exact Checksum 150 Verified: {task_outputs['CONSUMER_AGG'] == 150})")

print(
    "\nStatus: Python fundamentals verified. PyGenObject frame states, GeneratorExit traps, PEP 380 yield from, and cooperative scheduling complete."
)
