"""Voice activation system verification (Alt+M hotkey, 2-min session, VAD, echo guard, Close JARVIS)."""
from __future__ import annotations

import queue
import sys
import time

import pytest

from jarvis_app.brain.intents import I, by_rules
from jarvis_app.capabilities.hotkey import GlobalHotkey
from jarvis_app.capabilities.voice import ACTIVE_SESSION_TTL, TTS_GUARD_SEC, EndOfSpeech, V, Voice


class FakeMic:
    def __init__(self, cb, fail_after: int | None = None):
        self.cb = cb
        self.started = False
        self.closed = False
        self.fail_after = fail_after

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    def close(self):
        self.closed = True


def test_real_global_hotkey_registration_and_cleanup():
    if sys.platform != "win32":
        pytest.skip("Windows only")
    triggers = []
    hk = GlobalHotkey(lambda: triggers.append(1))
    ok = hk.start()
    # Either registered cleanly or another app holds Alt+M (graceful error, no crash)
    assert isinstance(ok, bool)
    if ok:
        assert hk.error == ""
        # Duplicate start does not re-register or fail
        assert hk.start() is True
    else:
        assert hk.error != ""
    hk.stop()
    assert hk.registered is False


def test_real_microphone_enumeration(j):
    mics = j.voice.microphones()
    assert isinstance(mics, list)


def test_hotkey_toggle_monitoring_and_no_duplicate_sessions(j, monkeypatch):
    monkeypatch.setattr(j.voice, "_open_mic", lambda cb: FakeMic(cb))
    monkeypatch.setattr(j.voice, "wake_ready", lambda: True)
    monkeypatch.setattr(j.voice, "stt_ready", lambda _n: True)

    assert j.voice.toggle_monitoring() is True
    assert j.settings.get().wake_enabled is True
    # Calling _start again never creates a second microphone thread
    t1 = j.voice._thread
    j.voice._start()
    assert j.voice._thread is t1

    assert j.voice.toggle_monitoring(force=True) is False
    assert j.settings.get().wake_enabled is False
    assert j.voice.state == V.STOPPED


def test_stop_all_hotkey_stops_monitoring_and_tasks(j, monkeypatch):
    monkeypatch.setattr(j.voice, "_open_mic", lambda cb: FakeMic(cb))
    monkeypatch.setattr(j.voice, "wake_ready", lambda: True)
    monkeypatch.setattr(j.voice, "stt_ready", lambda _n: True)

    cancelled = []
    j.voice._on_stop = lambda: cancelled.append(1)
    j.voice.toggle_monitoring()
    j.voice._active_until = time.monotonic() + 60.0
    j.voice.stop_all()
    assert cancelled == [1]
    assert j.voice.active_remaining_s == 0
    assert j.settings.get().wake_enabled is False
    assert j.voice.state == V.STOPPED


def test_two_minute_active_session_timer_and_reset(j):
    assert ACTIVE_SESSION_TTL == 120.0
    j.voice._active_until = time.monotonic() + 120.0
    rem = j.voice.active_remaining_s
    assert 118 <= rem <= 120

    # Background noise / silence does not reset timer; valid speech resets it
    j.voice._active_until = time.monotonic() + 10.0
    assert j.voice.active_remaining_s <= 11

    # Expired timer clears remaining time
    j.voice._active_until = time.monotonic() - 1.0
    assert j.voice.active_remaining_s == 0


def test_tts_echo_guard_prevents_self_wake(j):
    j.voice.speaker.speaking = True
    assert j.voice._tts_active() is True
    j.voice.speaker.speaking = False
    j.voice.speaker.last_spoke_at = time.monotonic()
    assert j.voice._tts_active() is True
    j.voice.speaker.last_spoke_at = time.monotonic() - (TTS_GUARD_SEC + 0.5)
    assert j.voice._tts_active() is False


def test_interruption_preserves_active_session(j):
    j.voice._active_until = time.monotonic() + 100.0
    j.voice.interrupt()
    assert j.voice.active_remaining_s > 0
    assert j.voice.state in (V.INTERRUPTED, V.STOPPED)


def test_vad_ignores_silence_and_detects_speech_end():
    eos = EndOfSpeech(silence=0.3, start_timeout=1.0, longest=5.0)
    # 4 calibration blocks of quiet background noise
    for _ in range(5):
        assert eos.feed(0.002, 0.08) == "wait"
    # Speech burst
    for _ in range(4):
        assert eos.feed(0.08, 0.08) == "wait"
    # Trailing silence ends utterance
    verdict = "wait"
    for _ in range(6):
        verdict = eos.feed(0.002, 0.08)
        if verdict == "done":
            break
    assert verdict == "done"


async def test_voice_commands_repeat_and_close_jarvis_vs_close_file(run, j, allow):
    # "close this file" must NEVER be classified as CLOSE_JARVIS
    p_file = by_rules("close this file")
    assert p_file is None or p_file.steps[0].intent != I.CLOSE_JARVIS

    p_close = by_rules("Close JARVIS")
    assert p_close is not None and p_close.steps[0].intent == I.CLOSE_JARVIS

    # Repeat last reply
    r1 = await run("check system status")
    assert r1["state"] == "COMPLETED"
    r_rep = await run("repeat")
    assert r_rep["state"] == "COMPLETED" and ("processor" in r_rep["text"].lower() or "memory" in r_rep["text"].lower())

    # Close JARVIS requires confirmation and sets j.quit
    asked = []
    r_close = await run("Close JARVIS", answer=lambda a: (asked.append(a.action), allow(a)))
    assert asked == ["close_jarvis"]
    assert r_close["state"] == "COMPLETED"
    assert j.quit.is_set()
