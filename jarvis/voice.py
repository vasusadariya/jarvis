"""Text-to-speech that starts on the first sentence and can be cut off."""
import queue
import re
import subprocess
import threading
import time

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


def sentences(chunks, quick=False):
    """Turn a stream of text pieces into whole sentences. With quick, the first piece may be just an opening clause,
    so that he starts speaking while the rest is still being written."""
    buf, first = "", quick
    for c in chunks:
        buf += c
        if first:
            # Only where enough follows, so that a closing ", sir" is never left on its own.
            m = re.match(r"[^.!?\n]{16,}?[a-z\d][,;:]\s(?=[^\s.!?]+ [^\s.!?]+ \S)", buf)
            if m:
                yield m[0].strip()
                buf, first = buf[m.end():], False
        start = 0
        for m in re.finditer(r"[.!?][\"')\]]*\s+|\n+", buf):
            piece = buf[start:m.end()].strip()
            if _ABBR.search(piece) or re.fullmatch(r"\d+\.", piece):
                continue
            if piece:
                yield piece
                first = False
            start = m.end()
        buf = buf[start:]
    if buf.strip():
        yield buf.strip()


def room(rate):
    """The echo of a voice coming from good speakers in the walls: a few quiet reflections and a short tail."""
    out = np.zeros(int(rate * 0.18))
    for ms, loud in ((11, 0.16), (19, 0.11), (31, 0.08), (47, 0.05)):
        out[int(rate * ms / 1000)] += loud
    n = np.arange(len(out))
    out += np.random.default_rng(7).normal(0, 1, len(out)) * np.exp(-n / (rate * 0.035)) * 0.006 * (n > rate * 0.01)
    out[0] = 1
    return out


class NeuralVoice:
    """A voice model run on this Mac."""

    def __init__(self, engine, speed, speaker=None, effect=False):
        import sherpa_onnx as s

        from .download import VOICES
        folder, model = VOICES[engine]
        d = MODELS / folder
        self.speed, self.engine, self._room = speed, engine, {} if effect else None
        self.speaker = speaker if speaker is not None else {"kokoro": 9, "supertonic": 9}.get(engine, 0)
        if engine == "kokoro":
            m = s.OfflineTtsModelConfig(num_threads=4, kokoro=s.OfflineTtsKokoroModelConfig(
                model=str(d / model), voices=str(d / "voices.bin"),
                tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")))
        elif engine == "supertonic":
            m = s.OfflineTtsModelConfig(num_threads=2, supertonic=s.OfflineTtsSupertonicModelConfig(
                **{k: str(d / f"{k}.int8.onnx") for k in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")},
                tts_json=str(d / "tts.json"), unicode_indexer=str(d / "unicode_indexer.bin"), voice_style=str(d / model)))
        else:
            m = s.OfflineTtsModelConfig(num_threads=2, vits=s.OfflineTtsVitsModelConfig(
                model=str(d / model), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")))
        self._tts = s.OfflineTts(s.OfflineTtsConfig(model=m))
        self._lock = threading.Lock()
        self._wanted = 0.0  # when he last had something real to say or hear
        self._closed = False
        self._ready = {}  # sentences made in advance, as small whole numbers to save memory

    def rehearse(self, lines):
        """Make often used lines in the background, so that they play without a pause. Fast voices need no rehearsal."""
        if self.engine not in ("supertonic", "kokoro"):
            return

        def work():
            for line in lines:
                for s in sentences([line], quick=True):
                    s = speakable(s)
                    while time.time() - self._wanted < 4 and not self._closed:
                        time.sleep(0.2)  # real speech goes first
                    if self._closed:
                        return
                    if s not in self._ready:
                        self._make(s)
        threading.Thread(target=work, daemon=True).start()

    def rest(self):
        """Stop working in the background for a moment, because the user is speaking."""
        self._wanted = time.time()

    def close(self):
        self._closed = True
        self._lock.acquire(timeout=3)  # let the line being made finish, or the model complains on the way out

    def prepare(self, text):
        self.rest()
        return self._make(text)

    def _make(self, text):
        if text in self._ready:
            x, rate = self._ready[text]
            return x.astype(np.float32) / 32767, rate
        with self._lock:
            if self.engine == "supertonic":
                import sherpa_onnx
                g = sherpa_onnx.GenerationConfig()
                g.sid, g.num_steps, g.speed = self.speaker, 6, self.speed
                g.extra["lang"] = "en"
                a = self._tts.generate(text, g)
            else:
                a = self._tts.generate(text, sid=self.speaker, speed=self.speed)
        x = np.array(a.samples, dtype=np.float32)
        if self._room is not None and len(x):
            from scipy.signal import fftconvolve
            if a.sample_rate not in self._room:
                self._room[a.sample_rate] = room(a.sample_rate)
            x = fftconvolve(x, self._room[a.sample_rate]).astype(np.float32)
        if len(x):  # some voices are recorded far more quietly than others
            x *= min(5.0, 0.8 / max(1e-4, float(np.abs(x).max())))
        if self.engine in ("supertonic", "kokoro") and len(text) < 60:  # he may well say it again
            if len(self._ready) > 400:
                self._ready.pop(next(iter(self._ready)))
            self._ready[text] = ((x * 32767).astype(np.int16), a.sample_rate)
        return x, a.sample_rate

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
    return NeuralVoice(cfg["engine"], cfg["speed"], cfg.get("speaker"), cfg.get("room", True))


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
            for s in sentences(pieces, quick=True):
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
