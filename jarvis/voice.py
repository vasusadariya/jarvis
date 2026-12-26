"""Text-to-speech that starts on the first sentence and can be cut off."""
import queue
import re
import subprocess
import threading

import numpy as np

from .config import MODELS
from .hud import bus


def speakable(text: str) -> str:
    """Remove markdown and links that sound bad aloud."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"^\s*(?:[-*•]|#+)\s+", "", text, flags=re.M)
    text = re.sub(r"[*`#]|(?<!\w)_|_(?!\w)", "", text)
    return " ".join(text.split())


_ABBR = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|e\.g|i\.e|[ap]\.m|No)\.$", re.I)


def sentences(chunks):
    """Turn a stream of text pieces into whole sentences."""
    buf = ""
    for c in chunks:
        buf += c
        start = 0
        for m in re.finditer(r"[.!?][\"')\]]*\s+|\n+", buf):
            piece = buf[start:m.end()].strip()
            if _ABBR.search(piece) or re.fullmatch(r"\d+\.", piece):
                continue
            if piece:
                yield piece
            start = m.end()
        buf = buf[start:]
    if buf.strip():
        yield buf.strip()


class NeuralVoice:
    """Piper or Kokoro, run locally."""

    def __init__(self, engine, speed):
        import sherpa_onnx as s
        self.speed = speed
        if engine == "kokoro":
            d = MODELS / "kokoro-int8-en-v0_19"
            self.speaker = 9  # bm_george, British male
            m = s.OfflineTtsModelConfig(num_threads=4, kokoro=s.OfflineTtsKokoroModelConfig(
                model=str(d / "model.int8.onnx"), voices=str(d / "voices.bin"),
                tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")))
        else:
            d = MODELS / "vits-piper-en_GB-alan-medium"
            self.speaker = 0
            m = s.OfflineTtsModelConfig(num_threads=2, vits=s.OfflineTtsVitsModelConfig(
                model=str(d / "en_GB-alan-medium.onnx"), tokens=str(d / "tokens.txt"),
                data_dir=str(d / "espeak-ng-data")))
        self._tts = s.OfflineTts(s.OfflineTtsConfig(model=m))

    def prepare(self, text):
        a = self._tts.generate(text, sid=self.speaker, speed=self.speed)
        return np.array(a.samples, dtype=np.float32), a.sample_rate

    def play(self, clip, stop):
        import sounddevice as sd
        samples, rate = clip
        if not len(samples):
            return
        block = rate // 20
        out = sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
        out.start()
        try:
            for i in range(0, len(samples), block):
                if stop.is_set():
                    out.abort()
                    return
                part = samples[i:i + block]
                if bus.watched:
                    bus.level("voice", np.sqrt(np.mean(part ** 2)) * 5)
                out.write(part.reshape(-1, 1))
            out.stop()  # waits for the last block
        finally:
            out.close()


class MacVoice:
    """The British voice built into macOS. Needs no download."""

    def __init__(self, speed):
        self.rate = str(int(180 * speed))

    def prepare(self, text):
        return text

    def play(self, text, stop):
        p = subprocess.Popen(["say", "-v", "Daniel", "-r", self.rate, "--", text])
        while p.poll() is None:
            if stop.wait(0.05):
                p.terminate()
                p.wait()


def make_voice(cfg):
    if cfg["engine"] == "mac":
        return MacVoice(cfg["speed"])
    return NeuralVoice(cfg["engine"], cfg["speed"])


class Speech:
    """Speaks a stream of sentences in the background while the mic keeps listening."""

    def __init__(self, voice, pieces, on_sentence=None):
        self.spoken = []
        self.error = None
        self._voice, self._on = voice, on_sentence
        self._stop, self._q = threading.Event(), queue.Queue()
        self._make = threading.Thread(target=self._prepare, args=(pieces,), daemon=True)
        self._say = threading.Thread(target=self._play, daemon=True)
        self._make.start()
        self._say.start()

    def _prepare(self, pieces):
        try:
            for s in sentences(pieces):
                if self._stop.is_set():
                    break
                aloud = speakable(s)
                if re.search(r"\w", aloud):
                    self._q.put((s, self._voice.prepare(aloud)))
        except Exception as e:
            self.error = e
        finally:
            self._q.put(None)

    def _play(self):
        try:
            while (item := self._q.get()) is not None and not self._stop.is_set():
                text, clip = item
                self.spoken.append(text)
                if self._on:
                    self._on(text)
                self._voice.play(clip, self._stop)
        except Exception as e:
            self.error = self.error or e
            self._stop.set()

    @property
    def talking(self):
        return self._say.is_alive()

    def stop(self):
        self._stop.set()
        self._say.join(timeout=2)

    def wait(self):
        self._say.join()
