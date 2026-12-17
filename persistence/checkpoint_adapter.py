
"""
Checkpoint API adapter.

The local schema-v2 database is the default backend.
The public checkpoint API remains unchanged.
"""

import os

from persistence import db_shim


def backend_name():
    return "shim"


def init_db(path=None):
    return db_shim.init_db(path)


def save_checkpoint(state, path=None):
    return db_shim.save_checkpoint(state, path)


def load_checkpoint(checkpoint_id, path=None):
    return db_shim.load_checkpoint(checkpoint_id, path)


def get_last_checkpoint(session_id, path=None):
    return db_shim.get_last_checkpoint(session_id, path)


def list_checkpoints(session_id, path=None):
    return db_shim.list_checkpoints(session_id, path)


def db_file(path=None):
    return init_db(path)
