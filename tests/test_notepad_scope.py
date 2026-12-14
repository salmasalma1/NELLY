"""Pure and fake-HWND tests for the restricted Notepad authorization scope."""
from execution import notepad_scope as scope


def identity(hwnd=11, pid=101, *, process="notepad.exe", root=11, root_pid=101,
             executable=r"C:\Windows\System32\notepad.exe"):
    return {"hwnd": hwnd, "pid": pid, "process": process, "executable": executable,
            "process_created": 123.0, "root_owner_hwnd": root, "root_owner_pid": root_pid,
            "visible": True}


def test_only_bound_notepad_and_its_owned_dialog(monkeypatch):
    scope.revoke_all()
    monkeypatch.setattr(scope, "_foreground_hwnd", lambda: 11)
    monkeypatch.setattr(scope, "_native_identity", lambda hwnd: identity(hwnd) if hwnd == 11 else None)
    assert scope.bind_foreground("session-a", newly_launched=True)[0]
    assert scope.verify_window("session-a", {"hwnd": 11, "pid": 101})[0]
    assert not scope.bind_foreground("session-b", newly_launched=False)[0]

    def owned(hwnd):
        return identity(hwnd, 202, process="explorer.exe", root=11, root_pid=101,
                        executable=r"C:\Windows\explorer.exe")
    monkeypatch.setattr(scope, "_foreground_hwnd", lambda: 22)
    monkeypatch.setattr(scope, "_native_identity", lambda hwnd: identity() if hwnd == 11 else owned(hwnd))
    assert scope.verify_window("session-a", {"hwnd": 22, "pid": 202,
                                              "root_owner_hwnd": 11, "root_owner_pid": 101})[2] == "owned_dialog"
    assert not scope.verify_window("session-a", {"hwnd": 33, "pid": 202,
                                                   "root_owner_hwnd": 44, "root_owner_pid": 303})[0]
    assert not scope.verify_window("session-b", {"hwnd": 11, "pid": 101})[0]
    scope.revoke_all()


def test_notepad_identity_keys_and_file_path_policy(monkeypatch):
    assert scope.trusted_notepad_identity(identity())
    assert not scope.trusted_notepad_identity(identity(process="explorer.exe"))
    assert scope.allowed_notepad_keys(["ctrl", "shift", "s"])
    assert scope.allowed_notepad_keys(["ctrl", "o"])
    assert not scope.allowed_notepad_keys(["win", "r"])
    assert not scope.allowed_notepad_keys(["alt", "f4"])

    kwargs = {"user_profile": r"C:\Users\Tester", "realpath_fn": lambda p: p,
              "isdir_fn": lambda p: p.lower() == r"c:\users\tester\documents",
              "exists_fn": lambda p: p.lower() == r"c:\users\tester\documents\old.txt"}
    ok, path, exists, _ = scope.validate_user_txt_path(
        r"C:\Users\Tester\Documents\new.txt", operation="save_as", **kwargs)
    assert ok and path.lower().endswith("new.txt") and not exists
    assert scope.validate_user_txt_path(r"C:\Users\Tester\Documents\old.txt", operation="save", **kwargs)[2]
    for bad in (r"\\server\share\bad.txt", r"C:\Windows\system32\bad.txt",
                r"C:\Users\Tester\Documents\..\bad.txt", r"relative.txt",
                r"C:\Users\Tester\Documents\bad.ps1", r"C:\Users\Tester\Documents\NUL.txt",
                r"C:\Users\Tester\Documents\bad?.txt"):
        assert not scope.validate_user_txt_path(bad, operation="save_as", **kwargs)[0], bad


def test_ui_element_must_be_grounded_and_bound():
    window = {"hwnd": 11, "pid": 101}
    good = {"native_hwnd": 11, "native_process_id": 101, "bbox_norm": [0.1, 0.1, 0.2, 0.2]}
    assert scope.validate_target_element(window, good)[0]
    assert not scope.validate_target_element(window, {**good, "native_process_id": 999})[0]
    assert not scope.validate_target_element(window, {"native_hwnd": 11})[0]


def test_gate_allows_only_proven_notepad_edits_and_asks_before_overwrite(monkeypatch):
    from graph import safety_port as safety
    monkeypatch.setenv("NELLY_DRY_RUN", "0")
    monkeypatch.setenv("NELLY_LIVE_INPUT", "1")
    monkeypatch.setenv("NELLY_ALLOW_MOCK_LIVE", "1")
    monkeypatch.setenv("NELLY_MOCK_LIVE_PROFILE", "restricted_mock_live")
    monkeypatch.delenv("NELLY_SAFETY_MODULE", raising=False)
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (True, "verified", "document"))
    monkeypatch.setattr(scope, "lease_snapshot", lambda *_a: {"document_is_new": True, "dialog_mode": None})
    safety.reset()
    gate = safety.get_safety()
    base = {"action_id": "a", "task_id": "t", "session_id": "s", "task_goal": "type a test sentence in Notepad",
            "application": "Notepad", "target_element_id": "e1", "parameters": {},
            "execution_context": {"window": {"hwnd": 11, "pid": 101},
                                  "target_element": {"native_hwnd": 11, "native_process_id": 101,
                                                     "bbox_norm": [0.1, 0.1, 0.2, 0.2]}}}
    assert gate.check({**base, "action_type": "type", "parameters": {"text": "hello"}})["decision"] == safety.APPROVED
    assert gate.check({**base, "action_type": "press", "parameters": {"keys": ["ctrl", "s"]}})["decision"] == safety.BLOCKED
    assert gate.check({**base, "application": "Chrome", "action_type": "type"})["decision"] == safety.BLOCKED
    assert gate.check({**base, "action_type": "run_shell", "target_element_id": None})["decision"] == safety.BLOCKED

    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (False, "stale HWND", None))
    assert gate.check({**base, "action_type": "type"})["decision"] == safety.BLOCKED
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (True, "verified", "owned_dialog"))
    dialog_state = {"document_is_new": False, "dialog_mode": "save_as", "pending_path_exists": True,
                    "pending_path": r"C:\Users\Tester\Documents\x.txt"}
    monkeypatch.setattr(scope, "lease_snapshot", lambda *_a: dialog_state)
    monkeypatch.setattr(scope, "validate_user_txt_path", lambda *_a, **_k: (True, r"C:\Users\Tester\Documents\x.txt", True, "ok"))
    filename = {**base, "task_goal": "save as a Notepad document", "action_type": "type", "parameters": {"text": r"C:\Users\Tester\Documents\x.txt"},
                "execution_context": {"window": {"hwnd": 22, "pid": 202, "root_owner_hwnd": 11,
                                                       "root_owner_pid": 101},
                                      "target_element": {"native_hwnd": 22, "native_process_id": 202,
                                                         "bbox_norm": [0.1, 0.1, 0.2, 0.2],
                                                         "control_type": "Edit", "automation_id": "FileNameControl"}}}
    assert gate.check(filename)["decision"] == safety.APPROVED
    save_button = {**base, "task_goal": "save as a Notepad document", "action_type": "click", "parameters": {},
                 "execution_context": {"window": filename["execution_context"]["window"],
                                       "target_element": {**filename["execution_context"]["target_element"],
                                                          "text": "Save"}}}
    assert gate.check(save_button)["decision"] == safety.APPROVED
    dialog_state["dialog_mode"] = "overwrite"  # Save exposed the native overwrite prompt; no file was overwritten yet.
    overwrite = {**save_button, "execution_context": {"window": save_button["execution_context"]["window"],
                                                       "target_element": {**save_button["execution_context"]["target_element"],
                                                                              "text": "Yes", "automation_id": "ReplaceButton"}}}
    asked = gate.check(overwrite)
    assert asked["decision"] == safety.NEEDS_USER_APPROVAL and asked["always_ask"], asked
    folder_click = {**save_button, "target_element_id": "e2",
                    "execution_context": {"window": save_button["execution_context"]["window"],
                                          "target_element": {**save_button["execution_context"]["target_element"],
                                                             "text": "Documents", "automation_id": "FolderItem"}}}
    assert gate.check(folder_click)["decision"] == safety.BLOCKED
    tab_in_dialog = {**filename, "action_type": "press", "target_element_id": None,
                     "parameters": {"keys": ["tab"]}}
    assert gate.check(tab_in_dialog)["decision"] == safety.BLOCKED
    safety.reset()


def test_existing_document_edits_and_delete_in_dialog_require_block_or_approval(monkeypatch):
    from graph import safety_port as safety
    monkeypatch.setenv("NELLY_DRY_RUN", "0")
    monkeypatch.setenv("NELLY_LIVE_INPUT", "1")
    monkeypatch.setenv("NELLY_ALLOW_MOCK_LIVE", "1")
    monkeypatch.setenv("NELLY_MOCK_LIVE_PROFILE", "restricted_mock_live")
    monkeypatch.delenv("NELLY_SAFETY_MODULE", raising=False)
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (True, "verified", "document"))
    monkeypatch.setattr(scope, "lease_snapshot", lambda *_a: {"document_is_new": False, "dialog_mode": None})
    safety.reset()
    gate = safety.get_safety()
    req = {"action_id": "edit", "task_id": "t", "session_id": "s", "task_goal": "edit and replace text in Notepad",
           "application": "Notepad", "action_type": "type", "target_element_id": "e1",
           "parameters": {"text": "replacement"},
           "execution_context": {"window": {"hwnd": 11, "pid": 101},
                                 "target_element": {"native_hwnd": 11, "native_process_id": 101,
                                                    "bbox_norm": [0.1, 0.1, 0.2, 0.2]}}}
    assert gate.check(req)["decision"] == safety.NEEDS_USER_APPROVAL
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (True, "verified", "owned_dialog"))
    monkeypatch.setattr(scope, "lease_snapshot", lambda *_a: {"document_is_new": False, "dialog_mode": "open"})
    delete_dialog = {**req, "action_type": "press", "target_element_id": None,
                     "parameters": {"keys": ["delete"]}}
    assert gate.check(delete_dialog)["decision"] == safety.BLOCKED
    safety.reset()


def test_real_executor_never_redirects_after_foreground_changes(monkeypatch):
    import threading
    from contracts import ToolCall
    from execution.desktop.executor_desktop import DesktopExecutor
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (True, "verified", "document"))

    class Windows:
        def foreground(self):
            return {"hwnd": 99, "process": "notepad.exe"}  # sibling/different HWND than the observed target
        def windows_of(self, _processes):
            return [11]
        def activate(self, _hwnd):
            raise AssertionError("restricted executor must reject, not refocus")
        def launch(self, *_a, **_k):
            raise AssertionError("unexpected launch")

    class Inputs:
        calls = []
        def release_all(self): pass
        def release_modifiers(self): pass
        def hotkey(self, keys): self.calls.append(keys)

    inputs = Inputs()
    executor = DesktopExecutor(windows=Windows(), inputs=inputs, fake_backends_live=True)
    call = ToolCall(call_id="a", tool="press_keys",
                    args={"keys": ["ctrl", "s"], "_nelly_restricted_mock_live": True},
                    target_element_id=None)
    result = executor.execute(call, observation={"screenshot_id": "s1", "window": {"hwnd": 11, "process": "notepad.exe"}},
                              stop=threading.Event(), app="Notepad")
    assert result.status == "blocked" and "wrong_window" in (result.error or "")
    assert inputs.calls == []


def test_notepad_dialog_workflow_tracks_paths_without_touching_files(monkeypatch):
    scope.revoke_all()
    lease = scope.NotepadLease("session-flow", 11, 101, "notepad.exe",
                               r"C:\Windows\System32\notepad.exe", 123.0, True)
    scope._leases["session-flow"] = lease
    monkeypatch.setattr(scope, "_native_identity", lambda _hwnd: identity())
    monkeypatch.setattr(scope, "_foreground_hwnd", lambda: 11)
    monkeypatch.setattr(scope, "validate_user_txt_path",
                        lambda value, **_kwargs: (True, value, value.endswith("old.txt"), "test path"))
    def request(action, params, target=None):
        return {"session_id": "session-flow", "action_type": action, "parameters": params,
                "execution_context": {"window": {"hwnd": 11, "pid": 101},
                                      "target_element": target or {}}}
    scope.record_success(request("press", {"keys": ["ctrl", "shift", "s"]}), execution_ok=True)
    assert scope.lease_snapshot("session-flow")["dialog_mode"] == "save_as"
    filename = {"automation_id": "FileNameControl", "control_type": "Edit"}
    scope.record_success(request("type", {"text": r"C:\Users\Tester\Documents\new.txt"}, filename), execution_ok=True)
    scope.record_success(request("press", {"keys": ["enter"]}), execution_ok=True)
    snapshot = scope.lease_snapshot("session-flow")
    assert snapshot["document_path"].endswith("new.txt")
    assert snapshot["audit_events"][-1] == {"operation": "save_as", "path": r"C:\Users\Tester\Documents\new.txt",
                                            "existing": False}

    scope.record_success(request("press", {"keys": ["ctrl", "shift", "s"]}), execution_ok=True)
    scope.record_success(request("type", {"text": r"C:\Users\Tester\Documents\old.txt"}, filename), execution_ok=True)
    scope.record_success(request("click", {}, {"text": "Save"}), execution_ok=True)
    assert scope.lease_snapshot("session-flow")["dialog_mode"] == "overwrite"
    scope.record_success(request("click", {}, {"text": "Yes"}), execution_ok=True)
    assert scope.lease_snapshot("session-flow")["audit_events"][-1]["operation"] == "overwrite_confirmed"
    lease.dialog_mode = "overwrite"
    scope.record_success(request("press", {"keys": ["enter"]}), execution_ok=True)
    assert scope.lease_snapshot("session-flow")["dialog_mode"] is None
    assert scope.lease_snapshot("session-flow")["audit_events"][-1]["operation"] == "overwrite_confirmed"
    scope.revoke_all()


def test_bridge_checks_scope_before_calling_the_desktop_executor(monkeypatch):
    from execution import executor_bridge as bridge
    monkeypatch.setenv("NELLY_MOCK_LIVE_PROFILE", "restricted_mock_live")
    monkeypatch.setenv("NELLY_DRY_RUN", "1")
    monkeypatch.setenv("NELLY_LIVE_INPUT", "0")
    monkeypatch.setattr(bridge, "available", lambda: True)
    monkeypatch.setattr(bridge, "_observation", lambda _request: ({"screenshot_id": "s1", "elements": []}, None))
    monkeypatch.setattr(scope, "verify_window", lambda *_a, **_k: (False, "unowned HWND", None))
    monkeypatch.setattr(bridge, "_executor", lambda _dry: (_ for _ in ()).throw(AssertionError("executor must not run")))
    req = {"action_id": "a", "task_id": "t", "session_id": "s", "action_type": "press",
           "application": "Notepad", "parameters": {"keys": ["ctrl", "s"]},
           "observation_id": "s1", "execution_context": {"window": {"hwnd": 99, "pid": 999}}}
    result = bridge.execute(req)
    assert result["status"] == "blocked" and result["reject_code"] == "notepad_scope"
