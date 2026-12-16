"""
Resource locks: who may use the mouse, the keyboard or an application right now.

    with LOCKS.hold(("desktop-input", "app:notepad"), timeout=60, cancelled=control.cancelled):
        ...                                  # nobody else holds any of these names here

Rules
  * ALL names are taken together or none: nobody ever waits while holding something, so two holders cannot deadlock.
    For the same reason a thread that already holds a lock may only re-take names it has, never add new ones.
  * first come, first served for callers that want the same name; callers that want different names never wait.
  * waiting ends with ResourceBusy (timeout) or ResourceCancelled (the stop switch). In both cases nothing was taken.
  * locks are released on every exit, also after an exception.

The locks live inside this process: a second NELLY started in another terminal is not covered.
"""
import threading
import time
from contextlib import contextmanager

DESKTOP_INPUT = "desktop-input"          # the one mouse, keyboard, foreground window and clipboard of this PC
POLL_S = 0.05                            # how often a waiting caller looks at the stop switch


class ResourceBusy(Exception):
    """The wait timed out. Nothing was taken."""


class ResourceCancelled(Exception):
    """The user stopped the run while this caller was waiting. Nothing was taken."""


class ResourceLocks:
    def __init__(self):
        self._cond = threading.Condition()
        self._held = {}                  # name -> [thread id, how many times]
        self._queue = []                 # waiting callers, oldest first: (token, names)

    def _free_for(self, names, token) -> bool:
        if any(n in self._held for n in names):
            return False
        for other, wanted in self._queue:
            if other is token:
                return True
            if names & wanted:           # an older caller wants one of these: it goes first
                return False
        return True

    def _take(self, names, timeout, cancelled):
        me = threading.get_ident()
        with self._cond:
            mine = {n for n, (owner, _) in self._held.items() if owner == me}
            if mine:
                if not names <= mine:
                    raise RuntimeError(f"take all resources together: already holding {sorted(mine)}, "
                                       f"asked for {sorted(names - mine)}")
                for n in names:
                    self._held[n][1] += 1
                return
            token, end = object(), time.monotonic() + timeout
            self._queue.append((token, names))
            try:
                while not self._free_for(names, token):
                    if cancelled():
                        raise ResourceCancelled(", ".join(sorted(names)))
                    left = end - time.monotonic()
                    if left <= 0:
                        busy = sorted(n for n in names if n in self._held) or sorted(names)
                        raise ResourceBusy(f"{', '.join(busy)} still in use after {timeout:g} s")
                    self._cond.wait(min(POLL_S, left))
                for n in names:
                    self._held[n] = [me, 1]
            finally:
                self._queue = [q for q in self._queue if q[0] is not token]
                self._cond.notify_all()

    def _release(self, names):
        with self._cond:
            for n in names:
                self._held[n][1] -= 1
                if not self._held[n][1]:
                    del self._held[n]
            self._cond.notify_all()

    @contextmanager
    def hold(self, names, *, timeout: float, cancelled=lambda: False):
        names = frozenset(names)
        self._take(names, timeout, cancelled)
        try:
            yield
        finally:
            self._release(names)

    def held(self) -> tuple:
        """Names in use now (diagnostics and tests)."""
        with self._cond:
            return tuple(sorted(self._held))


LOCKS = ResourceLocks()                  # the one table every backend of this process shares
