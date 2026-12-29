"""Shared fixtures. Every test runs offline against a throwaway SQLite file."""

import socket
import sqlite3

import pytest

from config.db import init_db
from models import rl_agent


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Block network access, and keep the RL agent off disk and deterministic."""
    def no_network(*args, **kwargs):
        raise RuntimeError("tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(rl_agent, "QTABLE_PATH", tmp_path / "rl_qtable.json")
    # No random exploration: an untrained agent always picks action 2 (x0.5).
    monkeypatch.setattr(rl_agent, "EPSILON_START", 0.0)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_db(path)
    return path


@pytest.fixture
def run(db):
    """Run one SQL statement against the temporary database."""
    def _run(sql, params=()):
        conn = sqlite3.connect(str(db))
        try:
            rows = conn.execute(sql, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()
    return _run
