"""
Safety port: the ONLY door between a worker and the machine.

The worker builds one frozen request, calls `get_safety().check(request)` and acts only on
decision == "approved". The real safety Dispatcher plugs in here without touching the worker:

    NELLY_SAFETY_MODULE=<importable.module>   must expose  check(request: dict) -> dict

Vocabulary = the safety module's frozen SafetyDecision schema (schemas/safety/02_SafetyDecision.schema.json):

    approved | rejected | needs_user_approval | blocked

Older spellings (denied, needs_approval, allow, ask, refuse...) from other notes are mapped to
these and the decision says so (`normalized_from`). An UNKNOWN value, or a backend that raises,
fails CLOSED (blocked), never open.

Patterns taken from Hermes Agent's approval layer (see specs notes):
  * approval scopes (once | session), collapsed to "once" for always-ask targets
  * the approver is bound to one run, not passed through every layer; no approver = the run
    pauses and the reason says so ("a silent default that allows is worse than a loud absence")
  * the human approves a FROZEN proposal; its hash is stored and re-checked before acting
  * a short always-ask list that no scope or mode can bypass
  * the resolved policy mode is written into every decision

Until the safety module is delivered, MockSafety approves low-risk actions and asks for the always-ask list.
Every decision it makes carries mock=True so nobody mistakes it for the real thing.
"""
import hashlib
import importlib
import json
import os
import uuid
from contextlib import contextmanager

APPROVED, REJECTED = "approved", "rejected"
NEEDS_USER_APPROVAL, BLOCKED = "needs_user_approval", "blocked"
DECISIONS = (APPROVED, REJECTED, NEEDS_USER_APPROVAL, BLOCKED)

_LEGACY = {"allow": APPROVED, "approve": APPROVED,
           "ask": NEEDS_USER_APPROVAL, "needs_approval": NEEDS_USER_APPROVAL,
           "deny": REJECTED, "denied": REJECTED, "refuse": REJECTED, "refused": REJECTED}

# Actions that must never be auto-approved, whatever the mode or scope.
ALWAYS_ASK = ("delete", "send", "submit", "pay", "purchase", "uninstall", "format")

# Explicit local-development compatibility profile. The Mock provider remains Mock;
# this profile adds narrow per-action checks for a session-bound Notepad HWND/dialog.
MOCK_LIVE_PROFILE = "restricted_mock_live"
MOCK_LIVE_APPS = frozenset({"notepad"})

# A press or a click can delete without any action type saying so (the Delete key, a "Delete" menu item).
# The request builder asks destructive_reason(); a non-empty answer makes the request always-ask.
DESTRUCTIVE_KEYS = ("delete", "del")
DESTRUCTIVE_WORDS = ("delete", "remove", "erase", "recycle bin", "discard", "move to trash")


# Sending can happen without any action type saying "send": Enter in a chat app sends the message, and a "Send"
# button can be clicked in any app. Those are always-ask too.
MESSAGING_APPS = ("discord", "whatsapp", "telegram", "teams", "zoom", "outlook", "skype", "slack", "signal",
                  "messenger", "mail")
SEND_KEYS = ("enter", "return")
SEND_WORDS = ("send", "post", "reply", "submit", "إرسال", "ارسال", "أرسل", "ارسل", "نشر")


def _is_messaging(app: str) -> bool:
    a = (app or "").lower()
    if any(m in a for m in MESSAGING_APPS):
        return True
    try:
        from knowledge.apps import app_key                         # noqa: PLC0415
        return (app_key(app) or "") in MESSAGING_APPS
    except Exception:                                               # noqa: BLE001
        return False


def destructive_reason(action_type: str, params: dict = None, element_text: str = "", app: str = "") -> str:
    """Why this action may delete or SEND something, or "" when nothing points that way. Fail-safe: a false positive
    only costs one extra question."""
    action, params = (action_type or "").lower(), params or {}
    if action == "press":
        keys = [str(k).lower() for k in (params.get("keys") or [])]
        if any(k in DESTRUCTIVE_KEYS for k in keys):
            return "presses the Delete key"
        if _is_messaging(app) and any(k in SEND_KEYS for k in keys):
            return f"presses Enter in {app}, which sends the message"
    if action == "type" and _is_messaging(app) and "\n" in str(params.get("text") or ""):
        return f"types a line break in {app}, which sends the message"
    if action in ("click", "double_click", "right_click"):
        text = str(element_text or "").lower()
        hit = next((w for w in DESTRUCTIVE_WORDS if w in text), None)
        if hit:
            return f"clicks a control labelled with '{hit}'"
        words = set(text.replace("/", " ").split())
        sent = next((w for w in SEND_WORDS if w in words), None)
        if sent:
            return f"clicks a control labelled '{sent}', which sends something"
    return ""


# Applications the schema allows, plus the app catalog; anything else always asks. Override: NELLY_APP_ALLOWLIST=a,b,c
SCHEMA_APPS = ("Chrome", "Edge", "Notepad", "File Explorer", "Basic System Dialog")

# One table = the policy modes (resolved once, written into every decision).
MODES = {
    "standard": "ask only for the always-ask list",
    "strict": "also ask for anything above low risk (demos)",
}

# Static risk table. The WORKER does not judge risk; the real Safety may override this.
_RISK = {"click": ("low", True), "double_click": ("low", True), "open_app": ("medium", True), "press": ("low", True), "scroll": ("low", True), "focus_window": ("low", True),
         "type": ("medium", True), "create_folder": ("medium", True), "save_file": ("medium", False)}

_warned = set()


def _warn_once(msg: str):
    if msg not in _warned:
        _warned.add(msg)
        print(msg)


# ---------------------------------------------------------------- helpers
def classify(action_type: str) -> tuple:
    """(risk_level, reversible). Unknown action types are high risk and irreversible."""
    return _RISK.get((action_type or "").lower(), ("high", False))


def freeze(request: dict) -> str:
    """Canonical text of a request. What the human approves is exactly this."""
    return json.dumps(request, sort_keys=True, default=str, ensure_ascii=False)


def proposal_hash(request: dict) -> str:
    return hashlib.sha256(freeze(request).encode("utf-8")).hexdigest()


def policy_mode() -> str:
    m = os.getenv("NELLY_POLICY_MODE", "standard").lower()
    if m not in MODES:
        _warn_once(f"[safety] unknown NELLY_POLICY_MODE={m!r} -> using 'standard'")
        return "standard"
    return m


def _allowed_apps() -> set:
    raw = os.getenv("NELLY_APP_ALLOWLIST")
    names = [a.strip() for a in raw.split(",")] if raw else list(SCHEMA_APPS)
    return {n.lower() for n in names if n}


def app_allowed(app: str) -> bool:
    """In the allowlist. Without NELLY_APP_ALLOWLIST: the schema apps plus every app in the shared app catalog
    (knowledge/apps.py; forbidden apps such as terminals and regedit are never in it). With the variable set,
    only the names it lists."""
    a = (app or "").strip().lower()
    if a in _allowed_apps():
        return True
    if os.getenv("NELLY_APP_ALLOWLIST"):
        return False
    try:
        from knowledge.apps import app_key                     # noqa: PLC0415
        return app_key(a) is not None
    except Exception:                                          # noqa: BLE001
        return False


def normalize_decision(d) -> dict:
    """Force a backend answer into the frozen vocabulary; fail closed on anything else."""
    if not isinstance(d, dict):
        return {"decision": BLOCKED, "reason": f"safety returned {type(d).__name__}, not a decision"}
    raw = str(d.get("decision", "")).strip().lower()
    if raw in DECISIONS:
        return d
    if raw in _LEGACY:
        return {**d, "decision": _LEGACY[raw], "normalized_from": raw}
    return {**d, "decision": BLOCKED, "normalized_from": raw or None,
            "reason": f"unknown safety decision {raw!r}; failing closed"}


# ---------------------------------------------------------------- backends
class MockSafety:
    name = "mock"

    def check(self, request: dict) -> dict:
        _warn_once("[safety] MOCK safety in use: low-risk actions approved, always-ask list asks.")
        action = (request.get("action_type") or "").lower()
        risk, _ = classify(action)
        risk = request.get("risk_level") or risk
        mode = policy_mode()
        base = {"action_id": request.get("action_id"), "task_id": request.get("task_id"),
                "risk_level": risk, "policy_id": "mock-policy", "policy_mode": mode, "mock": True}
        app = (request.get("application") or "").lower()
        if request.get("destructive"):
            return {**base, "decision": NEEDS_USER_APPROVAL, "always_ask": True,
                    "reason": f"always-ask: this action {request['destructive']}"}
        if any(w in action for w in ALWAYS_ASK):
            return {**base, "decision": NEEDS_USER_APPROVAL, "always_ask": True,
                    "reason": f"always-ask action: {action}"}
        if app and not app_allowed(app):
            return {**base, "decision": NEEDS_USER_APPROVAL, "always_ask": True,
                    "reason": f"application outside the allowlist: {request.get('application')}"}
        if mode == "strict" and risk != "low":
            return {**base, "decision": NEEDS_USER_APPROVAL, "always_ask": False,
                    "reason": f"strict mode: {risk} risk action {action}"}
        return {**base, "decision": APPROVED, "reason": "mock: allowed by policy"}


class _ModuleSafety:
    """The safety module. A crash or a nonsense answer is a BLOCK, never an approval."""

    def __init__(self, mod):
        self.mod, self.name = mod, getattr(mod, "__name__", "external")
        if not callable(getattr(mod, "check", None)):
            raise TypeError("safety provider must expose callable check(request)")

    def check(self, request: dict) -> dict:
        try:
            d = self.mod.check(request)
        except Exception as e:                                     # noqa: BLE001
            return {"decision": BLOCKED, "action_id": request.get("action_id"), "mock": False,
                    "reason": f"safety module raised {type(e).__name__}: {e}"}
        d = normalize_decision(d)
        d.setdefault("action_id", request.get("action_id"))
        d.setdefault("mock", False)
        return d


# ---------------------------------------------------------------- approver (bound to one run)
_approver = [None]
NELLY_APPROVAL_REMIND_S = 10.0          # seconds between "still waiting" lines while an approval is open


@contextmanager
def bind_approver(fn):
    """
    Bind the thing that can ask a human, for the duration of ONE run.
        fn(proposal: dict) -> {"granted": bool, "scope": "once" | "session"}
    proposal = {"request": <frozen request>, "hash", "reason", "risk_level", "scopes": [...]}
    Code that never binds one (tests, headless, scheduled runs) has NO approver: the run pauses.
    """
    prev, _approver[0] = _approver[0], fn
    try:
        yield
    finally:
        _approver[0] = prev


def console_approver(proposal: dict) -> dict:
    """The simplest approver: ask on the terminal. Reading the answer never defaults to yes."""
    req = proposal["request"]
    print("\n[approval needed]")
    print(f"  action : {req.get('action_type')}  on {req.get('application')}  target={req.get('target_element_id')}")
    print(f"  params : {req.get('parameters')}")
    print(f"  why    : {proposal.get('reason')}   (risk: {proposal.get('risk_level')}, hash {proposal['hash'][:10]})")
    scopes = proposal.get("scopes") or ["once"]
    opts = "[y] allow once" + ("  [s] allow for this session" if "session" in scopes else "") + "  [n] deny"
    import threading, time                                              # noqa: E401  (only the console approver)
    answered, since = threading.Event(), time.monotonic()

    def remind():                                                       # a pending approval never looks like a hang
        while not answered.wait(NELLY_APPROVAL_REMIND_S):
            print(f"\a\n  [approval] still waiting for your answer ({int(time.monotonic() - since)}s): {opts} > ",
                  end="", flush=True)

    threading.Thread(target=remind, daemon=True).start()
    try:
        for attempt in range(3):
            try:
                ans = input(f"  {opts} > ").strip().lower()
            except EOFError:
                return {"granted": False, "scope": "once"}
            if ans == "y":
                return {"granted": True, "scope": "once"}
            if ans == "s" and "session" in scopes:
                return {"granted": True, "scope": "session"}
            if ans in ("n", ""):
                return {"granted": False, "scope": "once"}
            # Not understood (for example the Arabic layout types a different letter for the y key).
            # Never a yes: ask again, and after 3 unclear answers it is a no.
            print("  not understood: type y, s or n (check the keyboard language is English)")
        return {"granted": False, "scope": "once"}
    finally:
        answered.set()


# ---------------------------------------------------------------- the gate
class Gate:
    """Wraps any backend: freezes the proposal, applies scopes, asks the bound approver."""

    def __init__(self, backend):
        self.backend = backend
        self.name = getattr(backend, "name", "backend")
        self.session_grants = {}                    # (action_type, application) -> approval_id
        self.once_grants = {}                       # _once_key(request) -> approval_id: approved, not yet run

    @staticmethod
    def _once_key(req: dict) -> tuple:
        """The LOGICAL action, not the request instance: task + what + where + element + text-ish params.
        bbox_norm is dropped (it wobbles between looks); target_stable_id (the same physical control across
        looks) wins over the per-look element id. An approval is reused only for a retry of the very same
        action, and only until it actually runs (forget) — so 'once' still means once."""
        params = {k: v for k, v in (req.get("parameters") or {}).items() if k != "bbox_norm"}
        target = req.get("target_stable_id") or req.get("target_element_id")
        return (str(req.get("task_id") or ""), (req.get("action_type") or "").lower(),
                (req.get("application") or "").lower(), str(target or ""),
                json.dumps(params, sort_keys=True, default=str, ensure_ascii=False))

    @staticmethod
    def _key(req: dict) -> tuple:
        return ((req.get("action_type") or "").lower(), (req.get("application") or "").lower())

    def check(self, request: dict) -> dict:
        mock_live = live_input_requested() and getattr(self.backend, "name", "") == "mock"
        if mock_live and not restricted_mock_live_enabled():
            return {"decision": BLOCKED, "action_id": request.get("action_id"),
                    "task_id": request.get("task_id"), "mock": True,
                    "reason": "live execution is blocked: MOCK safety is active; configure a real "
                              "NELLY_SAFETY_MODULE exposing check(request)"}
        compatibility_block = mock_live and not restricted_mock_action_allowed(request)
        h = proposal_hash(request)
        d = dict(normalize_decision(self.backend.check(request)))
        d["proposal_hash"] = h
        d.setdefault("policy_mode", policy_mode())
        if compatibility_block:
            return {**d, "decision": BLOCKED, "policy_id": "mock-restricted-live-policy",
                    "reason": "blocked by restricted_mock_live: action, task intent, Notepad HWND, owned dialog, "
                              "or target could not be verified"}
        if mock_live and restricted_mock_action_requires_approval(request):
            d = {**d, "decision": NEEDS_USER_APPROVAL, "always_ask": True,
                 "policy_id": "mock-restricted-notepad-approval",
                 "reason": restricted_mock_approval_reason(request)}
        if d["decision"] != NEEDS_USER_APPROVAL:
            return d

        always = bool(d.get("always_ask"))
        key = self._key(request)
        if not always and key in self.session_grants:
            return {**d, "decision": APPROVED, "approval_scope": "session",
                    "approval_id": self.session_grants[key],
                    "reason": f"{d.get('reason')} (allowed earlier for this session)"}

        if not always and _task_grant[0]:
            # The user typed an up-front permission for THIS task (run.py --allow-task, or "allow: <task>").
            # Never for the always-ask list (delete, send, pay, ...) and never for a blocked action.
            print(f"[safety] allowed by your permission for this task: {request.get('action_type')} "
                  f"on {request.get('application')}")
            return {**d, "decision": APPROVED, "approval_id": str(uuid.uuid4()), "approval_scope": "task",
                    "reason": f"{d.get('reason')} (the user allowed this whole task up front)"}

        # A RETRY of an action the user already approved whose attempt did not complete (stale, occluded,
        # window moved, ...): reuse that approval instead of asking the identical question again. Spent by
        # forget() the moment the action actually runs, so an approval is never reused after a success.
        earlier = self.once_grants.get(self._once_key(request))
        if earlier:
            return {**d, "decision": APPROVED, "approval_scope": "once", "approval_id": earlier,
                    "reason": f"{d.get('reason')} (approved earlier in this task; the previous attempt did not complete)"}

        approver = _approver[0]
        if approver is None:
            return {**d, "approver": "none",
                    "reason": f"{d.get('reason')} (no approver bound: the run pauses)"}

        scopes = ["once"] if always else ["once", "session"]          # never offer a scope we would discard
        answer = approver({"request": json.loads(freeze(request)), "hash": h, "reason": d.get("reason"),
                           "risk_level": d.get("risk_level"), "scopes": scopes}) or {}
        approval_id = str(uuid.uuid4())
        if not answer.get("granted"):
            return {**d, "decision": REJECTED, "approval_id": approval_id, "approval_scope": "once",
                    "reason": f"{d.get('reason')} (user said no)"}
        scope = answer.get("scope") if answer.get("scope") in scopes else "once"
        if scope == "session":
            self.session_grants[key] = approval_id
        else:
            self.once_grants[self._once_key(request)] = approval_id    # a retry reuses it until it runs
        return {**d, "decision": APPROVED, "approval_id": approval_id, "approval_scope": scope,
                "reason": f"{d.get('reason')} (user approved, {scope})"}

    def forget(self, request: dict) -> None:
        """The action ran: its 'once' approval is spent. The next identical action asks again."""
        self.once_grants.pop(self._once_key(request), None)


_gate = [None]
_task_grant = [False]


def grant_task(on: bool = True):
    """The user's up-front permission for ONE task: medium/high-risk actions are not asked one by one.
    Delete / send / submit / pay / ... (always-ask) are still asked every time. Turn it off when the task ends."""
    _task_grant[0] = bool(on)


def task_granted() -> bool:
    return _task_grant[0]


def reset():
    """Forget session grants and the cached gate (tests, or a new session)."""
    _gate[0] = None
    _task_grant[0] = False


def get_safety() -> Gate:
    if _gate[0] is not None:
        # Re-check execution mode even when a caller cached the gate during dry-run.
        # Otherwise a later env change to LIVE could skip the startup fail-closed guard.
        assert_live_safety_ready(_gate[0])
        return _gate[0]
    backend = None
    name = os.getenv("NELLY_SAFETY_MODULE", "")
    if name:
        try:
            mod = importlib.import_module(name)
            if hasattr(mod, "check"):
                backend = _ModuleSafety(mod)
            else:
                print(f"[safety] {name} has no check(request) -> using mock")
        except Exception as e:                                    # noqa: BLE001
            print(f"[safety] cannot import {name}: {e} -> using mock")
    _gate[0] = Gate(backend or MockSafety())
    assert_live_safety_ready(_gate[0])
    return _gate[0]


def live_input_requested() -> bool:
    return os.getenv("NELLY_LIVE_INPUT", "0").strip().lower() in {"1", "true", "yes", "on"} and \
        os.getenv("NELLY_DRY_RUN", "0").strip().lower() not in {"1", "true", "yes", "on"}


def restricted_mock_live_enabled() -> bool:
    """True only for explicit live mode plus the named, process-scoped opt-in."""
    return live_input_requested() and \
        os.getenv("NELLY_ALLOW_MOCK_LIVE", "0").strip().lower() in {"1", "true", "yes", "on"} and \
        os.getenv("NELLY_MOCK_LIVE_PROFILE", "").strip().lower() == MOCK_LIVE_PROFILE


def restricted_mock_action_allowed(request: dict) -> bool:
    """Allow only actions proven to target this session's authorized Notepad window/dialog."""
    if not isinstance(request, dict) or request.get("destructive"):
        return False
    action = str(request.get("action_type") or "").strip().lower()
    app = str(request.get("application") or "").strip().lower()
    params = request.get("parameters") or {}
    if app not in MOCK_LIVE_APPS or not isinstance(params, dict):
        return False
    if action == "open_app":
        target_app = str(params.get("app") or "").strip().lower()
        return (target_app in MOCK_LIVE_APPS and set(params) == {"app"} and
                not request.get("target_element_id"))
    if action not in {"click", "double_click", "type", "press", "scroll"}:
        return False
    from execution import notepad_scope
    context = request.get("execution_context") if isinstance(request.get("execution_context"), dict) else {}
    window = context.get("window") if isinstance(context.get("window"), dict) else None
    ok, _reason, kind = notepad_scope.verify_window(str(request.get("session_id") or ""), window)
    if not ok:
        return False
    element = context.get("target_element") if isinstance(context.get("target_element"), dict) else None
    if not notepad_scope.action_intent_allowed(action, params, element or {}, request.get("task_goal", "")):
        return False
    if action == "press":
        keys = params.get("keys")
        if not notepad_scope.allowed_notepad_keys(keys):
            return False
        if kind == "owned_dialog":
            if any(str(k).strip().lower() == "delete" for k in keys):
                return False
            snap = notepad_scope.lease_snapshot(str(request.get("session_id") or "")) or {}
            mode = snap.get("dialog_mode")
            chord = tuple(sorted(str(k).strip().lower() for k in keys))
            if chord == ("ctrl", "a"):
                return bool(snap.get("dialog_filename_focused")) and mode in {"open", "save", "save_as"}
            if chord == ("enter",):
                if mode == "overwrite":
                    return True
                return bool(snap.get("pending_path")) and mode in {"open", "save", "save_as"}
            return False
        return kind == "document"
    if action in {"type", "click", "double_click", "scroll"}:
        if not request.get("target_element_id"):
            return False
        ok, _ = notepad_scope.validate_target_element(window, element)
        if not ok:
            return False
        if kind == "owned_dialog":
            snap = notepad_scope.lease_snapshot(str(request.get("session_id") or "")) or {}
            mode = snap.get("dialog_mode")
            if mode not in {"open", "save", "save_as", "overwrite"}:
                return False
            if action == "type":
                return (notepad_scope.is_filename_control(element) and
                        notepad_scope.validate_user_txt_path(
                            str(params.get("text") or ""), operation="open" if mode == "open" else mode)[0])
            if action in {"click", "double_click"}:
                label = str(element.get("text") or element.get("description") or "").strip().lower()
                if notepad_scope.is_filename_control(element):
                    return action == "click" and mode in {"open", "save", "save_as"}
                if action != "click" or not request.get("target_element_id"):
                    return False
                if mode == "open":
                    return label == "open" and bool(snap.get("pending_path"))
                if mode in {"save", "save_as"}:
                    return label == "save" and bool(snap.get("pending_path"))
                if mode == "overwrite":
                    return label in {"yes", "replace", "overwrite"}
            if action == "press":
                keys = tuple(sorted(str(k).strip().lower() for k in (params.get("keys") or [])))
                if keys == ("ctrl", "a"):
                    return bool(snap.get("dialog_filename_focused")) and mode in {"open", "save", "save_as"}
                if keys == ("enter",):
                    if mode == "overwrite":
                        return True
                    return bool(snap.get("pending_path")) and mode in {"open", "save", "save_as"}
            return False
        return kind == "document"
    return False


def restricted_mock_action_requires_approval(request: dict) -> bool:
    """Existing document edits and overwrite confirmations always require the bound approver."""
    from execution import notepad_scope
    session_id = str(request.get("session_id") or "")
    snap = notepad_scope.lease_snapshot(session_id) or {}
    action = str(request.get("action_type") or "").lower()
    params = request.get("parameters") if isinstance(request.get("parameters"), dict) else {}
    context = request.get("execution_context") if isinstance(request.get("execution_context"), dict) else {}
    element = context.get("target_element") if isinstance(context.get("target_element"), dict) else {}
    label = str(element.get("text") or element.get("description") or "").strip().lower()
    mode = snap.get("dialog_mode")
    if mode == "overwrite" and action in {"click", "double_click", "press"}:
        return label in {"yes", "replace", "overwrite"} or action == "press" and "enter" in (params.get("keys") or [])
    if action == "type" and snap and not snap.get("document_is_new") and mode is None:
        return True
    if action == "press" and snap and not snap.get("document_is_new") and mode is None:
        keys = {str(k).lower() for k in (params.get("keys") or [])}
        return "delete" in keys or "backspace" in keys or keys == {"ctrl", "v"}
    return False


def restricted_mock_approval_reason(request: dict) -> str:
    action = str(request.get("action_type") or "action")
    return (f"restricted Notepad mode requires a separate user approval before this {action}; "
            "startup confirmation does not authorize document edits or overwrites")


def safety_status() -> dict:
    """Report the provider actually resolved by the safety boundary."""
    gate = get_safety()
    mock = getattr(gate.backend, "name", "") == "mock"
    configured = os.getenv("NELLY_SAFETY_MODULE", "").strip()
    if not mock:
        live_safe, reason = _probe_real_provider(gate)
    elif restricted_mock_live_enabled():
        live_safe, reason = False, "MOCK safety remains active; restricted development live profile is enabled"
    else:
        live_safe, reason = False, "MOCK safety is active; live execution is blocked"
    return {"provider": getattr(gate.backend, "name", "unknown"), "mock": mock,
            "configured_module": configured or None, "live_safe": live_safe,
            "live_input_requested": live_input_requested(),
            "restricted_mock_live": restricted_mock_live_enabled(),
            "reason": reason}


def _probe_real_provider(gate):
    try:
        probe = gate.backend.check({"probe": True, "action_id": "startup-safety-probe",
                                    "task_id": "startup-safety-probe", "action_type": "provider_probe",
                                    "risk_level": "high", "parameters": {}})
        if (not isinstance(probe, dict) or probe.get("decision") not in DECISIONS or
                probe.get("mock") is True or "safety module raised" in str(probe.get("reason", ""))):
            return False, "The configured Safety provider failed its read-only validation probe"
        return True, None
    except Exception as exc:
        return False, f"Safety provider validation failed ({type(exc).__name__})"


def assert_live_safety_ready(gate=None) -> None:
    if live_input_requested():
        gate = gate or _gate[0]
        if gate is None or getattr(gate.backend, "name", "") == "mock":
            if gate is not None and restricted_mock_live_enabled():
                return
            module = os.getenv("NELLY_SAFETY_MODULE", "").strip() or "<unset>"
            raise RuntimeError("Live desktop execution refused: no real Safety provider is active. "
                               f"NELLY_SAFETY_MODULE={module}; configure an importable provider exposing "
                               "check(request), or run with NELLY_DRY_RUN=1.")
        valid, reason = _probe_real_provider(gate)
        if not valid:
            raise RuntimeError("Live desktop execution refused: the configured real Safety provider failed "
                               f"startup validation ({reason}).")
