"""
Backend registry: what each execution backend is, which requests are its own, and what it needs exclusively.

A request already says how it wants to run: `strategy` (schemas/vision/03_ExecutionRequest.schema.json). Each strategy
belongs to at most ONE backend, so the choice is a lookup, never a guess from the task text.

  desktop     the general-purpose default: native apps, and any browser window the USER has open
  playwright  web pages in NELLY's OWN browser (strategy `browser_adapter`), only with NELLY_PLAYWRIGHT=1
"""
import os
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


def playwright_enabled() -> bool:
    return os.getenv("NELLY_PLAYWRIGHT", "").strip().lower() in ("1", "true", "yes", "on")


def playwright_installed() -> bool:
    """The Playwright package can be imported. Only looked up, never imported: no browser starts here."""
    import importlib.util                                           # noqa: PLC0415
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


PLAYWRIGHT_OFF = "playwright_off"
PLAYWRIGHT_NOT_INSTALLED = "playwright_not_installed"


def playwright_unavailable() -> Optional[Tuple[str, str]]:
    """None when web work can go to Playwright, else (code, what the user can do). Fixed text only.
    A browser that is installed but fails to START is not known here: that is the browser worker's explicit failure."""
    if not playwright_enabled():
        return (PLAYWRIGHT_OFF, "this step is web work for NELLY's own browser, but the Playwright backend is off. "
                                "Set NELLY_PLAYWRIGHT=1 to use it")
    if not playwright_installed():
        return (PLAYWRIGHT_NOT_INSTALLED, "this step is web work for NELLY's own browser, but Playwright is not installed. "
                                          "Run  pip install -r requirements-browser.txt  and  "
                                          "python -m playwright install chromium")
    return None


def browser_visible() -> bool:
    return os.getenv("NELLY_BROWSER_VISIBLE", "").strip().lower() in ("1", "true", "yes", "on")


def _browser_resources(req: dict = None) -> tuple:
    """NELLY's one browser profile. A visible window also takes the desktop: opening it or a tab can take the focus."""
    return ("browser-profile", DESKTOP_INPUT) if browser_visible() else ("browser-profile",)


def _browser_scope(req: dict):
    if not playwright_enabled():
        return "the Playwright backend is off (NELLY_PLAYWRIGHT=1 turns it on)"
    if not (req.get("browser") or {}).get("site"):
        return "the request names no site"
    return None


PLAYWRIGHT = Backend(
    name="playwright",
    strategies=frozenset({"browser_adapter"}),
    resources=_browser_resources,
    actions=frozenset({"navigate", "click", "type", "select", "press"}),
    scope=_browser_scope,
)

BACKENDS = (DESKTOP, PLAYWRIGHT)


def backend_for(strategy, backends=BACKENDS) -> Optional[Backend]:
    """The backend that owns this strategy, or None. A request without a strategy is a desktop request: the
    desktop executor is the general-purpose default."""
    if strategy is None:
        return DESKTOP
    return next((b for b in backends if strategy in b.strategies), None)
