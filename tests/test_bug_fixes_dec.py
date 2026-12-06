"""Five bugs found in the 2026-12 audit, each with the case that showed it:
1. a refusing option on a plan card (「不同意，我想改」) counted as her approval, and an approval emptied her per-item plan choices;
2. `gameanything chat read` stopped for good on a half-written people.yaml / board.yaml, a bad context item or an answers.md not in UTF-8;
3. a privacy ledger an agent wrote as a bare list lost every later perceive entry;
4. a builder that ended without delivering was "done" when the milestone had been delivered by an earlier build (tests/test_builds.py);
5. one unreadable file stopped the whole ingest and nothing was saved."""
import os
import time
from pathlib import Path

import yaml

from gameanything import builds, flow, layout
from gameanything.conversation import Thread, now


def options(title, key="k"): return {"kind": "options", "items": [{"key": key, "title": title}]}


# ---------------------------------------------------------------- 1
def test_a_negated_option_is_not_an_approval():
    for t in ("不同意，我想改", "先不按这个做", "还不可以开工", "别按这个做", "我没有同意", "还没确认方案"):
        assert not flow.approves(options(t), {"picked": ["k"]}), t
    for t in ("按这个做", "同意", "没问题", "就这样", "可以开工", "不改了，就这样", "差不多就这样", "不用改，按这个做"):
        assert flow.approves(options(t), {"picked": ["k"]}), t
    assert flow.approves(options("x", key="ok"), {"picked": ["ok"]})


def test_an_approval_on_a_card_keeps_her_plan_page_choices(tmp_path):
    root = tmp_path / "p"; (root / "feedback").mkdir(parents=True); (root / "4_design").mkdir(); (root / "conversation").mkdir()
    (root / "4_design" / "world_plan.yaml").write_text(yaml.safe_dump({"world_plan": {"milestones": {"m1": {"status": "next"}}}}), encoding="utf-8")
    draft = {"milestone": "m1", "state": "draft", "items": {"3": {"title": "教堂", "choice": "change", "note": "教堂要更大"}}, "persistence": "stay", "note": "整体不错"}
    f = root / "feedback" / "plan_review.yaml"; f.write_text(yaml.safe_dump(draft, allow_unicode=True), encoding="utf-8")
    ev = {"id": "e1", "card": {"kind": "options", "key": "plan-m1", "title": "方案",
                               "items": [{"key": "a", "title": "不同意，我想改"}, {"key": "b", "title": "按这个做"}]}}
    assert flow.record_answer(root, ev, {"picked": ["a"]}) is False
    assert yaml.safe_load(f.read_text(encoding="utf-8")) == draft
    assert flow.record_answer(root, ev, {"picked": ["b"]}) is True
    rv = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert rv["state"] == "confirmed" and rv["items"] == draft["items"] and rv["note"] == "整体不错" and rv["persistence"] == "stay"
    # a review of another milestone is not carried over
    f.write_text(yaml.safe_dump({**draft, "milestone": "m0"}, allow_unicode=True), encoding="utf-8")
    assert flow.record_answer(root, ev, {"picked": ["b"]}) is True
    rv = yaml.safe_load(f.read_text(encoding="utf-8")); assert rv["milestone"] == "m1" and rv["items"] == {} and rv["note"] == ""


# ---------------------------------------------------------------- 2
def thread(tmp_path, name="p"):
    r = tmp_path / name
    for d in ("conversation", "3_remember", "feedback"): (r / d).mkdir(parents=True)
    return r, Thread(r)


def test_chat_read_survives_half_written_agent_files_and_a_bad_context_item(tmp_path):
    r, T = thread(tmp_path)
    (r / "3_remember" / "people.yaml").write_text("people:\n", encoding="utf-8")
    (r / "3_remember" / "board.yaml").write_text("experience_board:\n  moments:\n  - title: 没有 id\n  - id: a\n    title: 开场\n", encoding="utf-8")
    T.append({"from": "user", "type": "text", "text": "你好", "source": "ui",
              "context": [{"kind": "video", "m": "m1", "t": "abc"}, {"kind": "moment", "id": "a"}, {"kind": "person", "id": "p1"}]})
    lines, mine = T.read()
    assert len(lines) == 1 and "你好" in lines[0] and "开场" in lines[0] and "0:00" in lines[0]
    assert (T.dir / ".agent_cursor").read_text(encoding="utf-8") == mine[-1]["id"] and T.read() == ([], [])
    for text in ("experience_board:\n", "- a\n- b\n", "experience_board: [1, 2]\n"):
        (r / "3_remember" / "board.yaml").write_text(text, encoding="utf-8"); (r / "3_remember" / "people.yaml").write_text(text, encoding="utf-8")
        assert T.lookup()["moments"] == {} and T.lookup()["people"] == {}


def test_chat_read_gives_her_words_even_when_one_event_cannot_be_rendered(tmp_path):
    r, T = thread(tmp_path)
    T.append({"from": "agent", "type": "card", "id": "c1", "card": {"kind": "understanding", "title": "t"}})     # no `points`
    T.append({"from": "user", "type": "answer", "card_id": "c1", "answer": {"edits": {"1": "改成这样"}}, "source": "ui"})
    lines, mine = T.read()
    assert len(lines) == 1 and "改成这样" in lines[0] and "改成这样" in (r / "feedback" / "answers.md").read_text(encoding="utf-8")


def test_answers_md_in_another_encoding_is_kept_and_read(tmp_path):
    r, T = thread(tmp_path); f = r / "feedback" / "answers.md"
    orig = "# 你的回答\r\n\r\n## 2026-01-01 第一轮\r\n\r\n我喜欢蓝色\r\n".encode("gbk"); f.write_bytes(orig)
    T.append({"from": "user", "type": "text", "text": "第二句", "source": "ui"})
    assert T.read()[0] == ["第二句"]
    md = f.read_text(encoding="utf-8"); assert "我喜欢蓝色" in md and "- 第二句" in md
    (keep,) = (r / "feedback").glob("answers.before-utf8-*.md"); assert keep.read_bytes() == orig, "her file as she saved it"
    T.append({"from": "user", "type": "text", "text": "第三句", "source": "ui"}); assert T.read()[0] == ["第三句"]
    assert len(list((r / "feedback").glob("answers.before-utf8-*.md"))) == 1 and "第三句" in f.read_text(encoding="utf-8")
    # bytes no encoding explains: carried through as they are
    r2, T2 = thread(tmp_path, "q"); f2 = r2 / "feedback" / "answers.md"; f2.write_bytes(b"# a\n\xff\xfe\xfa\x00junk\x81\n")
    T2.append({"from": "user", "type": "text", "text": "话", "source": "ui"}); assert T2.read()[0] == ["话"]
    raw = f2.read_bytes(); assert "- 话".encode("utf-8") in raw and b"\xff\xfe\xfa\x00junk\x81" in raw


# ---------------------------------------------------------------- 3
def test_the_privacy_ledger_takes_entries_in_any_shape(tmp_path):
    from gameanything.perceive import ledger_append
    r = tmp_path / "p"; r.mkdir(); f = r / layout.LEDGER; load = lambda: yaml.safe_load(f.read_text(encoding="utf-8"))
    ledger_append(r, [{"id": "a"}]); assert load()["requests"] == [{"id": "a"}] and load()["note"]
    f.write_text("- id: old\n", encoding="utf-8"); ledger_append(r, [{"id": "new"}])          # a bare list, written by an agent
    assert [x["id"] for x in load()["requests"]] == ["old", "new"] and layout.ledger_requests(load()) == load()["requests"]
    f.write_text("note: x\nbackups: [1]\nlocal: [2]\n", encoding="utf-8"); ledger_append(r, [{"id": "n"}])
    assert load() == {"note": "x", "backups": [1], "local": [2], "requests": [{"id": "n"}]}
    f.write_text("requests: 3 sent\n", encoding="utf-8"); ledger_append(r, [{"id": "n"}])
    assert load()["requests"] == [{"id": "n"}] and load()["requests_unreadable"] == "3 sent"
    f.write_text("requests: [oops\n", encoding="utf-8"); ledger_append(r, [{"id": "n"}])       # does not parse: kept aside
    assert load()["requests"] == [{"id": "n"}] and len(list(r.glob(layout.LEDGER + ".broken-*"))) == 1
    (r / "conversation").mkdir(); ledger_append(r, [{"id": "m"}])                              # with the lock gen uses
    assert [x["id"] for x in load()["requests"]] == ["n", "m"] and not [p for p in r.iterdir() if p.name.endswith(".tmp")]


def test_perceive_collect_writes_the_ledger_before_the_cards(tmp_path, monkeypatch):
    from gameanything import perceive
    r = tmp_path / "p"; (r / "1_ingest" / "derived").mkdir(parents=True); img = r / "1_ingest" / "derived" / "a.jpg"; img.write_bytes(b"x")
    it = {"id": "photo_a", "kind": "photo", "sha256": "0" * 64}
    layout.agent_output(r).mkdir(parents=True); (layout.agent_output(r) / "photo_a.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("jsonschema.validate", lambda *a, **k: None)
    monkeypatch.setattr(perceive, "quote_check", lambda *a: None)
    monkeypatch.setattr(perceive, "build_request", lambda it, project, lang: ("prompt", [img], []))
    (r / layout.LEDGER).write_text("- id: old\n", encoding="utf-8")
    assert perceive.collect(r, [it], "English", "m") == []
    led = yaml.safe_load((r / layout.LEDGER).read_text(encoding="utf-8"))
    assert [x["id"] for x in led["requests"]] == ["old", "photo_a"] and led["requests"][1]["images"] == ["1_ingest/derived/a.jpg"]
    assert (layout.cards(r) / "photo_a.json").is_file()
    # the ledger cannot be written: no card is left behind as "done", so the next collect records it
    (layout.cards(r) / "photo_a.json").unlink()
    def boom(*a, **k): raise OSError("disk full")
    monkeypatch.setattr(perceive, "ledger_append", boom)
    try: perceive.collect(r, [it], "English", "m"); raise AssertionError("should raise")
    except OSError: pass
    assert not (layout.cards(r) / "photo_a.json").exists()


# ---------------------------------------------------------------- 4
def test_a_delivery_older_than_the_build_is_stale(tmp_path):
    r = tmp_path / "p"; play = r / "5_build" / "m1" / "play"; play.mkdir(parents=True); rec = {"queued": now(), "started": now()}
    assert not builds._stale_delivery(r, "m1", rec), "no files: delivery.check says what is missing"
    (play / "play.yaml").write_text("x", encoding="utf-8"); (play / "video.mp4").write_text("x", encoding="utf-8")
    old = time.time() - 3600
    for f in play.iterdir(): os.utime(f, (old, old))
    assert builds._stale_delivery(r, "m1", rec)
    (play / "user_review.yaml").write_text("x", encoding="utf-8"); assert builds._stale_delivery(r, "m1", rec), "her review is not a delivery"
    (play / "stills").mkdir(); (play / "stills" / "a.png").write_text("x", encoding="utf-8"); assert not builds._stale_delivery(r, "m1", rec)
    assert not builds._stale_delivery(r, "m1", {}) and not builds._stale_delivery(r, "m2", rec)


# ---------------------------------------------------------------- 5
def test_one_unreadable_file_does_not_stop_the_ingest(tmp_path):
    from PIL import Image
    from gameanything import ingest as ING
    src = tmp_path / "src"; src.mkdir(); P = tmp_path / "p"; P.mkdir()
    Image.new("RGB", (64, 48), "red").save(src / "good.jpg"); Image.new("RGB", (640, 480), "blue").save(src / "bad.jpg", quality=95)
    b = (src / "bad.jpg").read_bytes(); (src / "bad.jpg").write_bytes(b[:len(b) // 3])          # a truncated photo
    pack = ING.ingest(src, P, transcribe=False, detect=False)
    assert [Path(i["file"]).name for i in pack["items"]] == ["good.jpg"]
    saved = yaml.safe_load((P / "1_ingest" / "pack.yaml").read_text(encoding="utf-8"))
    (bad,) = saved["summary"]["failed"]; assert bad["file"] == "bad.jpg" and bad["kind"] == "photo" and bad["why"]
    assert saved["summary"]["items"] == 1 and any("bad.jpg" in n for n in saved["summary"]["notes"])
    (src / "bad.jpg").unlink(); again = ING.ingest(src, P, transcribe=False, detect=False)       # the bad file gone: no trace left
    assert "failed" not in again["summary"] and len(again["items"]) == 1


def test_a_missing_tool_still_stops_the_ingest():
    from gameanything import ingest as ING
    assert ING._setup_problem(FileNotFoundError(2, "No such file or directory", "ffprobe")) and ING._setup_problem(ImportError("av"))
    assert not ING._setup_problem(OSError("Truncated File Read")) and not ING._setup_problem(FileNotFoundError(2, "gone", "/x/a.jpg"))
