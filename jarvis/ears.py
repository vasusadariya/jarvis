"""Microphone, wake word, end-of-sentence detection and speech-to-text."""
import queue
import re
import time

import numpy as np

from .config import MODELS
from .hud import bus

RATE = 16000
FRAME = 1280  # 80 ms, the size the wake word model expects
QUICK = 0.3  # seconds of silence after which he takes a first look at what was said
TAIL = int(0.12 * RATE)
LEAD_IN = int(0.3 * RATE)  # audio kept from just before speech was detected
NOISE = {"the", "a", "you", "uh", "um", "hmm", "oh", "so", "and", "i", "bye"}  # what Whisper invents from noise

# How Whisper tends to spell "Jarvis"
NAME = r"(?:jarvis|jarviss|jarvish|jarves|jarvas|jarvice|jarvi|jarbis|jervis|javis|jovis|jarvus|jarvies|jarvin|jarvins|garvis|charvis|travis)"
# "I built Jarvis" talks about him, not to him.
_MENTION = re.compile(rf"\b(?:is|was|about|of|named|called|the|this|that|my|your|a|an|with|like|built|made|build|to|and|from|for|using|use)\s+{NAME}\W*$", re.I)
_FIRST = re.compile(rf"^\W*(?:(?:hey|hi|hello|okay|ok|yo|oh|so|um|now|please|wake up|good (?:morning|afternoon|evening|night))\W+){{0,2}}{NAME}\b(?!'s)", re.I)
_LAST = re.compile(rf"\b{NAME}\W*$", re.I)


def addressed(raw):
    """Was this sentence said to Jarvis? Returns (yes or no, the sentence without his name)."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", raw.strip()) if p]
    if not any(_FIRST.search(p) or (_LAST.search(p) and not _MENTION.search(p)) for p in parts):
        return False, ""
    text = re.sub(rf"[\s,]*\b{NAME}\b[\s,]*(?=[.!?]|$)", "", raw, flags=re.I)  # "wake up, Jarvis." -> "wake up."
    text = re.sub(rf"\b{NAME}\b[\s,]*", "", text, flags=re.I)
    text = re.sub(r"^\W*(?:hey|okay|ok)\b\W*", "", text, flags=re.I)
    if re.fullmatch(r"\W*bye\W*", text, re.I):
        return True, "goodbye"  # alone it counts as noise, but not next to his name
    return True, clean(text)


class Mic:
    def __init__(self, device=None):
        import sounddevice as sd
        self._q = queue.Queue()
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16",
                                      blocksize=FRAME, device=device, callback=self._cb)
        self._stream.start()

    def _cb(self, data, frames, t, status):
        self._q.put(data[:, 0].copy())
        if bus.watched:
            bus.level("mic", np.sqrt(np.mean((data[:, 0] / 32768.0) ** 2)) * 6)

    def read(self):
        try:
            return self._q.get(timeout=3)
        except queue.Empty:
            raise RuntimeError("The microphone stopped sending audio. Was it unplugged?") from None

    def flush(self):
        """Forget audio already captured, such as Jarvis's own voice."""
        while not self._q.empty():
            self._q.get_nowait()

    def close(self):
        self._stream.close()


class WakeWord:
    def __init__(self, threshold):
        from openwakeword.model import Model
        self.threshold = threshold
        self._m = Model(wakeword_models=[str(MODELS / "hey_jarvis_v0.1.onnx")],
                        inference_framework="onnx",
                        melspec_model_path=str(MODELS / "melspectrogram.onnx"),
                        embedding_model_path=str(MODELS / "embedding_model.onnx"))

    def heard(self, frame) -> bool:
        if max(self._m.predict(frame).values()) >= self.threshold:
            self.reset()
            return True
        return False

    def reset(self):
        self._m.reset()
        # reset() keeps old audio features, so push them out with silence or it can fire twice.
        for _ in range(20):
            self._m.predict(np.zeros(FRAME, dtype=np.int16))


class Listener:
    """Records one spoken sentence."""

    def __init__(self, end_silence, max_seconds=30):
        import sherpa_onnx
        self.max_seconds, self.end_silence = max_seconds, end_silence
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = str(MODELS / "silero_vad.onnx")
        c.silero_vad.min_silence_duration = min(QUICK, end_silence)
        c.silero_vad.min_speech_duration = 0.1
        c.silero_vad.max_speech_duration = max_seconds
        c.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
        self._window = c.silero_vad.window_size

    def _feed(self, buf):
        """Give the detector whole windows and return what is left over."""
        while len(buf) >= self._window:
            self._vad.accept_waveform(buf[:self._window])
            buf = buf[self._window:]
        return buf

    def _settle(self, mic, heard, buf, dropped, patience, on_frame=None):
        """Called when speech has paused. Waits just long enough to be sure that the user has finished, and returns the audio.
        patience(audio) says how many seconds of silence this sentence needs: few if it is clearly complete, more if it trails off."""
        start = None
        while True:
            while not self._vad.empty():
                seg = self._vad.front
                if start is None:
                    # The detector clips soft first sounds, so take a little extra from before it.
                    start = max(0, seg.start - dropped - LEAD_IN)
                end = seg.start - dropped + len(seg.samples)
                self._vad.pop()
            sound = np.concatenate(heard)
            audio = sound[start:end + TAIL]
            if len(audio) >= self.max_seconds * RATE:
                return audio
            need = (patience(audio) if patience else self.end_silence) * RATE
            total = len(sound)
            while self._vad.empty() and (total - end < need or self._vad.is_speech_detected()):
                frame = mic.read()
                if on_frame:
                    on_frame(frame)
                total += len(frame)
                heard.append(frame.astype(np.float32) / 32768)
                buf = self._feed(np.concatenate([buf, heard[-1]]))
            if self._vad.empty():
                return audio

    def record(self, mic, wait, patience=None):
        """Audio of the next sentence, or None if nobody speaks within `wait` seconds."""
        self._vad.reset()
        buf, heard = np.zeros(0, dtype=np.float32), []
        elapsed, started = 0.0, False
        while True:
            frame = mic.read()
            elapsed += len(frame) / RATE
            heard.append(frame.astype(np.float32) / 32768)
            buf = self._feed(np.concatenate([buf, heard[-1]]))
            if not self._vad.empty():
                return self._settle(mic, heard, buf, 0, patience)
            started = started or self._vad.is_speech_detected()
            if (not started and elapsed > wait) or elapsed > wait + self.max_seconds + 5:
                return None

    def overhear(self, mic, wake, on_wake, stop=lambda: False, patience=None):
        """Wait, for hours if need be, for the next sentence. Returns (audio, wake word heard).
        Audio is None when the wake word came alone and the detector caught no sentence.
        Returns (None, False) when stop() is true and nobody is speaking."""
        while True:
            self._vad.reset()
            buf, heard = np.zeros(0, dtype=np.float32), []
            total = dropped = 0
            woke = []

            def listen(frame):
                if not woke and wake.heard(frame):
                    woke.append(total)
                    on_wake()
            while woke or total < 600 * RATE:  # start afresh now and then, so counters stay small
                frame = mic.read()
                total += len(frame)
                listen(frame)
                heard.append(frame.astype(np.float32) / 32768)
                buf = self._feed(np.concatenate([buf, heard[-1]]))
                if not self._vad.empty():
                    audio = self._settle(mic, heard, buf, dropped, patience and (lambda a: patience(a, bool(woke))), listen)
                    return audio, bool(woke)
                if self._vad.is_speech_detected():
                    continue
                if woke and total - woke[0] > RATE:
                    return None, True
                if not woke and stop():
                    return None, False
                while len(heard) > 2 * RATE // FRAME:  # silence is not kept
                    dropped += len(heard.pop(0))


class Transcriber:
    def __init__(self, size):
        import sherpa_onnx
        d = MODELS / f"sherpa-onnx-whisper-{size}"
        self._r = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / f"{size}-encoder.int8.onnx"),
            decoder=str(d / f"{size}-decoder.int8.onnx"),
            tokens=str(d / f"{size}-tokens.txt"), num_threads=4)

    def text(self, audio) -> str:
        return clean(self.raw(audio))

    def raw(self, audio) -> str:
        s = self._r.create_stream()
        # Two seconds of silence at the end. With none or only half a second, Whisper mishears or loops on
        # short phrases ("Good good good"). Measured on 77 clips: 74, 65 and 77 right for 0, 0.5 and 2 seconds.
        s.accept_waveform(RATE, np.concatenate([audio, np.zeros(2 * RATE, dtype=np.float32)]))
        self._r.decode_stream(s)
        return s.result.text.strip()


def clean(text: str) -> str:
    """Drop noise tags like [BLANK_AUDIO] and a leading wake phrase."""
    text = re.sub(r"\[[^\]]*(?:\]|$)|\([^)]*(?:\)|$)", " ", text)  # Whisper sometimes leaves the tag open
    text = re.sub(rf"^\W*(?:(?:hey|hi|okay|ok)[\s,]+)?{NAME}\b\W*", "", text.strip(), flags=re.I)
    text = " ".join(text.split())
    # Whisper can loop on very short audio: "Goodbye Goodbye Goodbye" -> "Goodbye"
    text = re.sub(r"^(\w.*?)(?:[\s,.!?]+\1)+([.!?]*)$", r"\1\2", text, flags=re.I)
    if text.lower().strip(" .,!?") in NOISE:
        return ""
    return text if re.search(r"\w", text) else ""


def wait_quiet(mic, seconds=0.25):
    """Let the speaker's echo die away before listening again."""
    time.sleep(seconds)
    mic.flush()
