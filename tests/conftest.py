import sqlite3

import pytest


@pytest.fixture
def shop(tmp_path):
    """A small throwaway database: 3 customers and 1,200 orders."""
    path = tmp_path / "shop.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE customer (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customer(id), total REAL
        );
        INSERT INTO customer VALUES (1, 'Ana'), (2, 'Bo'), (3, 'Cy');
        """
    )
    conn.executemany("INSERT INTO orders VALUES (?, ?, ?)", [(i, i % 3 + 1, i * 1.5) for i in range(1200)])
    conn.commit()
    conn.close()
    return str(path)


class FakeProvider:
    """Plays back scripted model turns and records what it was told."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.system = None
        self.tool_results = []
        self.user_messages = []

    def start(self, system, user):
        self.system = system
        self.user_messages.append(user)

    def chat(self, tools):
        self.tools = [t["name"] for t in tools]
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return {"text": "", "tool_calls": [], "truncated": False, **turn}

    def add_tool_result(self, call, content):
        self.tool_results.append(content)

    def add_user_message(self, text):
        self.user_messages.append(text)


def query(sql, name="run_query"):
    return {"id": "x", "name": name, "arguments": {"sql": sql}}


@pytest.fixture
def scripted(monkeypatch):
    """scripted([turn, ...]) makes the agent use a fake model that replies with those turns."""
    import agent

    def install(turns):
        provider = FakeProvider(turns)
        monkeypatch.setattr(agent, "make_provider", lambda model, should_stop: provider)
        return provider

    return install
