"""The orchestrator shim for the desktop executor's `apps` table: which applications the executor may launch and which processes
belong to each one.

Keep it small on purpose. An application that is not listed here is refused for input (unknown_app):
the executor never types into a window it cannot tie to a named, known application.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------------------------------------------
# PROTECTED PROCESSES: the executor refuses to click, type or press keys while one of these is in front.
# Edit this set to add or remove programs (process names, lower case).
PROTECTED_PROCESSES = frozenset({
    "windowsterminal.exe", "wt.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe",
    "cmd.exe", "conhost.exe", "code.exe", "claude.exe", "keepass.exe", "keepassxc.exe",
    "1password.exe", "bitwarden.exe", "lastpass.exe", "python.exe", "pythonw.exe",
    "bash.exe", "wsl.exe",
})
# ---------------------------------------------------------------------------------------------------------------

# What open_app may start: the three programs below by executable name, plus every app of the shared catalog
# (knowledge/apps.py) through processes_for() / catalog_launch() below.
LAUNCH = {
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "calculator": "calc.exe",
}
LAUNCH_ARGS: dict[str, str] = {}

# Process names of each application's windows (lower case).
# Note: on Windows 10 the Calculator window belongs to applicationframehost.exe (shared by every Store app),
# which is deliberately NOT listed, so input to Calculator is refused there as wrong_window.
PROCESSES = {
    "notepad": frozenset({"notepad.exe"}),
    "explorer": frozenset({"explorer.exe"}),
    "calculator": frozenset({"calculatorapp.exe", "calculator.exe"}),
}

# Names the planner or the schema may use -> key above.
_ALIASES = {
    "notepad": "notepad", "notepad.exe": "notepad", "windows notepad": "notepad",
    "explorer": "explorer", "explorer.exe": "explorer", "file explorer": "explorer",
    "windows explorer": "explorer", "calculator": "calculator", "calc": "calculator",
    "calc.exe": "calculator",
}


def app_key(name: str | None) -> str | None:
    """The table key for an application name, or None when it is not a known application.
    The three local apps first, then the shared catalog (knowledge/apps.py)."""
    if not name:
        return None
    n = str(name).strip().lower()
    if n.endswith(".exe"):
        n = n[:-4]
    if n in _ALIASES:
        return _ALIASES[n]
    try:
        from knowledge.apps import app_key as _catalog_key
        return _catalog_key(name)
    except Exception:  # noqa: BLE001
        return None


def processes_for(app: str | None) -> frozenset[str]:
    """Process names of the application's windows; empty when the application is unknown or not given."""
    key = app_key(app)
    if not key:
        return frozenset()
    if key in PROCESSES:
        return PROCESSES[key]
    try:
        from knowledge.apps import processes as _catalog_processes
        return _catalog_processes(key)
    except Exception:  # noqa: BLE001
        return frozenset()
