"""Resource locks: no overlap on a shared name, no waiting on different names, order, timeout, stop, release."""
import sys
import threading
import time
sys.path.insert(0, ".")
from execution.resources import ResourceBusy, ResourceCancelled, ResourceLocks

L = ResourceLocks()


def run(*targets):
    errors = []

    def guarded(fn):
        try:
            fn()
        except BaseException as e:                                      # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=guarded, args=(t,), daemon=True) for t in targets]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert not any(t.is_alive() for t in ts), "a thread never finished (deadlock?)"
    assert not errors, errors


# 1) the same name: never two holders at once
active, most, total = [0], [0], [0]


def same():
    for _ in range(25):
        with L.hold(["input"], timeout=15):
            active[0] += 1
            most[0] = max(most[0], active[0])
            time.sleep(0.001)
            active[0] -= 1
            total[0] += 1


run(same, same, same, same)
assert most[0] == 1 and total[0] == 100 and L.held() == (), (most, total, L.held())

# 2) different names run at the same time: each waits INSIDE its lock until the other is inside too
both = threading.Barrier(2, timeout=5)


def inside(name):
    def go():
        with L.hold([name], timeout=5):
            both.wait()
    return go


run(inside("app:notepad"), inside("app:paint"))

# 3) several names in opposite order cannot deadlock


def many(names):
    def go():
        for _ in range(40):
            with L.hold(names, timeout=15):
                time.sleep(0.0005)
    return go


run(many(["a", "b", "c"]), many(["c", "b", "a"]), many(["b", "c"]), many(["a"]))
assert L.held() == ()

# 4) timeout and stop: the caller gets a clear error, holds nothing, and blocks nobody afterwards
with L.hold(["input"], timeout=1):
    def late():
        t0 = time.monotonic()
        try:
            with L.hold(["input", "app:x"], timeout=0.15):
                raise AssertionError("must not get in")
        except ResourceBusy as e:
            assert "input still in use" in str(e) and time.monotonic() - t0 < 5, e

    def stopped():
        flag = threading.Event()
        threading.Timer(0.1, flag.set).start()
        t0 = time.monotonic()
        try:
            with L.hold(["input"], timeout=30, cancelled=flag.is_set):
                raise AssertionError("must not get in")
        except ResourceCancelled:
            assert time.monotonic() - t0 < 5, "stop must not wait for the timeout"
    run(late, stopped)
    assert L.held() == ("input",)
run(lambda: L.hold(["app:x"], timeout=1).__enter__())                   # app:x was not left behind by `late`
L = ResourceLocks()

# 5) first come, first served
order, queued = [], []
hold = L.hold(["input"], timeout=1)
hold.__enter__()


def waiter(i):
    def go():
        with L.hold(["input"], timeout=10):
            order.append(i)
    return go


ts = []
for i in range(4):
    ts.append(threading.Thread(target=waiter(i), daemon=True))
    ts[-1].start()
    end = time.monotonic() + 5
    while len(L._queue) < i + 1 and time.monotonic() < end:
        time.sleep(0.002)
hold.__exit__(None, None, None)
[t.join(10) for t in ts]
assert order == [0, 1, 2, 3], order

# 6) released after an exception; the same thread may re-take what it has, but never add a new name
try:
    with L.hold(["input"], timeout=1):
        raise KeyError("boom")
except KeyError:
    pass
assert L.held() == ()
with L.hold(["input", "app:x"], timeout=1):
    with L.hold(["input"], timeout=1):
        pass
    assert L.held() == ("app:x", "input"), "the inner exit must not release the outer lock"
    try:
        with L.hold(["app:y"], timeout=1):
            raise AssertionError("adding a name while holding others could deadlock")
    except RuntimeError as e:
        assert "take all resources together" in str(e)
assert L.held() == ()
print("OK")
