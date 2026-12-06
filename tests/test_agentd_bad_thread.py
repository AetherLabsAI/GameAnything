"""One project's broken chat file must not stop agentd for every project (2026-12 audit): a thread.jsonl line without an `id` (or a line
that is JSON but not an object) raised KeyError in the scan, which only caught OSError / ValueError, so the whole scan stopped: no project
got a run and the heartbeat went stale (the page said agentd was not running)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from gameanything import agentd, projects
from gameanything.conversation import Thread


class Spawner:
    def __init__(self): self.calls = []; self.procs = []

    def __call__(self, cmd, cwd, env, log):
        p = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
        self.calls.append({"cwd": Path(cwd)}); self.procs.append(p); return p

    def stop_all(self):
        for p in self.procs:
            if p.poll() is None: p.kill(); p.wait(10)


@pytest.fixture
def spawner():
    s = Spawner(); yield s; s.stop_all()


def new_project(title):
    e = projects.create(title, "feature", game="overcooked2"); T = Thread(Path(e["path"]))
    T.append({"from": "agent", "type": "text", "text": "hi", "source": "terminal"}); return e, T


def spoil(T, *lines):
    with open(T.log, "a", encoding="utf-8") as f:
        for x in lines: f.write(json.dumps(x, ensure_ascii=False) + "\n")


def started(spawner, T): return any(c["cwd"] in (T.root, T.root.resolve()) for c in spawner.calls)


def test_a_thread_line_without_id_is_skipped_and_reading_goes_on():
    _, T = new_project("坏行")
    spoil(T, {"from": "user", "type": "text", "text": "没有 id", "source": "ui"}, 5, ["x"], {"id": "e_x", "type": "text", "text": "缺 from"})
    u = T.user_text("后面的话")
    evs = T.events()
    assert all(isinstance(e, dict) and e.get("id") for e in evs)
    assert [e["id"] for e in T.unread()] == [u["id"]]
    lines, mine = T.read()
    assert [e["id"] for e in mine] == [u["id"]] and T.unread() == []
    assert T.events(after=u["id"]) == []


def test_one_broken_project_does_not_stop_the_others(spawner, monkeypatch):
    _, A = new_project("甲"); _, B = new_project("乙")
    spoil(A, {"from": "user", "type": "text", "text": "没有 id", "source": "ui"})
    A.user_text("甲的话"); B.user_text("乙的话")
    D = agentd.Agentd(claude="/bin/false", spawn=spawner, clock=__import__("time").time, quiet=True)
    D.tick()
    assert started(spawner, B), "the healthy project gets its run"
    assert started(spawner, A), "the broken line is skipped: her later words are still answered"


def test_an_unexpected_error_in_one_project_is_logged_and_the_scan_goes_on(spawner, monkeypatch):
    ea, A = new_project("甲"); _, B = new_project("乙")
    A.user_text("甲的话"); B.user_text("乙的话")
    D = agentd.Agentd(claude="/bin/false", spawn=spawner, clock=__import__("time").time, quiet=True)
    real, logged = D._refs, []
    def boom(T):
        if T.root == A.root: raise KeyError("id")
        return real(T)
    monkeypatch.setattr(D, "_refs", boom); monkeypatch.setattr(D, "log", logged.append)
    real_start = D.start
    def start(e, T, *a):
        if T.root == B.root: raise TypeError("bad")
        return real_start(e, T, *a)
    monkeypatch.setattr(D, "start", start)
    _, C = new_project("丙"); C.user_text("丙的话")
    rows = D.tick()
    assert any(ea["id"] in m and "KeyError" in m for m in logged)
    assert any("TypeError" in m for m in logged)
    assert started(spawner, C), "a project after the broken ones still gets its run"
    assert agentd.heartbeat_path().exists(), "the heartbeat is written: the page does not say agentd is down"
    assert {r[0]["id"] for r in rows} >= {projects.load()[-1]["id"]}
