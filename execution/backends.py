"""
Backend registry: what each execution backend is, which requests are its own, and what it needs exclusively.

A request already says how it wants to run: `strategy` (schemas/vision/03_ExecutionRequest.schema.json). Each strategy
belongs to at most ONE backend, so the choice is a lookup, never a guess from the task text.

Registered today: the desktop executor only. `browser_adapter` is in the schema but no backend owns it yet, so the
router refuses it.
"""
from dataclasses import dataclass
from typing import Callable, FrozenSet, Optional, Tuple

from execution.resources import DESKTOP_INPUT


@dataclass(frozen=True)
class Backend:
    name: str
    strategies: FrozenSet[str]
    # request -> names for execution.resources, all held while the action runs
    resources: Callable[[dict], Tuple[str, ...]]
    # The only actions it may run. None = the executor itself answers for unsupported actions (as it always did).
    actions: Optional[FrozenSet[str]] = None
    # request -> None when it is inside the backend's authorized scope, else the reason. None = no extra scope rule.
    # This is NOT the safety gate: the gate has already decided before any request reaches the router.
    scope: Optional[Callable[[dict], Optional[str]]] = None


def app_resource(name) -> str:
    """One lock name per application, whatever it is called ("calc", "Windows Calculator" -> app:calculator)."""
    from knowledge.apps import app_key                              # noqa: PLC0415
    text = " ".join(str(name or "").strip().lower().split())
    return f"app:{app_key(text) or text}" if text else ""


def _desktop_resources(req: dict) -> tuple:
    """Every desktop action uses the one mouse / keyboard / foreground window, plus the app it works in
    (open_app: also the app it starts)."""
    params = req.get("parameters") if isinstance(req.get("parameters"), dict) else {}
    apps = {app_resource(req.get("application"))}
    if req.get("action_type") == "open_app":
        apps.add(app_resource(params.get("app")))
    return (DESKTOP_INPUT, *sorted(a for a in apps if a))


DESKTOP = Backend(
    name="desktop",
    strategies=frozenset({"desktop_adapter", "ui_automation", "vision_fallback", "keyboard_action"}),
    resources=_desktop_resources,
)

BACKENDS = (DESKTOP,)


def backend_for(strategy, backends=BACKENDS) -> Optional[Backend]:
    """The backend that owns this strategy, or None. A request without a strategy is a desktop request: the
    desktop executor is the general-purpose default."""
    if strategy is None:
        return DESKTOP
    return next((b for b in backends if strategy in b.strategies), None)
