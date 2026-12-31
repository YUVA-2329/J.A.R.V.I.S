"""Local voice: wake word, speech recognition and speech output.

The microphone is open only while standing by for the wake word (if you turned
that on) or listening, and every change of state is published so the window
always shows it. Audio stays in memory, is dropped after transcription, and is
never sent anywhere.
"""
from __future__ import annotations

import importlib.util
import os
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from collections import deque
from enum import StrEnum
from pathlib import Path

from .hotkey import GlobalHotkey
from ..errors import JarvisError, Unavailable
from ..events import EventBus
from ..paths import data_dir, voice_dirs
from ..settings import SettingsStore
from ..tasks import S

ACTIVE_SESSION_TTL = 120.0
TTS_GUARD_SEC = 0.6
RATE, BLOCK = 16000, 1280  # 80 ms, what the wake word model expects
# Whisper models converted for sherpa-onnx, from that project's own releases. Size is the download.
STT = {"tiny.en": 113, "base.en": 199, "small.en": 606, "base": 199, "small": 608}
WAKE_MB = 4
_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
_WAKE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
_NOT_SPEECH = re.compile(r"^\W*(?:you|thank you|thanks for watching|bye|blank[_ ]audio|music|silence|applause|inaudible)?\W*$", re.I)


class V(StrEnum):
    IDLE = "IDLE"
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    HOTKEY_ACTIVATED = "HOTKEY_ACTIVATED"
    STANDBY = "STANDBY"
    WAKE_WORD_LISTENING = "WAKE_WORD_LISTENING"
    WAKE_DETECTED = "WAKE_DETECTED"
    ACTIVE_SESSION = "ACTIVE_SESSION"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    CLARIFYING = "CLARIFYING"
    THINKING = "THINKING"
    PLANNING = "PLANNING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    WAITING_FOR_PIN = "WAITING_FOR_PIN"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    SPEAKING = "SPEAKING"
    INTERRUPTED = "INTERRUPTED"
    SESSION_TIMEOUT = "SESSION_TIMEOUT"
    RETURNING_TO_STANDBY = "RETURNING_TO_STANDBY"
    ERROR = "ERROR"
    SHUTDOWN = "SHUTDOWN"
    SHUTTING_DOWN = "SHUTTING_DOWN"


TASK_STATES = {S.RECEIVED: V.THINKING, S.CLASSIFYING: V.THINKING, S.PLANNING: V.PLANNING, S.VALIDATING: V.PLANNING, S.NEEDS_CLARIFICATION: V.CLARIFYING, S.NEEDS_APPROVAL: V.WAITING_FOR_APPROVAL,
               S.PIN_REQUIRED: V.WAITING_FOR_PIN, S.APPROVED: V.EXECUTING, S.EXECUTING: V.EXECUTING, S.VERIFYING: V.VERIFYING, S.CANCEL_REQUESTED: V.EXECUTING}


def _has(*mods: str) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in mods)


class Speaker:
    """The computer's own voices, on one thread, one reply at a time, interruptible at once.

    Windows uses SAPI, macOS uses `say`, Linux uses espeak-ng if it's installed.
    """

    def __init__(self, settings: SettingsStore, notify):
        self._settings, self._notify = settings, notify
        self._q: queue.Queue = queue.Queue()
        self._stop, self._closed = threading.Event(), False
        self.speaking, self.failed, self.last_spoke_at = False, "", 0.0
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return _has("comtypes") if sys.platform == "win32" else self._tool() is not None

    @staticmethod
    def _tool() -> str | None:
        return shutil.which("say") if sys.platform == "darwin" else shutil.which("espeak-ng")

    def voices(self) -> list[str]:
        if not self.available:
            return []
        if sys.platform == "darwin":
            out = subprocess.run([self._tool(), "-v", "?"], capture_output=True, text=True, timeout=10, check=False, shell=False).stdout
            return [line.split("  ")[0].strip() for line in out.splitlines() if line.strip()]
        if sys.platform != "win32":
            return []
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            v = comtypes.client.CreateObject("SAPI.SpVoice").GetVoices()
            return [v.Item(i).GetDescription() for i in range(v.Count)]
        except (OSError, comtypes.COMError):
            return []
        finally:
            comtypes.CoUninitialize()

    def say(self, text: str) -> None:
        """A new reply replaces whatever was being said, so replies never overlap."""
        if self._closed or not self.available or not text.strip():
            return
        with self._lock:
            self._drain()
            self._stop.set()
            self._q.put(text[:1500])
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True, name="speaker")
                self._thread.start()

    @property
    def busy(self) -> bool:
        return self.speaking or not self._q.empty()

    def _drain(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    def stop(self) -> None:
        with self._lock:
            self._drain()
            self._stop.set()

    def close(self) -> None:
        self._closed = True
        self.stop()
        self._q.put(None)
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(3)

    def _loop(self) -> None:
        engine = self._sapi() if sys.platform == "win32" else self._speak_tool
        while (text := self._q.get()) is not None:
            with self._lock:
                self._stop.clear()
                self.speaking = True
            self._notify()
            try:
                if engine is None:
                    raise OSError("no speech engine")
                engine(text)
                self.failed = ""
            except Exception:  # speech must never take the assistant down
                self.failed = "The computer's voice didn't work, so replies are shown as text."
            finally:
                self.speaking = False
                self.last_spoke_at = time.monotonic()
                self._notify()

    def _speak_tool(self, text: str) -> None:
        s = self._settings.get()
        wpm = str(round(185 * 1.08 ** s.rate))
        args = [self._tool(), "-r", wpm, *(["-v", s.voice] if s.voice in self.voices() else []), "-f", "-"] if sys.platform == "darwin" else [self._tool(), "-s", wpm, "--stdin"]
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, shell=False)
        p.stdin.write(text)
        p.stdin.close()
        while p.poll() is None:
            if self._stop.wait(0.04):
                p.terminate()
                break
        p.wait(5)
        if p.returncode not in (0, -15):
            raise OSError("speech failed")

    def _sapi(self):
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            v = comtypes.client.CreateObject("SAPI.SpVoice")
        except (OSError, comtypes.COMError):
            return None

        def speak(text: str) -> None:
            s = self._settings.get()
            v.Rate = s.rate
            if s.voice:
                all_ = v.GetVoices()
                for i in range(all_.Count):
                    if all_.Item(i).GetDescription() == s.voice:
                        v.Voice = all_.Item(i)
            v.Speak(text, 1 | 16)  # async, plain text rather than markup
            while not v.WaitUntilDone(40):
                if self._stop.is_set():
                    v.Speak("", 1 | 2)  # purge
                    break

        return speak


class EndOfSpeech:
    """Decides when someone has started and finished talking, from loudness."""

    def __init__(self, silence: float = 1.1, start_timeout: float = 6.0, longest: float = 25.0):
        self.floor, self.started, self.quiet, self.elapsed = 0.0, False, 0.0, 0.0
        self.silence, self.start_timeout, self.longest = silence, start_timeout, longest
        self._cal: list[float] = []

    def feed(self, level: float, dt: float) -> str:
        """'wait', 'done' or 'nothing'."""
        self.elapsed += dt
        if len(self._cal) < 4:
            self._cal.append(level)
            self.floor = min(0.02, sorted(self._cal)[len(self._cal) // 2])
            if level < 0.03:
                return "wait"
        loud = level > max(0.008, self.floor * 2.8)
        if loud:
            self.started, self.quiet = True, 0.0
        else:
            self.quiet += dt
        if self.started and (self.quiet >= self.silence or self.elapsed >= self.longest):
            return "done"
        if not self.started and self.elapsed >= self.start_timeout:
            return "nothing"
        return "wait"


class Disconnected(Exception):
    pass


class Voice:
    def __init__(self, settings: SettingsStore, bus: EventBus, on_text, open_mic=None):
        """`on_text(text, source)` is called with a finished transcript.

        `open_mic(callback)` returns something with start, stop and close. The default is the real microphone.
        """
        self._settings, self._bus, self._on_text, self._open_mic = settings, bus, on_text, open_mic or self._real_mic
        self.speaker = Speaker(settings, self._spoke)
        self._mic, self._task = V.STOPPED, None
        self._shown = V.STOPPED
        self.history: deque = deque([(time.time(), V.STOPPED)], maxlen=200)
        self.level, self.error, self.downloading, self.heard = 0.0, "", "", 0
        self._thread: threading.Thread | None = None
        self._quit, self._listen, self._abort, self._finish = (threading.Event() for _ in range(4))
        self._source, self._reply_next = "push", False
        self._stt = self._stt_name = self._wake = None
        self._lock, self._pub = threading.RLock(), threading.RLock()
        self._closing = False
        self._active_until = 0.0
        self._on_stop = None
        self._on_wake = None
        self.hotkey = GlobalHotkey(self.toggle_monitoring, on_stop=self.stop_all)
        if open_mic is None and sys.platform == "win32":
            self.hotkey.start()

    # ---- state ----
    @property
    def state(self) -> V:
        if self._closing:
            return V.SHUTTING_DOWN
        if self._mic in (V.STARTING, V.WAKE_DETECTED, V.LISTENING, V.TRANSCRIBING):
            return self._mic
        if self.speaker.speaking:
            return V.SPEAKING
        return self._task or self._mic

    def _publish(self) -> None:
        with self._pub:
            now = self.state
            if now != self._shown:
                if self._shown == V.SPEAKING and now == V.STANDBY:
                    self.history.append((time.time(), V.RETURNING_TO_STANDBY))
                self._shown = now
                self.history.append((time.time(), now))
        self._bus.publish("voice", **self.brief())

    def _spoke(self) -> None:
        self._publish()

    @property
    def active_remaining_s(self) -> int:
        if self._active_until <= 0:
            return 0
        rem = self._active_until - time.monotonic()
        return max(0, int(round(rem))) if rem > 0 else 0

    def _tts_active(self) -> bool:
        return self.speaker.busy or (self.speaker.last_spoke_at > 0 and time.monotonic() - self.speaker.last_spoke_at < TTS_GUARD_SEC)

    def brief(self) -> dict:
        s = self._settings.get()
        return {"state": self.state, "mic_open": self._mic not in (V.STOPPED, V.IDLE, V.ERROR), "speaking": self.speaker.speaking, "level": round(self.level, 3), "muted": s.muted, "wake": s.wake_enabled,
                "active_remaining_s": self.active_remaining_s, "hotkey_ok": self.hotkey.registered, "hotkey_error": self.hotkey.error,
                "error": self.error or self.speaker.failed, "downloading": self.downloading}

    def _set(self, state: V) -> None:
        self._mic = state
        self._publish()

    def follow(self, task_state: S) -> None:
        """Called as a spoken task moves on."""
        self._task = TASK_STATES.get(task_state)
        self._publish()

    def ask_reply(self) -> None:
        """After a spoken question, listen once for the answer without needing the wake word."""
        if self.stt_ready(self._settings.get().stt_model) and _has("sounddevice", "sherpa_onnx") or self._open_mic != self._real_mic:
            self._reply_next = True
            self._start()

    # ---- files ----
    @staticmethod
    def _find(*parts: str) -> Path | None:
        return next((d.joinpath(*parts) for d in voice_dirs() if d.joinpath(*parts).is_file()), None)

    def stt_files(self, name: str) -> dict[str, Path] | None:
        d = f"sherpa-onnx-whisper-{name}"
        got = {k: self._find(d, f"{name}-{f}") for k, f in (("encoder", "encoder.int8.onnx"), ("decoder", "decoder.int8.onnx"), ("tokens", "tokens.txt"))}
        return got if all(got.values()) else None

    def stt_ready(self, name: str) -> bool:
        return self.stt_files(name) is not None

    def wake_files(self) -> dict[str, Path] | None:
        got = {k: self._find("wake", f) for k, f in (("wake", "hey_jarvis_v0.1.onnx"), ("mel", "melspectrogram.onnx"), ("emb", "embedding_model.onnx"))}
        return got if all(got.values()) else None

    def wake_ready(self) -> bool:
        return self.wake_files() is not None

    def microphones(self) -> list[str]:
        if not _has("sounddevice"):
            return []
        try:
            import sounddevice as sd

            devs, default = sd.query_devices(), sd.default.device[0]
            api = devs[default]["hostapi"] if default is not None and default >= 0 else 0
            return list(dict.fromkeys(d["name"] for d in devs if d["max_input_channels"] > 0 and d["hostapi"] == api))
        except Exception:
            return []

    def status(self) -> dict:
        s = self._settings.get()
        voices = self.speaker.voices()
        return {**self.brief(), "installed": _has("sounddevice", "sherpa_onnx"), "wake_installed": _has("onnxruntime"), "microphones": self.microphones(), "voices": voices,
                "stt_ready": {k: self.stt_ready(k) for k in STT}, "stt_mb": STT, "wake_ready": self.wake_ready(), "wake_mb": WAKE_MB, "stt_model": s.stt_model, "models_dir": str(data_dir() / "models"),
                "can_speak": self.speaker.available and (bool(voices) or sys.platform == "linux"),  # espeak-ng brings its own voice
                 "history": [{"at": t, "state": v} for t, v in list(self.history)[-40:]], "threads": self.threads()}

    @staticmethod
    def threads() -> dict[str, int]:
        names = [t.name for t in threading.enumerate()]
        return {n: names.count(n) for n in ("microphone", "speaker")}

    # ---- downloads: only ever called from the button that shows the size ----
    def download(self, what: str) -> None:
        if self.downloading:
            raise JarvisError("A download is already running.", "WORKER_BUSY")
        if what != "wake" and what not in STT:
            raise JarvisError("Unknown voice model.")

        def run() -> None:
            try:
                base = data_dir() / "models"
                if what == "wake":
                    (base / "wake").mkdir(parents=True, exist_ok=True)
                    for f in ("hey_jarvis_v0.1.onnx", "melspectrogram.onnx", "embedding_model.onnx"):
                        with urllib.request.urlopen(_WAKE + f, timeout=30) as r:
                            (base / "wake" / f).write_bytes(r.read(20_000_000))
                else:
                    folder = f"sherpa-onnx-whisper-{what}"
                    (base / folder).mkdir(parents=True, exist_ok=True)
                    wanted = {f"{what}-encoder.int8.onnx", f"{what}-decoder.int8.onnx", f"{what}-tokens.txt"}
                    with urllib.request.urlopen(f"{_RELEASES}{folder}.tar.bz2", timeout=30) as r, tarfile.open(fileobj=r, mode="r|bz2") as t:
                        for m in t:
                            name = m.name.rsplit("/", 1)[-1]  # only these names, only in our folder
                            if m.isfile() and name in wanted and m.size < 1_500_000_000:
                                src = t.extractfile(m)
                                with open(base / folder / name, "wb") as out:
                                    shutil.copyfileobj(src, out, 1 << 20)
                self.error = ""
            except Exception:
                self.error = "The voice model download failed. Check your connection and try again."
            finally:
                self.downloading = ""
                self._publish()
                self.refresh()

        self.downloading = what
        self._publish()
        threading.Thread(target=run, daemon=True, name="download").start()

    # ---- control ----
    def refresh(self) -> None:
        """Match the microphone loop to the wake-word setting."""
        s = self._settings.get()
        if s.wake_enabled and self.wake_ready() and self.stt_ready(s.stt_model) and _has("onnxruntime", "sherpa_onnx"):
            self._start()
        elif self._mic == V.STANDBY and not self._listen.is_set() and not self._reply_next:
            self._quit.set()

    def listen(self) -> None:
        s = self._settings.get()
        if self._open_mic == self._real_mic and not _has("sounddevice", "sherpa_onnx"):
            raise Unavailable("The voice parts aren't installed. The guide explains how to add them.", "VOICE_NOT_INSTALLED")
        if not self.stt_ready(s.stt_model):
            raise Unavailable(f"Speech recognition needs a one-time download ({STT[s.stt_model]} MB). Start it on the Voice screen.", "VOICE_MODEL_MISSING")
        self.speaker.stop()
        self._abort.clear()
        self._finish.clear()
        self._source = "push"
        self._listen.set()
        self._start()

    def finish(self) -> None:
        """Stop recording and write down what was said."""
        self._finish.set()

    def abort(self) -> None:
        self._abort.set()
        self._reply_next = False
        self._listen.clear()
        self.speaker.stop()

    def stop_microphone(self) -> None:
        """Close the microphone now and leave it closed."""
        self.abort()
        self._quit.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(4)

    def toggle_monitoring(self, force: bool = False) -> bool:
        """Toggle microphone monitoring (Alt+M). Returns True if monitoring is now active."""
        if self._closing:
            return False
        s = self._settings.get()
        active_now = s.wake_enabled and self._mic not in (V.STOPPED, V.IDLE, V.ERROR)
        if active_now:
            if not force and self._mic in (V.LISTENING, V.TRANSCRIBING):
                return True
            self._active_until = 0.0
            self._settings.update({"wake_enabled": False})
            self.stop_microphone()
            self._publish()
            return False
        self._settings.update({"wake_enabled": True})
        self._set(V.HOTKEY_ACTIVATED)
        self.refresh()
        return True

    def interrupt(self) -> None:
        """Interrupt TTS playback while preserving the active conversation window."""
        self.speaker.stop()
        self._abort.set()
        if self._mic not in (V.STOPPED, V.IDLE, V.ERROR) and self._thread and self._thread.is_alive():
            self._set(V.INTERRUPTED)

    def stop_all(self) -> None:
        """Hard stop (Alt+N / Alt+M+N): stop TTS, cancel tasks, and turn microphone monitoring off."""
        self._active_until = 0.0
        if self._on_stop:
            try:
                self._on_stop()
            except Exception:
                pass
        self._settings.update({"wake_enabled": False})
        self.stop_microphone()
        self._publish()

    def close(self) -> None:
        self._closing = True
        self._active_until = 0.0
        self._publish()
        self.hotkey.stop()
        self.stop_microphone()
        self.speaker.close()

    def _start(self) -> None:
        """Exactly one microphone thread, however often this is called."""
        with self._lock:
            if self._closing:
                return
            if self._thread and self._thread.is_alive():
                if not self._quit.is_set():
                    return
                self._thread.join(4)
                if self._thread.is_alive():
                    raise Unavailable("The microphone is still closing. Try again in a moment.", "VOICE_DEVICE_UNAVAILABLE")
            self._quit.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="microphone")
            self._thread.start()

    # ---- models ----
    def transcribe(self, audio) -> str:
        import sherpa_onnx

        name = self._settings.get().stt_model
        if self._stt_name != name:
            f = self.stt_files(name)
            if not f:
                raise Unavailable("The speech recognition model is missing.", "VOICE_MODEL_MISSING")
            self._stt = sherpa_onnx.OfflineRecognizer.from_whisper(encoder=str(f["encoder"]), decoder=str(f["decoder"]), tokens=str(f["tokens"]), language="en" if name.endswith(".en") else "", task="transcribe",
                                                                   num_threads=min(4, max(1, (os.cpu_count() or 2) // 2)))
            self._stt_name = name
        st = self._stt.create_stream()
        st.set_option("max_tokens_per_second", "30")  # the default of 6 cuts off fast speech
        st.accept_waveform(RATE, audio)
        self._stt.decode_stream(st)
        text = st.result.text.strip()
        return "" if _NOT_SPEECH.match(text) else text

    def wake_model(self):
        if self._wake is None:
            from .wake import Wake

            f = self.wake_files()
            self._wake = Wake(str(f["mel"]), str(f["emb"]), str(f["wake"]))
        return self._wake

    def _real_mic(self, callback):
        import sounddevice as sd

        return sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16", device=self._settings.get().microphone or None, callback=lambda data, *_: callback(bytes(data)))

    # ---- the loop ----
    def _run(self) -> None:
        """Keep one microphone session going, reconnecting a few times if the device goes away."""
        tries = 0
        while not self._quit.is_set():
            self._set(V.STARTING)
            began = time.monotonic()
            try:
                self._session()
                break
            except Disconnected:
                self.error = "The microphone was disconnected. Trying to reconnect."
            except Exception as e:
                import logging

                logging.getLogger("jarvis").warning("voice session ended: %s", type(e).__name__)
                self.error = "The microphone couldn't be opened. Check that Windows lets desktop apps use it, or pick another on the Voice screen."
            tries = 1 if time.monotonic() - began > 60 else tries + 1
            if tries > 4 or self._listen.is_set():  # someone is waiting, so tell them now
                self._listen.clear()
                self._reply_next = False
                self.level = 0.0
                self._set(V.ERROR)
                return
            self._set(V.ERROR)
            self._quit.wait(2 ** (tries - 1))
        self.level = 0.0
        self._listen.clear()
        self._reply_next = False
        self._set(V.STOPPED)

    def _session(self) -> None:
        import numpy as np

        blocks: queue.Queue = queue.Queue(maxsize=400)

        def cb(data: bytes) -> None:
            try:
                blocks.put_nowait(data)
            except queue.Full:
                pass

        stream = self._open_mic(cb)
        try:
            stream.start()
            self.error, last_wake, silent = "", 0.0, 0.0
            while not self._quit.is_set():
                s = self._settings.get()
                if self._reply_next and not self._listen.is_set():
                    if self._tts_active():
                        self._discard(blocks)
                        self._quit.wait(0.05)
                        continue
                    self._reply_next, self._source = False, "reply"
                    self._abort.clear()
                    self._finish.clear()
                    self._discard(blocks)
                    self._listen.set()
                if self._listen.is_set():
                    self._capture(blocks, np)
                    last_wake = time.monotonic()
                    if self._wake:
                        self._wake.reset()
                    self._discard(blocks)
                    continue
                if self._active_until > 0:
                    if time.monotonic() >= self._active_until:
                        self._active_until = 0.0
                        self._set(V.SESSION_TIMEOUT)
                        self._set(V.RETURNING_TO_STANDBY)
                    elif self._tts_active():
                        self._discard(blocks)
                        self._quit.wait(0.05)
                        continue
                    else:
                        self._source = "wake"
                        self._abort.clear()
                        self._finish.clear()
                        self._capture(blocks, np, active_poll=True)
                        last_wake = time.monotonic()
                        if self._wake:
                            self._wake.reset()
                        self._discard(blocks)
                        continue
                if not (s.wake_enabled and self.wake_ready()):
                    return
                if self._mic != V.STANDBY:
                    self._set(V.STANDBY)
                try:
                    pcm = np.frombuffer(blocks.get(timeout=0.5), np.int16)
                    silent = 0.0
                except queue.Empty:
                    silent += 0.5
                    if silent >= 3:
                        raise Disconnected
                    continue
                if self._tts_active():
                    self._wake.reset()
                    continue
                if self.wake_model().score(pcm) >= s.wake_threshold and time.monotonic() - last_wake > 1.5:
                    last_wake = time.monotonic()
                    self._active_until = time.monotonic() + ACTIVE_SESSION_TTL
                    self._set(V.WAKE_DETECTED)
                    if self._on_wake:
                        try:
                            self._on_wake()
                        except Exception:
                            pass
                    self._wake.reset()
                    self.speaker.stop()
                    self._abort.clear()
                    self._finish.clear()
                    self._source = "wake"
                    self._listen.set()
        finally:
            for step in (stream.stop, stream.close):
                try:
                    step()
                except Exception:
                    pass

    @staticmethod
    def _discard(blocks: queue.Queue) -> None:
        while True:
            try:
                blocks.get_nowait()
            except queue.Empty:
                return

    def _capture(self, blocks, np, active_poll: bool = False) -> None:
        if not active_poll:
            self._set(V.LISTENING)
        end, chunks, verdict, tick, source = EndOfSpeech(start_timeout=2.0 if active_poll else 6.0), [], "wait", 0, self._source
        while verdict == "wait" and not self._abort.is_set() and not self._quit.is_set():
            if active_poll and (self._tts_active() or time.monotonic() >= self._active_until):
                self.level = 0.0
                self._listen.clear()
                return
            try:
                pcm = np.frombuffer(blocks.get(timeout=2), np.int16).astype(np.float32) / 32768
            except queue.Empty:
                raise Disconnected
            chunks.append(pcm)
            self.level = float(np.sqrt(np.mean(pcm * pcm)))
            tick += 1
            if tick % 2 == 0:
                self._publish()
            verdict = end.feed(self.level, BLOCK / RATE)
            if active_poll and end.started and self._mic != V.LISTENING:
                self._set(V.LISTENING)
            if self._finish.is_set():
                verdict = "done" if end.started else "nothing"
        self.level = 0.0
        self._listen.clear()
        if self._abort.is_set() or self._quit.is_set():
            return
        if verdict != "done":
            if not active_poll:
                self._bus.publish("notice", text="I didn't hear anything.")
            return
        self._set(V.TRANSCRIBING)
        try:
            text = self.transcribe(np.concatenate(chunks))
        except JarvisError as e:
            self.error = e.message
            return
        except Exception:
            self.error = "Speech recognition failed. Try again, or type instead."
            return
        self._mic = V.STANDBY
        if self._abort.is_set():
            return
        if not text:
            if not active_poll:
                self._bus.publish("notice", text="I didn't catch that. Please say it again.")
            return
        if source == "wake" or self._active_until > 0:
            self._active_until = time.monotonic() + ACTIVE_SESSION_TTL
        self.heard += 1
        self._on_text(text, source)
        self._publish()
