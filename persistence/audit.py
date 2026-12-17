
"""
Checkpoint/audit seam.

The local schema-v2 database is the default backend.

Backend selection:
    NELLY_DB_BACKEND=shim   -> local schema-v2 database (default)
    NELLY_DB_BACKEND=store  -> checkpoint adapter

Checkpoint persistence is best-effort. Action intent persistence remains
fail-closed in the execution router.
"""

import os

from persistence.redact import redact


_backend = None
_backend_name = None
_warned = set()


def _load():
    """Load the configured checkpoint backend once."""
    global _backend, _backend_name

    if _backend is not None:
        return _backend

    backend_choice = os.getenv(
        "NELLY_DB_BACKEND", "shim"
    ).strip().lower()

    if backend_choice in {"store", "adapter", "module"}:
        from persistence import checkpoint_adapter

        _backend = checkpoint_adapter
        _backend_name = "persistence.checkpoint_adapter"

    elif backend_choice in {"shim", "local", ""}:
        from persistence import db_shim

        _backend = db_shim
        _backend_name = "persistence.db_shim"

    else:
        raise ValueError(
            f"Unsupported NELLY_DB_BACKEND: {backend_choice}"
        )

    return _backend


def backend_name():
    """Return the active checkpoint backend name."""
    _load()
    return _backend_name


def db_path():
    """Return the canonical application DB path, or None when disabled."""
    from persistence.action_store import (
        database_path,
        persistence_enabled,
    )

    if not persistence_enabled():
        return None

    return database_path()


def enabled():
    """Whether application persistence is enabled."""
    return db_path() is not None


def init_db():
    """Initialize the configured checkpoint database."""
    path = db_path()

    if path is None:
        return None

    backend = _load()
    return backend.init_db(path)


def _warn_once(key, message):
    if key in _warned:
        return

    _warned.add(key)
    print(message)


def record(state):
    """
    Persist a redacted checkpoint.

    Checkpoint failures are logged but never interrupt graph execution.
    Action intent persistence remains fail-closed in the execution router.
    """
    path = db_path()

    if path is None:
        return None

    try:
        if not isinstance(state, dict):
            raise TypeError("record() expects a dictionary state")

        backend = _load()

        # Redact before the state reaches the database backend.
        safe_state = redact(state)

        backend.init_db(path)

        checkpoint_id = backend.save_checkpoint(
            safe_state,
            path=path,
        )

        _warn_once(
            "database_path",
            f"[checkpoint] rows are being written to: {path}",
        )

        return checkpoint_id

    except Exception as exc:
        key = f"{type(exc).__name__}:{exc}"

        _warn_once(
            key,
            (
                f"[audit] checkpoint NOT saved "
                f"({_backend_name or 'uninitialized backend'}): {key}"
            ),
        )

        return None


def resume(session_id):
    """Load the latest checkpoint for a session."""
    path = db_path()

    if path is None:
        return None

    try:
        backend = _load()
        return backend.get_last_checkpoint(
            session_id,
            path=path,
        )

    except Exception as exc:
        key = f"resume:{type(exc).__name__}:{exc}"

        _warn_once(
            key,
            f"[audit] checkpoint resume failed: {key}",
        )

        return None


def stats():
    """Return application database statistics."""
    path = db_path()

    if path is None:
        return {}

    try:
        from persistence import db_shim
        return db_shim.stats(path)

    except Exception as exc:
        key = f"stats:{type(exc).__name__}:{exc}"

        _warn_once(
            key,
            f"[audit] database stats unavailable: {key}",
        )

        return {}
