"""Post-action verification (vision side): after an important action, capture the screen again,
check that the expected change happened, re-perceive when it did not, and recommend a recovery.

    execute -> wait settle_s -> capture + fast perceive -> checks
                                   |- success -> done
                                   '- failure / uncertain -> wait retry_settle_s -> capture again
                                        -> perceive (VLM forced when a text check failed) -> checks
    still failing -> categorise -> fresh capture, re-perceive, re-ground the target
                  -> RecoveryPolicy: retry (only safe, understood, reversible cases) | ask_user |
                     request_approval (irreversible) | abort

Checks are split in two kinds:
- strong: text appears / disappears, window title, window change (need perception)
- weak:   pixel change of the screen or a region (cheap, but any change passes)
Success needs every check to pass and at least one strong check; weak-only evidence gives
"uncertain". The agent's verify() node reads the VerificationResult (before / after ids, checks,
failure category, recommended recovery) and makes the final call; the safety policy and its
human-approval step stay with the safety module (passed in here as the `approve` callback).

Private values never reach evidence strings: sensitive calls get no text check on the typed
value, and every detail goes through privacy.redact().
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Literal

import numpy as np
from PIL import Image

from contracts.actions import (ActionResult, CheckEvidence, FailureCategory, RecoveryInfo, ToolCall,
                               VerificationResult)
from contracts.perception import GroundingResult, ScreenInfo, ScreenObservation, UIElement, WindowInfo

from .confidence import normalize, text_relevance
from .perception import Perceiver
from .privacy import MASK, is_sensitive_call, redact

CaptureFn = Callable[[], tuple[Image.Image, ScreenInfo, WindowInfo | None]]
Status = Literal["success", "failure", "uncertain"]

# tools whose effect we verify; waiting / talking to the user changes nothing on screen
SKIP_VERIFY = {"wait", "ask_user", "done"}


class Check(str, Enum):
    TEXT_APPEARS = "text_appears"
    TEXT_DISAPPEARS = "text_disappears"
    WINDOW_TITLE_CONTAINS = "window_title_contains"
    WINDOW_CHANGES = "window_changes"
    SCREEN_CHANGES = "screen_changes"
    REGION_CHANGES = "region_changes"


STRONG = {Check.TEXT_APPEARS, Check.TEXT_DISAPPEARS, Check.WINDOW_TITLE_CONTAINS, Check.WINDOW_CHANGES}
TEXT_CHECKS = {Check.TEXT_APPEARS, Check.TEXT_DISAPPEARS}


@dataclass
class Expectation:
    check: Check
    value: str | None = None                                   # text or title fragment
    region_norm: tuple[float, float, float, float] | None = None  # for REGION_CHANGES
    private: bool = False                                      # value never appears in evidence


@dataclass
class CheckResult:
    expectation: Expectation
    status: Literal["pass", "fail", "unknown"]
    detail: str


@dataclass
class VerificationOutcome:
    status: Status
    checks: list[CheckResult]
    before_id: str
    after_id: str
    after: ScreenObservation
    attempts: int = 1
    reperceived: bool = False
    timings_ms: dict[str, float] = field(default_factory=dict)

    def to_contract(self, call_id: str, failure: FailureCategory | None = None,
                    recovery: RecoveryInfo | None = None) -> VerificationResult:
        return VerificationResult(
            call_id=call_id, status=self.status, before_id=self.before_id, after_id=self.after_id,
            checks=[CheckEvidence(check=r.expectation.check.value, status=r.status, detail=redact(r.detail),
                                  strong=r.expectation.check in STRONG) for r in self.checks],
            attempts=self.attempts, reperceived=self.reperceived,
            failure_category=failure if self.status != "success" else None,
            recovery=recovery or RecoveryInfo(), timings_ms=self.timings_ms)


# ------------------------------------------------------------------ expectations
def default_expectations(call: ToolCall, target: UIElement | None = None) -> list[Expectation]:
    """What an action should change when the planner gave nothing more precise."""
    tool, args = call.tool.lower(), call.args
    sensitive = is_sensitive_call(call.tool, args, call.sensitive)
    exps: list[Expectation] = []
    if tool in {"type_text"} and args.get("text") and not sensitive:
        last_line = str(args["text"]).strip().splitlines()[-1] if str(args["text"]).strip() else ""
        if last_line:
            exps.append(Expectation(Check.TEXT_APPEARS, last_line[:40]))
    elif tool in {"open_app", "launch_app", "focus_window"} and (args.get("name") or args.get("title")):
        exps.append(Expectation(Check.WINDOW_TITLE_CONTAINS, str(args.get("title") or args["name"])))
    elif tool == "save_file" and args.get("filename"):
        stem = str(args["filename"]).replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        exps.append(Expectation(Check.WINDOW_TITLE_CONTAINS, stem))
    if target is not None and ("click" in tool or (sensitive and tool == "type_text")):
        exps.append(Expectation(Check.REGION_CHANGES, region_norm=target.bbox_norm))
    exps.append(Expectation(Check.SCREEN_CHANGES))
    return exps


# ------------------------------------------------------------------ evidence
def pixel_change(a: Image.Image | None, b: Image.Image | None,
                 region_norm: tuple[float, float, float, float] | None = None, pad: float = 0.02) -> float | None:
    """Share of pixels (0-1) whose grey value changed by more than 10 %, on a 960 px wide copy.
    A share, not a mean: one typed line on a dark editor moves the mean by only ~0.3 %, but it
    clearly changes ~1 % of the pixels. None without images."""
    if a is None or b is None:
        return None
    if a.size != b.size:
        return 1.0
    if region_norm is not None:
        w, h = a.size
        x1, y1, x2, y2 = region_norm
        box = (int(max(0, x1 - pad) * w), int(max(0, y1 - pad) * h),
               int(min(1, x2 + pad) * w), int(min(1, y2 + pad) * h))
        a, b = a.crop(box), b.crop(box)
    scale = min(1.0, 960 / max(1, a.width))
    size = (max(1, int(a.width * scale)), max(1, int(a.height * scale)))
    ga = np.asarray(a.convert("L").resize(size, Image.BOX), dtype=np.float32)
    gb = np.asarray(b.convert("L").resize(size, Image.BOX), dtype=np.float32)
    return float((np.abs(ga - gb) > 25.5).mean())


def window_norm(obs: ScreenObservation) -> tuple[float, float, float, float] | None:
    """Active window as a 0-1 box, so the taskbar clock does not count as "the screen changed"."""
    if obs.window is None or obs.window.bounds is None:
        return None
    l, t, r, b = obs.window.bounds
    s = obs.screen
    box = (max(0.0, (l - s.left) / s.w), max(0.0, (t - s.top) / s.h),
           min(1.0, (r - s.left) / s.w), min(1.0, (b - s.top) / s.h))
    return box if box[0] < box[2] and box[1] < box[3] else None


def text_count(obs: ScreenObservation, text: str, threshold: float = 0.8) -> int:
    """How many elements show `text` (fuzzy); falls back to a substring search of the OCR text."""
    n = sum(1 for e in obs.elements
            if max(text_relevance(text, e.text), text_relevance(text, e.description)) >= threshold)
    if n == 0 and normalize(text) and normalize(text) in normalize(obs.ocr_text):
        n = 1
    return n


def evaluate(exp: Expectation, before: ScreenObservation, after: ScreenObservation,
             before_img: Image.Image | None, after_img: Image.Image | None, pixel_threshold: float) -> CheckResult:
    c = exp.check
    shown = MASK if exp.private else repr(exp.value)
    if c in TEXT_CHECKS:
        nb, na = text_count(before, exp.value or ""), text_count(after, exp.value or "")
        detail = f"{shown}: {nb} before, {na} after"
        if c == Check.TEXT_APPEARS:
            status = "pass" if na > nb else ("unknown" if na and na == nb else "fail")
        else:
            status = "pass" if na < nb else ("unknown" if nb == 0 else "fail")
        return CheckResult(exp, status, detail)
    if c == Check.WINDOW_TITLE_CONTAINS:
        if after.window is None:
            return CheckResult(exp, "unknown", "no window info")
        ok = normalize(exp.value or "") in normalize(after.window.title)
        return CheckResult(exp, "pass" if ok else "fail", f"title {redact(after.window.title)!r}")
    if c == Check.WINDOW_CHANGES:
        if before.window is None or after.window is None:
            return CheckResult(exp, "unknown", "no window info")
        changed = (before.window.hwnd, before.window.title) != (after.window.hwnd, after.window.title)
        return CheckResult(exp, "pass" if changed else "fail",
                           f"{redact(before.window.title)!r} -> {redact(after.window.title)!r}")
    region = exp.region_norm if c == Check.REGION_CHANGES else window_norm(before)
    diff = pixel_change(before_img, after_img, region, pad=0.02 if c == Check.REGION_CHANGES else 0.0)
    if diff is None:
        return CheckResult(exp, "unknown", "frames not available")
    where = "target region" if c == Check.REGION_CHANGES else ("active window" if region else "screen")
    return CheckResult(exp, "pass" if diff >= pixel_threshold else "fail", f"{diff:.2%} of {where} pixels changed")


def aggregate(results: list[CheckResult]) -> Status:
    if any(r.status == "fail" for r in results):
        return "failure"
    if results and all(r.status == "pass" for r in results) and any(r.expectation.check in STRONG for r in results):
        return "success"
    return "uncertain"


def failure_category(outcome: VerificationOutcome) -> FailureCategory | None:
    """no_change: nothing on screen moved (the action probably did not land) - the one case a
    retry is reasonable. wrong_state: something changed, but not what was expected."""
    if outcome.status == "success":
        return None
    pixel = [r for r in outcome.checks if r.expectation.check in {Check.SCREEN_CHANGES, Check.REGION_CHANGES}]
    if pixel and all(r.status == "fail" for r in pixel):
        return "no_change"
    if any(r.status == "fail" and r.expectation.check in STRONG for r in outcome.checks):
        return "wrong_state"
    return "unknown"


# ------------------------------------------------------------------ recovery policy
@dataclass
class RecoveryPolicy:
    """When may a failed action be repeated without a human? Only when all of these hold:
    the action is reversible (not irreversible by flag or by tool name), nothing changed on screen
    (no_change / stale_target: the state is understood), the target re-grounds cleanly in a fresh
    observation, and the retry budget is not used up. Irreversible actions are never retried
    automatically; they go back for approval."""
    max_retries: int = 1
    irreversible_tools: frozenset[str] = frozenset({
        "send_email", "send_message", "post_message", "submit_form", "purchase", "pay", "delete_file",
        "delete_files", "empty_recycle_bin", "format_drive", "uninstall_app", "shutdown", "restart",
        "close_without_saving", "confirm_dialog", "accept_terms"})
    irreversible_words: tuple[str, ...] = ("delete", "send", "submit", "purchase", "pay", "remove", "format")
    retryable_failures: frozenset[str] = frozenset({"no_change", "stale_target"})

    def is_irreversible(self, call: ToolCall) -> bool:
        tool = call.tool.lower()
        return call.irreversible or tool in self.irreversible_tools or any(w in tool for w in self.irreversible_words)

    def decide(self, call: ToolCall, failure: FailureCategory | None, regrounded: GroundingResult | None,
               retries_used: int) -> RecoveryInfo:
        if self.is_irreversible(call):
            return RecoveryInfo(action="request_approval", retries_used=retries_used, regrounded=regrounded,
                                reason="irreversible action: never retried automatically")
        if failure == "execution_error":
            return RecoveryInfo(action="abort", retries_used=retries_used, reason="the executor raised an error")
        if regrounded is not None and regrounded.status in {"ambiguous", "not_found"}:
            return RecoveryInfo(action="ask_user", retries_used=retries_used, regrounded=regrounded,
                                reason=f"target is {regrounded.status} after re-perception: {regrounded.reason}")
        if failure not in self.retryable_failures:
            return RecoveryInfo(action="ask_user", retries_used=retries_used, regrounded=regrounded,
                                reason=f"state not understood ({failure}): not retrying blindly")
        if retries_used >= self.max_retries:
            return RecoveryInfo(action="ask_user", retries_used=retries_used, regrounded=regrounded,
                                reason=f"retry budget used ({retries_used}/{self.max_retries})")
        return RecoveryInfo(action="retry", retry_allowed=True, retries_used=retries_used, regrounded=regrounded,
                            reason=f"{failure}: reversible, target re-grounded")


# ------------------------------------------------------------------ the verifier
ExecuteAt = Callable[[ToolCall, object], None]   # (call, ScreenPoint | None) -> None; raises on failure


class ActionVerifier:
    def __init__(self, perceiver: Perceiver, capture: CaptureFn | None = None,
                 sleep: Callable[[float], None] = time.sleep, policy: RecoveryPolicy | None = None):
        if capture is None:
            from .capture import capture_screen
            capture = capture_screen
        self.perceiver, self.capture, self.sleep = perceiver, capture, sleep
        self.cfg = perceiver.cfg
        self.policy = policy or RecoveryPolicy()

    def observe(self, *, target: str | None = None, allow_vlm: bool = True,
                force_vlm: bool = False) -> ScreenObservation:
        return self.observe_detailed(target=target, allow_vlm=allow_vlm, force_vlm=force_vlm).observation

    def observe_detailed(self, *, target: str | None = None, allow_vlm: bool = True, force_vlm: bool = False):
        img, screen, window = self.capture()
        return self.perceiver.perceive_detailed(img, screen=screen, window=window, target=target,
                                                allow_vlm=allow_vlm, force_vlm=force_vlm)

    def verify(self, before: ScreenObservation, expectations: list[Expectation]) -> VerificationOutcome:
        t0 = time.perf_counter()
        focus = next((e.value for e in expectations if e.check == Check.TEXT_APPEARS and not e.private), None)
        before_img = self.perceiver.frame(before.screenshot_id)

        def attempt(**kw) -> tuple[ScreenObservation, list[CheckResult]]:
            after = self.observe(target=focus, **kw)
            after_img = self.perceiver.frame(after.screenshot_id)
            return after, [evaluate(e, before, after, before_img, after_img, self.cfg.pixel_change)
                           for e in expectations]

        self.sleep(self.cfg.settle_s)
        after, results = attempt(allow_vlm=False)         # fast layer only: cheap first look
        status, attempts, reperceived = aggregate(results), 1, False

        if status != "success":
            # re-perception: the UI may still be loading, or the fast layer missed the text
            self.sleep(self.cfg.retry_settle_s)
            text_missing = any(r.expectation.check in TEXT_CHECKS and r.status != "pass" for r in results)
            after, results = attempt(allow_vlm=True, force_vlm=text_missing)
            status, attempts, reperceived = aggregate(results), 2, True

        return VerificationOutcome(status, results, before.screenshot_id, after.screenshot_id, after,
                                   attempts, reperceived, {"verify": round((time.perf_counter() - t0) * 1000, 1)})

    def reground(self, target: str) -> tuple[ScreenObservation, GroundingResult]:
        """Fresh screenshot, full perception (VLM allowed and forced), target grounding."""
        res = self.observe_detailed(target=target, allow_vlm=True, force_vlm=True)
        return res.observation, res.grounding

    def run_and_verify(self, execute: Callable[[], None], call: ToolCall,
                       expectations: list[Expectation] | None = None,
                       before: ScreenObservation | None = None) -> tuple[ActionResult, VerificationOutcome | None]:
        """Capture before (if not given) -> execute -> verify. The executor stays outside the vision
        code: pass any callable that performs the action."""
        before = before or self.observe(allow_vlm=False)
        try:
            execute()
        except Exception as exc:
            return ActionResult(call_id=call.call_id, status="error", before_id=before.screenshot_id, tool=call.tool,
                                error=redact(f"{type(exc).__name__}: {exc}")), None
        if call.tool.lower() in SKIP_VERIFY:
            return ActionResult(call_id=call.call_id, status="ok", before_id=before.screenshot_id, tool=call.tool), None
        target = before.element(call.target_element_id) if call.target_element_id else None
        outcome = self.verify(before, expectations or default_expectations(call, target))
        return ActionResult(call_id=call.call_id, status="ok", before_id=before.screenshot_id, tool=call.tool,
                            target_element_id=call.target_element_id, after_id=outcome.after_id), outcome

    def run_with_recovery(self, execute_at: ExecuteAt, call: ToolCall, before: ScreenObservation, *,
                          target_phrase: str | None = None, expectations: list[Expectation] | None = None,
                          coords=None, approve: Callable[[ToolCall, str], bool] | None = None,
                          _retries: int = 0) -> tuple[ActionResult, VerificationResult]:
        """Resolve -> execute -> verify -> (re-perceive, re-ground, maybe retry), with every step checked.

        execute_at(call, point) performs the action (point: coordinates.ScreenPoint, or None for
        actions without a target). coords: a coordinates.CoordinateManager (default one if None).
        approve(call, reason) is the safety policy's human-approval hook; without it, anything that
        needs approval is returned as "request_approval" and nothing is executed again.
        target_phrase: what the target is ("Save button"), used to re-ground it in a fresh frame.
        """
        from .coordinates import CoordinateManager, TargetRejected
        coords = coords or CoordinateManager()
        retries, current, obs = _retries, call, before
        sensitive = is_sensitive_call(call.tool, call.args, call.sensitive)
        if sensitive and expectations:
            expectations = [Expectation(e.check, e.value, e.region_norm, private=True) for e in expectations]

        while True:
            point = None
            if current.target_element_id:
                try:
                    point = coords.resolve_target_point(obs, current.target_element_id)
                except TargetRejected as exc:
                    return self._stale(call, current, obs, exc, target_phrase, retries, approve, execute_at,
                                       expectations, coords)
            try:
                execute_at(current, point)
            except Exception as exc:
                res = ActionResult(call_id=call.call_id, status="error", before_id=obs.screenshot_id, tool=call.tool,
                                   target_element_id=current.target_element_id, error=redact(f"{type(exc).__name__}: {exc}"))
                return res, VerificationResult(call_id=call.call_id, status="failure", before_id=obs.screenshot_id,
                                               attempts=0, failure_category="execution_error",
                                               recovery=self.policy.decide(call, "execution_error", None, retries))
            action = ActionResult(call_id=call.call_id, status="ok", before_id=obs.screenshot_id, tool=call.tool,
                                  target_element_id=current.target_element_id, screen_point=point.xy if point else None)
            if call.tool.lower() in SKIP_VERIFY:
                return action, VerificationResult(call_id=call.call_id, status="skipped", before_id=obs.screenshot_id)
            target_el = obs.element(current.target_element_id) if current.target_element_id else None
            outcome = self.verify(obs, expectations or default_expectations(current, target_el))
            action.after_id = outcome.after_id
            if outcome.status == "success":
                return action, outcome.to_contract(call.call_id, recovery=RecoveryInfo(retries_used=retries))

            failure = failure_category(outcome)
            regrounded = None
            if target_phrase:
                obs, regrounded = self.reground(target_phrase)
            decision = self.policy.decide(call, failure, regrounded, retries)
            if decision.action == "request_approval" and approve is not None and target_phrase and \
                    regrounded is not None and regrounded.status == "grounded" and retries < self.policy.max_retries:
                if approve(call, decision.reason):
                    decision = RecoveryInfo(action="retry", retry_allowed=True, retries_used=retries,
                                            regrounded=regrounded, reason="approved by the user after failure")
            if decision.action != "retry" or regrounded is None or regrounded.element_id is None:
                if decision.action == "retry":   # retry wanted but nothing to aim at
                    decision = RecoveryInfo(action="ask_user", retries_used=retries,
                                            reason="retry needs a re-grounded target (give target_phrase)")
                return action, outcome.to_contract(call.call_id, failure, decision)
            retries += 1
            current = current.model_copy(update={"target_element_id": regrounded.element_id})

    def _stale(self, call, current, obs, exc, target_phrase, retries, approve, execute_at, expectations, coords):
        """The target could not be resolved before executing (stale frame, window moved / resized /
        gone). Nothing was executed, so re-perceiving and re-grounding is always safe; executing on
        the new target follows the same policy as a retry."""
        blocked = ActionResult(call_id=call.call_id, status="blocked", before_id=obs.screenshot_id, tool=call.tool,
                               target_element_id=current.target_element_id, error=str(exc))
        regrounded = None
        if target_phrase:
            obs, regrounded = self.reground(target_phrase)
        decision = self.policy.decide(call, "stale_target", regrounded, retries)
        if decision.action == "request_approval" and approve is not None and regrounded is not None \
                and regrounded.status == "grounded" and approve(call, f"target moved ({exc.code}); act on the re-grounded one?"):
            decision = RecoveryInfo(action="retry", retry_allowed=True, retries_used=retries, regrounded=regrounded,
                                    reason="approved by the user")
        if decision.action == "retry" and regrounded is not None and regrounded.element_id:
            new_call = current.model_copy(update={"target_element_id": regrounded.element_id})
            # an approval covers this one execution: later failures go back to the caller
            return self.run_with_recovery(execute_at, new_call, obs, target_phrase=target_phrase,
                                          expectations=expectations, coords=coords, approve=None,
                                          _retries=retries + 1)
        if decision.action == "retry":
            decision = RecoveryInfo(action="ask_user", retries_used=retries, reason="target moved and no target_phrase to re-ground it")
        return blocked, VerificationResult(call_id=call.call_id, status="failure", before_id=blocked.before_id,
                                           attempts=0, failure_category="stale_target", recovery=decision)
