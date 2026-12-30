"""“Hey JARVIS” detector: runs openWakeWord's three small ONNX models on this computer.

Gives the same scores as the openwakeword package, without the training libraries it needs.
"""
from __future__ import annotations

import numpy as np

BLOCK = 1280  # 80 ms at 16 kHz


class Wake:
    def __init__(self, mel: str, emb: str, wake: str):
        import onnxruntime as ort

        o = ort.SessionOptions()
        o.intra_op_num_threads = o.inter_op_num_threads = 1
        self._mel, self._emb, self._wake = (ort.InferenceSession(p, o, providers=["CPUExecutionProvider"]) for p in (mel, emb, wake))
        self._mel_in, self._emb_in, self._wake_in = (s.get_inputs()[0].name for s in (self._mel, self._emb, self._wake))
        noise = np.random.default_rng(0).integers(-1000, 1000, 16000 * 4).astype(np.float32)
        spec = self._spectrum(noise)
        self._quiet = np.concatenate([self._features(spec[i:i + 76]) for i in range(0, len(spec) - 75, 8)])[-16:]
        self.reset()

    def _spectrum(self, x: np.ndarray) -> np.ndarray:
        return np.squeeze(self._mel.run(None, {self._mel_in: x[None]})[0]) / 10 + 2

    def _features(self, spec: np.ndarray) -> np.ndarray:
        return self._emb.run(None, {self._emb_in: spec[None, :, :, None].astype(np.float32)})[0].reshape(1, 96)

    def reset(self) -> None:
        self._tail, self._spec, self._feat, self._seen = np.zeros(0, np.float32), np.ones((76, 32), np.float32), self._quiet, 0

    def score(self, pcm: np.ndarray) -> float:
        """How sure it is, 0 to 1, that the words just ended in this block of 1280 samples."""
        x = np.concatenate([self._tail, pcm.astype(np.float32)])
        self._tail = x[-480:]
        self._spec = np.concatenate([self._spec, self._spectrum(x)])[-76:]
        self._feat = np.concatenate([self._feat, self._features(self._spec)])[-16:]
        self._seen += 1
        p = float(self._wake.run(None, {self._wake_in: self._feat[None].astype(np.float32)})[0].reshape(-1)[0])
        return p if self._seen > 5 else 0.0
