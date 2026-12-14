"""Task/session-bound authorization for the restricted Notepad desktop profile.

This module never sends input. It validates a live HWND against the one Notepad
window explicitly opened/focused by the current conversation and provides pure
file-path and action-policy helpers for the Safety Gate.
"""
from __future__ import annotations

import ntpath
import os
import re
import threading
import time
from dataclasses import dataclass, field

BROKER_PROCESSES = frozenset({"explorer.exe", "applicationframehost.exe", "pickerhost.exe", "dllhost.exe"})
NAV_KEYS = frozenset({"enter", "tab", "esc", "backspace", "delete", "space", "up", "down", "left",
                      "right", "home", "end", "pageup", "pagedown"})
EDIT_CHORDS = frozenset(tuple(sorted(chord)) for chord in {
    ("ctrl", "a"), ("ctrl", "c"), ("ctrl", "v"), ("ctrl", "x"), ("ctrl", "z"), ("ctrl", "y"),
    ("ctrl", "n"), ("ctrl", "o"), ("ctrl", "s"), ("ctrl", "shift", "s"),
    ("ctrl", "home"), ("ctrl", "end"), ("ctrl", "left"), ("ctrl", "right"),
    ("ctrl", "backspace"), ("ctrl", "delete"),
})
EDIT_INTENT = re.compile(r"\b(type|write|edit|replace|insert|paste|select|save|open)\b|\u0627\u0643\u062a\u0628|\u0639\u062f\u0651\u0644|\u0639\u062f\u0644|\u0627\u0633\u062a\u0628\u062f\u0644|\u0627\u0644\u0635\u0642|\u0627\u062d\u0641\u0638|\u0627\u0641\u062a\u062d", re.I)
MODIFY_INTENT = re.compile(r"\b(edit|modify|replace|change|overwrite|update)\b|\u0639\u062f\u0651\u0644|\u0639\u062f\u0644|\u0627\u0633\u062a\u0628\u062f\u0644|\u063a\u064a\u0651\u0631|\u063a\u064a\u0631", re.I)
TYPE_INTENT = re.compile(r"\b(type|write|edit|replace|insert|paste|enter text)\b|\u0627\u0643\u062a\u0628|\u0627\u062f\u062e\u0644|\u0639\u062f\u0651\u0644|\u0639\u062f\u0644|\u0627\u0633\u062a\u0628\u062f\u0644", re.I)
OPEN_INTENT = re.compile(r"\b(open|load)\b|\u0627\u0641\u062a\u062d", re.I)
SAVE_INTENT = re.compile(r"\b(save|save as|overwrite)\b|\u0627\u062d\u0641\u0638", re.I)
SELECT_INTENT = re.compile(r"\b(click|tap|select|highlight|copy|cut|paste|undo|redo|navigate|scroll)\b|\u0627\u0636\u063a\u0637|\u0627\u0646\u0642\u0631|\u062d\u062f\u062f|\u0627\u0646\u0633\u062e|\u0642\u0635|\u0627\u0644\u0635\u0642|\u062a\u0631\u0627\u062c\u0639", re.I)


@dataclass
class NotepadLease:
    session_id: str
    hwnd: int
    pid: int
    process: str
    executable: str
    process_created: float
    document_is_new: bool
    document_path: str | None = None
    dialog_mode: str | None = None           # open | save | save_as | overwrite
    dialog_filename_focused: bool = False
    pending_path: str | None = None
    pending_path_exists: bool = False
    audit_events: list[dict] = field(default_factory=list)
    last_seen: float = field(default_factory=time.monotonic)


_lock = threading.RLock()
_leases: dict[str, NotepadLease] = {}
LEASE_IDLE_TTL_S = 60 * 60


def _norm_process(value: str) -> str:
    return ntpath.basename(str(value or "")).strip().lower()


def trusted_notepad_identity(identity: dict) -> bool:
    """Accept only the Windows inbox executable or the installed packaged Notepad binary."""
    if not isinstance(identity, dict) or _norm_process(identity.get("process")) != "notepad.exe":
        return False
    executable = ntpath.normcase(ntpath.normpath(str(identity.get("executable") or "")))
    if not executable:
        return False
    windows = ntpath.normcase(ntpath.normpath(os.environ.get("WINDIR", r"C:\Windows")))
    if executable in {ntpath.join(windows, "system32", "notepad.exe"),
                      ntpath.join(windows, "syswow64", "notepad.exe")}:
        return True
    lower = executable.lower()
    marker = r"\windowsapps\microsoft.windowsnotepad_"
    return marker in lower and lower.endswith(r"\notepad\notepad.exe")


def _native_identity(hwnd: int) -> dict | None:
    """Read the current live HWND/process identity; never infer identity from title text."""
    if os.name != "nt":
        return None
    try:
        import psutil
        import win32gui
        import win32process
        hwnd = int(hwnd)
        if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        process = psutil.Process(int(pid))
        root = int(win32gui.GetAncestor(hwnd, 3) or 0)
        root_pid = win32process.GetWindowThreadProcessId(root)[1] if root else 0
        owner = int(win32gui.GetWindow(hwnd, 4) or 0)
        return {"hwnd": hwnd, "pid": int(pid), "process": process.name().lower(),
                "executable": process.exe(), "process_created": float(process.create_time()),
                "root_owner_hwnd": root, "root_owner_pid": int(root_pid or 0),
                "owner_hwnd": owner, "class_name": str(win32gui.GetClassName(hwnd) or ""),
                "visible": bool(win32gui.IsWindowVisible(hwnd))}
    except Exception:
        return None


def _foreground_hwnd() -> int:
    try:
        import win32gui
        return int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        return 0


def bind_foreground(session_id: str, *, newly_launched: bool) -> tuple[bool, str]:
    """Bind exactly the current Notepad top-level window after the real executor opened/focused it."""
    if not session_id:
        return False, "restricted Notepad execution needs a session id"
    hwnd = _foreground_hwnd()
    identity = _native_identity(hwnd)
    if not identity or not trusted_notepad_identity(identity):
        return False, "the foreground window is not a verified Windows Notepad executable"
    root = identity.get("root_owner_hwnd")
    if not root or int(root) != int(hwnd) or identity.get("root_owner_pid") != identity.get("pid"):
        return False, "Notepad foreground window has an unexpected Win32 root-owner relationship"
    lease = NotepadLease(session_id=str(session_id), hwnd=int(hwnd), pid=int(identity["pid"]),
                         process=str(identity["process"]), executable=str(identity["executable"]),
                         process_created=float(identity["process_created"]), document_is_new=bool(newly_launched))
    with _lock:
        if any(other.session_id != lease.session_id and other.hwnd == lease.hwnd and other.pid == lease.pid
               for other in _leases.values()):
            return False, "this Notepad HWND is already bound to another NELLY session"
        _leases[str(session_id)] = lease
    return True, "authorized Notepad window bound to this session"


def revoke(session_id: str) -> None:
    with _lock:
        _leases.pop(str(session_id or ""), None)


def revoke_all() -> None:
    with _lock:
        _leases.clear()


def _lease(session_id: str) -> NotepadLease | None:
    now = time.monotonic()
    with _lock:
        lease = _leases.get(str(session_id or ""))
        if not lease:
            return None
        if now - lease.last_seen > LEASE_IDLE_TTL_S:
            _leases.pop(lease.session_id, None)
            return None
        identity = _native_identity(lease.hwnd)
        if (not identity or not trusted_notepad_identity(identity) or identity["pid"] != lease.pid or
                abs(identity["process_created"] - lease.process_created) > 0.01 or
                ntpath.normcase(identity["executable"]) != ntpath.normcase(lease.executable)):
            _leases.pop(lease.session_id, None)
            return None
        lease.last_seen = now
        return lease


def verify_window(session_id: str, window: dict, *, require_foreground: bool = True) -> tuple[bool, str, str | None]:
    """Return whether the observed HWND is the bound Notepad window or its exact owned dialog."""
    lease = _lease(session_id)
    if lease is None:
        return False, "no live Notepad window is authorized for this session", None
    if not isinstance(window, dict) or not window.get("hwnd") or not window.get("pid"):
        return False, "the observation has no verifiable window handle/process id", None
    try:
        hwnd = int(window["hwnd"])
        pid = int(window["pid"])
    except (TypeError, ValueError, OverflowError):
        return False, "the observation window identity is malformed", None
    actual = _native_identity(hwnd)
    if not actual or actual["pid"] != pid:
        return False, "the observed HWND is stale or its process id changed", None
    if hwnd == lease.hwnd:
        if pid != lease.pid or not trusted_notepad_identity(actual):
            return False, "the observed Notepad HWND no longer matches its authorized process", None
        if int(actual.get("root_owner_hwnd") or 0) != lease.hwnd:
            return False, "the observed Notepad window has an unexpected root owner", None
        target_kind = "document"
    else:
        # A dialog is accepted only when live Win32 says its exact GA_ROOTOWNER is the
        # one authorized Notepad HWND. Process names/titles alone never grant access.
        if (int(actual.get("root_owner_hwnd") or 0) != lease.hwnd or
                int(actual.get("root_owner_pid") or 0) != lease.pid or
                int(window.get("root_owner_hwnd") or 0) != lease.hwnd or
                int(window.get("root_owner_pid") or 0) != lease.pid or
                actual["process"] not in BROKER_PROCESSES | {lease.process}):
            return False, "the dialog is not owned by this session's exact Notepad HWND", None
        if actual["process"] == lease.process and hwnd != lease.hwnd:
            # Separate Notepad windows, even in the same process, are not authorized by this lease.
            return False, "another Notepad window is outside this session's authorization", None
        target_kind = "owned_dialog"
    if require_foreground and _foreground_hwnd() != hwnd:
        return False, "the authorized target is not the current foreground window; refusing to redirect input", None
    return True, "verified session-bound Notepad target", target_kind


def validate_target_element(window: dict, element: dict | None) -> tuple[bool, str]:
    if not isinstance(element, dict):
        return False, "the target element is missing UIA/window evidence"
    try:
        native_pid = int(element.get("native_process_id") or 0)
        native_hwnd = int(element.get("native_hwnd") or 0)
        window_pid = int(window.get("pid") or 0)
        window_hwnd = int(window.get("hwnd") or 0)
    except (TypeError, ValueError, OverflowError):
        return False, "the target element identity is malformed"
    # A UIA-native element must belong to the observed target process or be a child of
    # its observed dialog. Without native HWND identity, callers must still provide a
    # grounded box and the existing CoordinateManager performs the live window bounds check.
    if native_pid and native_pid != window_pid:
        return False, "the target UIA element belongs to a different process"
    if native_hwnd and native_hwnd != window_hwnd:
        try:
            import win32gui
            if not win32gui.IsChild(window_hwnd, native_hwnd):
                return False, "the target UIA HWND is outside the authorized window"
        except Exception:
            return False, "the target UIA HWND relationship could not be verified"
    if not element.get("bbox_norm"):
        return False, "the target has no grounded coordinate bounds"
    return True, "target element belongs to the authorized window"


def has_edit_intent(task_goal: str) -> bool:
    return bool(EDIT_INTENT.search(str(task_goal or "")))


def has_modify_intent(task_goal: str) -> bool:
    return bool(MODIFY_INTENT.search(str(task_goal or "")))


def action_intent_allowed(action: str, params: dict, target: dict, task_goal: str) -> bool:
    """Require task-level intent for the particular Notepad operation, not a generic edit keyword."""
    goal = str(task_goal or "")
    label = str((target or {}).get("text") or (target or {}).get("description") or "").strip().lower()
    keys = tuple(sorted(str(key).strip().lower() for key in ((params or {}).get("keys") or [])))
    if action == "type":
        if is_filename_control(target):
            return bool(OPEN_INTENT.search(goal) or SAVE_INTENT.search(goal))
        return bool(TYPE_INTENT.search(goal))
    if action == "scroll":
        return bool(SELECT_INTENT.search(goal))
    if action in {"click", "double_click"}:
        if is_filename_control(target):
            return bool(OPEN_INTENT.search(goal) or SAVE_INTENT.search(goal))
        if label in {"open", "open...", "open file", "file"}:
            return bool(OPEN_INTENT.search(goal) or SAVE_INTENT.search(goal))
        if label in {"save", "save...", "save as", "save as...", "yes", "replace", "overwrite"}:
            return bool(SAVE_INTENT.search(goal))
        return bool(TYPE_INTENT.search(goal) or SELECT_INTENT.search(goal))
    if action == "press":
        if keys == ("ctrl", "o"):
            return bool(OPEN_INTENT.search(goal))
        if keys in {("ctrl", "s"), ("ctrl", "s", "shift")}:
            return bool(SAVE_INTENT.search(goal))
        if keys == ("ctrl", "n"):
            return bool(re.search(r"\b(new|create)\b|\u062c\u062f\u064a\u062f|\u0627\u0646\u0634\u0626", goal, re.I))
        return bool(TYPE_INTENT.search(goal) or SELECT_INTENT.search(goal) or OPEN_INTENT.search(goal) or SAVE_INTENT.search(goal))
    return False


def allowed_notepad_keys(keys) -> bool:
    if not isinstance(keys, list) or not keys:
        return False
    chord = tuple(sorted(str(key).strip().lower() for key in keys))
    if chord in EDIT_CHORDS:
        return True
    if "win" in chord or "winleft" in chord or "alt" in chord:
        return chord == ("alt", "f")
    if "ctrl" in chord or "shift" in chord:
        return False
    return len(chord) == 1 and chord[0] in NAV_KEYS


def is_filename_control(element: dict | None) -> bool:
    if not isinstance(element, dict):
        return False
    automation_id = str(element.get("automation_id") or "").strip().lower()
    control_type = str(element.get("control_type") or "").strip().lower().replace(" ", "")
    return ("filename" in automation_id or "file name" in automation_id or
            (control_type == "edit" and "file name" in str(element.get("text") or "").lower()))


def validate_user_txt_path(value: str, *, operation: str, user_profile: str | None = None,
                           exists_fn=os.path.isfile, isdir_fn=os.path.isdir,
                           realpath_fn=os.path.realpath) -> tuple[bool, str | None, bool, str]:
    """Validate an absolute local .txt path under the interactive user's profile.

    File reads/saves still occur only through the real Notepad dialog. This is a policy
    check; it never opens, reads, creates, or writes the selected file.
    """
    if not isinstance(value, str) or not value.strip() or len(value) > 1024 or "\x00" in value:
        return False, None, False, "file path is empty, malformed, or too long"
    raw = value.strip()
    low = raw.lower()
    if raw.startswith(("\\\\", "//")) or low.startswith(("\\\\?\\", "\\\\.\\")):
        return False, None, False, "UNC and Windows device/network paths are blocked"
    if any(part == ".." for part in re.split(r"[\\/]", raw)):
        return False, None, False, "path traversal is blocked"
    if any(token in raw for token in ("|", ">", "<", "\r", "\n", "`", "$(", "&&")):
        return False, None, False, "command-like or malformed path syntax is blocked"
    if not ntpath.isabs(raw) or not re.match(r"^[a-zA-Z]:\\", raw):
        return False, None, False, "enter a full local drive path; relative paths are not accepted"
    if ntpath.splitext(raw)[1].lower() != ".txt":
        return False, None, False, "restricted Notepad workflows accept only the .txt extension"
    profile = user_profile or os.environ.get("USERPROFILE", "")
    if not profile:
        return False, None, False, "the current user profile path is unavailable"
    resolved_profile = ntpath.normcase(ntpath.normpath(realpath_fn(profile)))
    resolved = ntpath.normcase(ntpath.normpath(realpath_fn(raw)))
    try:
        if ntpath.commonpath((resolved_profile, resolved)) != resolved_profile:
            return False, None, False, "the destination must remain inside the current user's local profile"
        components = ntpath.relpath(resolved, resolved_profile).split("\\")
    except ValueError:
        return False, None, False, "the destination is on a different drive"
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}
    for component in components:
        if (not component or component != component.rstrip(" .") or
                any(char in component for char in '<>"|?*:') or
                component.split(".", 1)[0].upper() in reserved):
            return False, None, False, "Windows device names and malformed filename components are blocked"
    forbidden_roots = [ntpath.join(resolved_profile, "appdata"), ntpath.join(resolved_profile, "onedrive")]
    windows = ntpath.normcase(ntpath.normpath(os.environ.get("WINDIR", r"C:\Windows")))
    program_files = ntpath.normcase(ntpath.normpath(os.environ.get("ProgramFiles", r"C:\Program Files")))
    for root in forbidden_roots + [windows, program_files]:
        try:
            if ntpath.commonpath((root, resolved)) == root:
                return False, None, False, "Windows and application/system directories are protected"
        except ValueError:
            continue
    parent = ntpath.dirname(resolved)
    if not isdir_fn(parent):
        return False, None, False, "the selected destination folder does not exist"
    exists = bool(exists_fn(resolved))
    if operation == "open" and not exists:
        return False, None, False, "the selected Open target does not exist"
    if operation not in {"open", "save", "save_as"}:
        return False, None, False, "unknown Notepad file workflow"
    return True, resolved, exists, "validated local .txt path"


def record_success(request: dict, *, execution_ok: bool) -> None:
    """Advance the per-session Notepad workflow only after the real executor succeeded."""
    if not execution_ok or not isinstance(request, dict):
        return
    session_id = str(request.get("session_id") or "")
    lease = _lease(session_id)
    if lease is None:
        return
    action = str(request.get("action_type") or "").lower()
    params = request.get("parameters") if isinstance(request.get("parameters"), dict) else {}
    context = request.get("execution_context") if isinstance(request.get("execution_context"), dict) else {}
    window = context.get("window") if isinstance(context.get("window"), dict) else {}
    target = context.get("target_element") if isinstance(context.get("target_element"), dict) else {}
    keys = tuple(sorted(str(k).lower() for k in (params.get("keys") or [])))
    with _lock:
        current = _leases.get(session_id)
        if current is not lease:
            return
        if action == "press":
            if keys == ("ctrl", "o"):
                current.dialog_mode = "open"
                current.pending_path = None
                current.dialog_filename_focused = False
            elif keys == ("ctrl", "s", "shift"):
                current.dialog_mode = "save_as"
                current.pending_path = None
                current.dialog_filename_focused = False
            elif keys == ("ctrl", "s"):
                if current.document_is_new:
                    current.dialog_mode = "save"
                    current.dialog_filename_focused = False
                else:
                    current.audit_events.append({"operation": "save", "path": current.document_path,
                                                 "existing": True})
            elif keys == ("ctrl", "n"):
                current.document_is_new = True
                current.document_path = None
            elif current.dialog_mode in {"open", "save", "save_as"} and keys == ("ctrl", "a"):
                current.dialog_filename_focused = True
            elif current.dialog_mode in {"open", "save", "save_as"} and "enter" in keys:
                if current.pending_path:
                    current.document_path = current.pending_path
                    current.document_is_new = False
                    current.audit_events.append({"operation": current.dialog_mode, "path": current.pending_path,
                                                 "existing": current.pending_path_exists})
                if current.pending_path_exists and current.dialog_mode in {"save", "save_as"}:
                    current.dialog_mode = "overwrite"
                else:
                    current.dialog_mode = None
                current.pending_path = None
            elif current.dialog_mode == "overwrite" and keys == ("enter",):
                current.document_is_new = False
                current.audit_events.append({"operation": "overwrite_confirmed", "path": current.document_path,
                                             "existing": True})
                current.dialog_mode = None
                current.pending_path_exists = False
                current.dialog_filename_focused = False
        elif action == "type" and current.dialog_mode in {"open", "save", "save_as"} and is_filename_control(target):
            path_op = "open" if current.dialog_mode == "open" else current.dialog_mode
            ok, path, exists, _ = validate_user_txt_path(str(params.get("text") or ""), operation=path_op)
            if ok:
                current.pending_path, current.pending_path_exists = path, exists
        elif action in {"click", "double_click"} and current.dialog_mode in {"open", "save", "save_as", "overwrite"}:
            label = str(target.get("text") or target.get("description") or "").strip().lower()
            if is_filename_control(target):
                current.dialog_filename_focused = True
            if current.dialog_mode in {"open", "save", "save_as"} and label in {"open", "save"} and current.pending_path:
                current.document_path = current.pending_path
                current.document_is_new = False
                current.audit_events.append({"operation": current.dialog_mode, "path": current.pending_path,
                                             "existing": current.pending_path_exists})
                if current.pending_path_exists and current.dialog_mode in {"save", "save_as"}:
                    current.dialog_mode = "overwrite"
                else:
                    current.dialog_mode = None
            elif current.dialog_mode == "overwrite" and label in {"yes", "replace", "overwrite"}:
                current.document_is_new = False
                current.audit_events.append({"operation": "overwrite_confirmed", "path": current.document_path,
                                             "existing": True})
                current.dialog_mode = None
                current.pending_path_exists = False
                current.dialog_filename_focused = False
        elif action in {"click", "double_click"} and current.dialog_mode is None:
            label = str(target.get("text") or target.get("description") or "").strip().lower()
            if label in {"open", "open...", "open file"}:
                current.dialog_mode = "open"
            elif label in {"save as", "save as..."}:
                current.dialog_mode = "save_as"
            elif label in {"save", "save..."}:
                current.dialog_mode = "save"
        current.last_seen = time.monotonic()


def lease_snapshot(session_id: str) -> dict | None:
    lease = _lease(session_id)
    if lease is None:
        return None
    return {"hwnd": lease.hwnd, "pid": lease.pid, "process": lease.process,
            "document_is_new": lease.document_is_new, "document_path": lease.document_path,
            "dialog_mode": lease.dialog_mode, "pending_path": lease.pending_path,
            "dialog_filename_focused": lease.dialog_filename_focused,
            "pending_path_exists": lease.pending_path_exists,
            "audit_events": [dict(event) for event in lease.audit_events]}
