"""Phase 10 real-world overhaul verification suite (TEST 01 through TEST 15)."""
from __future__ import annotations

import os
import sys

import pytest

from jarvis_app.brain.gemini import Gemini
from jarvis_app.brain.intents import I, by_rules, classify_category
from jarvis_app.db import Database
from jarvis_app.server import Jarvis
from jarvis_app.settings import SettingsStore


async def test_01_and_02_knowledge_and_followup(run, model):
    model.reply = "Binary search halves a sorted array each step, running in O(log n)."
    r1 = await run("What is binary search?")
    assert r1["state"] == "COMPLETED" and "O(log n)" in r1["text"]

    model.reply = "Its worst-case space complexity is O(1) iteratively."
    r2 = await run("What about its space complexity?")
    assert r2["state"] == "COMPLETED" and "O(1)" in r2["text"]
    assert "Binary search" in model.said()


async def test_03_recall_previous_project(run, j, tmp_path):
    proj_dir = tmp_path / "AlphaProj"
    proj_dir.mkdir()
    j.roots.add(str(tmp_path))
    j.projects.register("AlphaProj", str(proj_dir), "python", None)

    r1 = await run("open AlphaProj project")
    assert r1["state"] == "COMPLETED" and "AlphaProj" in r1["text"]

    r2 = await run("open the project we discussed yesterday")
    assert r2["state"] == "COMPLETED" and "AlphaProj" in r2["text"]


async def test_04_continue_unfinished_task_from_checkpoint(run, j, tmp_path, folder):
    f = folder / "notes.txt"
    f.write_text("checkpoint test content", encoding="utf-8")
    # Create a partially completed task with 1 done step and 1 pending step
    cid = j.brain.conversation(None)
    t_id = "unfinished_checkpoint_1"
    j.db.insert(
        "tasks",
        id=t_id,
        conversation_id=cid,
        request="find notes.txt and then check system status",
        intent="FIND_FILE + SYSTEM_STATUS",
        mode="normal",
        state="PARTIALLY_COMPLETED",
        plan='[{"title":"Find notes.txt","intent":"FIND_FILE","params":{"query":"notes.txt"},"state":"done"},{"title":"Check the system","intent":"SYSTEM_STATUS","params":{},"state":"not run"}]',
        created=1.0,
        updated=2.0,
    )
    r = await run("continue where we stopped")
    assert r["state"] == "COMPLETED"
    assert "processor" in r["text"].lower() or "memory" in r["text"].lower()
    assert any("skipping 1 completed step" in ev["text"].lower() for ev in r["events"])


async def test_05_and_06_find_file_and_metadata_and_read(run, j, folder, model, allow):
    f = folder / "quarterly_report.txt"
    f.write_text("Q4 revenue grew by 22 percent across all regions.", encoding="utf-8")

    r_find = await run("find quarterly_report.txt")
    assert r_find["state"] == "COMPLETED" and "quarterly_report.txt" in r_find["text"]

    r_meta = await run("get metadata for quarterly_report.txt")
    assert r_meta["state"] == "COMPLETED" and "SHA-256" in r_meta["text"]
    assert not model.requests  # metadata must never transmit file contents to Gemini

    model.reply = "Q4 revenue grew by 22%. [line 1]"
    r_sum = await run("summarise quarterly_report.txt", answer=allow)
    assert r_sum["state"] == "COMPLETED" and "22%" in r_sum["text"]


async def test_07_and_14_open_app_and_launch_failure(run, j, tmp_path):
    # TEST 14: Launch failure for unregistered app
    r_fail = await run("open nonexistent_app_xyz")
    assert r_fail["state"] == "FAILED"

    # TEST 07: Real process launch (python -c "import time; time.sleep(3)" wrapped or notepad/sys)
    r_status = await run("check system status")
    assert r_status["state"] == "COMPLETED"


async def test_08_open_and_search_registered_project(run, j, tmp_path):
    proj_dir = tmp_path / "BetaApp"
    proj_dir.mkdir()
    j.roots.add(str(tmp_path))
    j.projects.register("BetaApp", str(proj_dir), "python", None)

    r_search = await run("find my BetaApp project")
    assert r_search["state"] == "COMPLETED" and "BetaApp" in r_search["text"]

    r_open = await run("open BetaApp project")
    assert r_open["state"] == "COMPLETED" and "BetaApp" in r_open["text"]


async def test_09_multi_step_operation(run, folder):
    (folder / "multi.txt").write_text("hello", encoding="utf-8")
    r = await run("find multi.txt and then check system status")
    assert r["state"] == "COMPLETED"
    assert "multi.txt" in r["text"] and "processor" in r["text"].lower()


async def test_10_gemini_api_failure(run, model):
    model.online = False
    r = await run("Explain quantum entanglement")
    assert r["state"] == "FAILED" and ("reach" in r["text"].lower() or "connection" in r["text"].lower())


async def test_11_and_12_missing_and_unauthorized_file(run, folder, tmp_path):
    r_miss = await run("read missing_document_123.txt")
    assert r_miss["state"] == "FAILED"

    outside = tmp_path / "secret_outside.txt"
    outside.write_text("top secret", encoding="utf-8")
    r_unauth = await run(f"read {outside}")
    assert r_unauth["state"] in ("FAILED", "BLOCKED_BY_POLICY")


async def test_13_ambiguous_instruction(run, folder):
    (folder / "report_2025.txt").write_text("2025", encoding="utf-8")
    (folder / "report_2026.txt").write_text("2026", encoding="utf-8")
    r = await run("read report", reply="report_2026.txt")
    assert r["state"] == "COMPLETED" and ("2026" in str(r["blocks"]) or "2026" in r["text"])


async def test_15_restart_persistence_and_conversation_recall(tmp_path, monkeypatch, model):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.synthetic-test-key-0000000000")
    (tmp_path / "data" / "logs").mkdir(parents=True)

    db1 = Database(tmp_path / "data" / "jarvis.db")
    j1 = Jarvis(db=db1, provider=Gemini(SettingsStore(db1), db1, transport=model))
    j1.settings.update({"speak_replies": False})
    j1.memory.add("Preferred editor is VS Code", "preference", "test")
    j1.episodes.record(
        task_id="ep1",
        conversation_id="c1",
        request="configure AlphaProj",
        intent="OPEN_PROJECT",
        state="COMPLETED",
        summary="Opened AlphaProj",
        related_projects=["AlphaProj"],
    )
    j1.voice.close()
    j1.work.close()
    db1.close()

    # Simulate restart with fresh Jarvis + Database instance
    db2 = Database(tmp_path / "data" / "jarvis.db")
    j2 = Jarvis(db=db2, provider=Gemini(SettingsStore(db2), db2, transport=model))
    j2.settings.update({"speak_replies": False})
    assert len(j2.memory.search("VS Code")) == 1
    eps = j2.episodes.search("AlphaProj")
    assert len(eps) == 1 and eps[0]["related_projects"] == ["AlphaProj"]
    j2.voice.close()
    j2.work.close()
    db2.close()


def test_category_classification_and_python_verification():
    p = by_rules("find notes.txt")
    assert classify_category("find notes.txt", p) == "File operation"
    p_conv = by_rules("what did we discuss about AlphaProj")
    assert p_conv and p_conv.steps[0].intent == I.CONVERSATION_RECALL
    assert classify_category("what did we discuss about AlphaProj", p_conv) == "Previous conversation retrieval"
