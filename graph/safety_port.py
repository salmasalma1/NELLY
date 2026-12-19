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
import re
import uuid
from contextlib import contextmanager

from graph import browser_policy

APPROVED, REJECTED = "approved", "rejected"
NEEDS_USER_APPROVAL, BLOCKED = "needs_user_approval", "blocked"
DECISIONS = (APPROVED, REJECTED, NEEDS_USER_APPROVAL, BLOCKED)

_LEGACY = {"allow": APPROVED, "approve": APPROVED,
           "ask": NEEDS_USER_APPROVAL, "needs_approval": NEEDS_USER_APPROVAL,
           "deny": REJECTED, "denied": REJECTED, "refuse": REJECTED, "refused": REJECTED}

# Actions that must never be auto-approved, whatever the mode or scope.
ALWAYS_ASK = ("delete", "send", "submit", "pay", "purchase", "uninstall", "format")

# A press or a click can delete without any action type saying so (the Delete key, a "Delete" menu item).
# The request builder asks destructive_reason(); a non-empty answer makes the request always-ask.
DESTRUCTIVE_KEYS = ("delete", "del")
DESTRUCTIVE_WORDS = ("delete", "remove", "erase", "recycle bin", "discard", "move to trash", "uninstall",
                     "حذف", "امسح", "مسح", "إزالة", "ازالة", "إلغاء التثبيت", "الغاء التثبيت")

# Spending money: a "Buy now" or "Pay" button is an ordinary click, so its label is the only sign.
PAY_WORDS = ("buy", "pay", "purchase", "checkout", "donate", "شراء", "اشتر", "اشتري", "ادفع", "دفع")   # whole words
PAY_PHRASES = ("place order", "place your order", "order now", "confirm order", "check out",
               "إتمام الطلب", "اتمام الطلب", "تأكيد الطلب")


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
    """Why this action may delete, SEND or BUY something, or "" when nothing points that way. Fail-safe: a false positive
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
        words = set(re.findall(r"\w+", text))                 # "Send." and "Send (Ctrl+Enter)" are still "send"
        pay = next((w for w in PAY_WORDS if w in words), None) or next((p for p in PAY_PHRASES if p in text), None)
        if pay:
            return f"clicks a control labelled '{pay}', which may spend money"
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
        if app and not browser_policy.is_browser(request) and not app_allowed(app):     # sites have their own rule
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
        self.site_grants = set()                    # (task_id, site): the user let this task read the site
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
    def _same_thing(req: dict) -> bool:
        """May a retry reuse the user's "yes"? Not when a delete or send does not say WHAT it acts on: the Delete key
        acts on whatever is selected by then, and an element number can belong to another element after a new look."""
        return not req.get("destructive") or bool(req.get("target_stable_id"))

    @staticmethod
    def _key(req: dict) -> tuple:
        if browser_policy.is_browser(req):                 # per site, and per control: never "click in the browser"
            facts = req.get("browser") or {}
            return ("browser", facts.get("site"), "site" if req.get("action_type") == "navigate"
                    else (req.get("action_type"), req.get("target_stable_id")))
        return ((req.get("action_type") or "").lower(), (req.get("application") or "").lower())

    def site_allowed(self, request: dict) -> bool:
        site = (request.get("browser") or {}).get("site")
        return bool(site) and (browser_policy.listed_site(site) or ("browser", site, "site") in self.session_grants
                               or (str(request.get("task_id") or ""), site) in self.site_grants)

    def check(self, request: dict) -> dict:
        h = proposal_hash(request)
        d = dict(normalize_decision(self.backend.check(request)))
        if browser_policy.is_browser(request):
            d = browser_policy.floor(d, request, self.site_allowed(request))
        d["proposal_hash"] = h
        d.setdefault("policy_mode", policy_mode())
        if d["decision"] != NEEDS_USER_APPROVAL:
            return d

        always = bool(d.get("always_ask"))
        key = self._key(request)
        if not always and key in self.session_grants:
            return {**d, "decision": APPROVED, "approval_scope": "session",
                    "approval_id": self.session_grants[key],
                    "reason": f"{d.get('reason')} (allowed earlier for this session)"}

        if not always and _task_grant[0] and not d.get("site_access"):       # a new site is always the user's choice
            # The user typed an up-front permission for THIS task (run.py --allow-task, or "allow: <task>").
            # Never for the always-ask list (delete, send, pay, ...) and never for a blocked action.
            print(f"[safety] allowed by your permission for this task: {request.get('action_type')} "
                  f"on {request.get('application')}")
            return {**d, "decision": APPROVED, "approval_id": str(uuid.uuid4()), "approval_scope": "task",
                    "reason": f"{d.get('reason')} (the user allowed this whole task up front)"}

        # A RETRY of an action the user already approved whose attempt did not complete (stale, occluded,
        # window moved, ...): reuse that approval instead of asking the identical question again. Spent by
        # forget() the moment the action actually runs, so an approval is never reused after a success.
        earlier = self.once_grants.get(self._once_key(request)) if self._same_thing(request) else None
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
                    "denied_by_user": True,               # a person said no: the run stops, it never re-plans around it
                    "reason": f"{d.get('reason')} (user said no)"}
        scope = answer.get("scope") if answer.get("scope") in scopes else "once"
        if d.get("site_access"):
            self.site_grants.add((str(request.get("task_id") or ""), request["browser"]["site"]))
        if scope == "session":
            self.session_grants[key] = approval_id
        else:
            self.once_grants[self._once_key(request)] = approval_id    # a retry reuses it until it runs
        return {**d, "decision": APPROVED, "approval_id": approval_id, "approval_scope": scope,
                "reason": f"{d.get('reason')} (user approved, {scope})"}

    def forget(self, request: dict) -> None:
        """The action ran: its 'once' approval is spent. The next identical action asks again."""
        self.once_grants.pop(self._once_key(request), None)

    def authorize_backend_fallback(self, request: dict) -> dict:
        """May a step meant for one backend run on another (today: web work on the desktop executor when Playwright
        cannot be used)? Only the configured safety module can allow it, explicitly:
            authorize_backend_fallback(request) -> {"decision": "allow", "reason": "<why>", "policy_id": "<optional>"}
        No such function (the mock has none), an exception, or any other answer -> not authorized.
        `request` carries no user words: {"kind", "from", "to", "why", "node_id", "application"}.
        Returns {"authorized": bool, "reason": str, "policy": str}, fixed or truncated text only."""
        fn = getattr(self.backend, "authorize_backend_fallback", None) or \
            getattr(getattr(self.backend, "mod", None), "authorize_backend_fallback", None)
        if not callable(fn):
            return {"authorized": False, "policy": self.name, "reason": "the safety policy has no rule that allows it"}
        try:
            answer = fn(dict(request))
        except Exception as e:                                         # noqa: BLE001  (a crash is a no)
            return {"authorized": False, "policy": self.name, "reason": f"the safety policy failed ({type(e).__name__})"}
        why = answer.get("reason") if isinstance(answer, dict) else None
        if isinstance(answer, dict) and answer.get("decision") == "allow" and isinstance(why, str) and why.strip():
            return {"authorized": True, "policy": str(answer.get("policy_id") or self.name)[:80],
                    "reason": " ".join(why.split())[:200]}
        return {"authorized": False, "policy": self.name, "reason": "the safety policy did not allow it"}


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
    return _gate[0]
