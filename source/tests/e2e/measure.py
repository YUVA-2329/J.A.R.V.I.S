"""Simple speed and memory measurements. python measure.py [--out folder]   Uses made-up files in a temporary folder."""
import argparse
import importlib.util
import json
import os
import pathlib
import platform
import statistics
import sys
import tempfile
import threading
import time

here = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(here.parent))
if importlib.util.find_spec("jarvis_app") is None:
    sys.path.insert(0, str(here.parents[2]))
import run_e2e as e2e  # noqa: E402


def main():
    import psutil

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="jarvis-test-results")
    out = pathlib.Path(ap.parse_args().out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    os.environ["GEMINI_API_KEY"] = "AQ.synthetic-test-key-0000000000"
    (out / "work").mkdir(exist_ok=True)
    r = e2e.Rig(argparse.Namespace(work=str(out / "work"), google="stand-in", voice="skip", python="", only=""))
    m, t = {"computer": f"{platform.system()} {platform.release()}, {os.cpu_count()} threads"}, time.perf_counter()
    r.start()
    m["start_service_s"] = round(time.perf_counter() - t, 2)
    r.ok("pin/setup", new=r.pin)
    r.ok("settings", changes={"speak_replies": False})
    for i in range(5000):
        d = r.docs / f"set {i // 250}"
        d.mkdir(exist_ok=True)
        (d / f"report {i}.txt").write_text(f"Report {i}\n" + "Revenue grew in the second quarter.\n" * 20, "utf-8")
    (r.docs / "long.txt").write_text("A long line of ordinary text for reading speed.\n" * 20000, "utf-8")
    r.ok("folders", path=str(r.docs), pin=r.pin)

    def timed(fn):
        t0 = time.perf_counter()
        x = fn()
        return round(time.perf_counter() - t0, 2), x

    pings, stop = [], threading.Event()

    def ping():
        import httpx

        with httpx.Client(trust_env=False) as c:
            while not stop.is_set():
                t0 = time.perf_counter()
                c.get(f"http://127.0.0.1:{r.j.port}/ping")
                pings.append(1000 * (time.perf_counter() - t0))
                time.sleep(0.02)

    th = threading.Thread(target=ping)
    th.start()
    m["find_in_5000_files_s"], x = timed(lambda: r.ask("find report 4321"))
    assert x["state"] == "COMPLETED"
    m["duplicates_in_5000_files_s"], _ = timed(lambda: r.ask("find duplicate files"))
    m["read_1MB_text_s"], _ = timed(lambda: r.ask("read long.txt"))
    m["chat_round_trip_without_network_s"], _ = timed(lambda: r.ask("why is the sky blue?"))
    stop.set()
    th.join()
    m["interface_reply_while_busy_ms"] = {"median": round(statistics.median(pings), 1), "worst": round(max(pings), 1), "samples": len(pings)}
    v = r.get("voice")
    if v["wake_ready"] and v["stt_ready"]["base.en"]:
        import numpy as np

        m["load_wake_word_s"], w = timed(r.j.voice.wake_model)
        n = 200
        t0 = time.perf_counter()
        for _ in range(n):
            w.score(np.zeros(1280, np.int16))
        m["wake_word_ms_per_80ms_of_sound"] = round(1000 * (time.perf_counter() - t0) / n, 2)
        import wave

        with wave.open(str(here.parents[1] / "audio" / "question.wav")) as f:
            a, rate = np.frombuffer(f.readframes(10**7), np.int16).astype(float) / 32768, f.getframerate()
        a = np.interp(np.arange(0, len(a) - 1, rate / 16000), np.arange(len(a)), a).astype("float32")
        m["first_transcription_incl_loading_s"], _ = timed(lambda: r.j.voice.transcribe(a))
        m[f"transcribe_{len(a) / 16000:.1f}s_of_speech_s"], _ = timed(lambda: r.j.voice.transcribe(a))
    me = psutil.Process()
    me.cpu_percent()
    time.sleep(5)
    m["idle_cpu_percent_of_one_core"] = me.cpu_percent()
    m["memory_MB"] = round(me.memory_info().rss / 1e6)
    m["threads"] = threading.active_count()
    r.stop()
    (out / "performance.json").write_text(json.dumps(m, indent=1), "utf-8")
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
