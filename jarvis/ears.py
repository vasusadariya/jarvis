"""Microphone, wake word, end-of-sentence detection and speech-to-text."""
import queue
import re
import time

import numpy as np

from .config import MODELS

RATE = 16000
FRAME = 1280  # 80 ms, the size the wake word model expects
LEAD_IN = int(0.3 * RATE)  # audio kept from just before speech was detected
NOISE = {"the", "a", "you", "uh", "um", "hmm", "oh", "so", "and", "i", "bye"}  # what Whisper invents from noise


class Mic:
    def __init__(self, device=None):
        import sounddevice as sd
        self._q = queue.Queue()
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16",
                                      blocksize=FRAME, device=device, callback=self._cb)
        self._stream.start()

    def _cb(self, data, frames, t, status):
        self._q.put(data[:, 0].copy())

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
        self.max_seconds = max_seconds
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = str(MODELS / "silero_vad.onnx")
        c.silero_vad.min_silence_duration = end_silence
        c.silero_vad.min_speech_duration = 0.2
        c.silero_vad.max_speech_duration = max_seconds
        c.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
        self._window = c.silero_vad.window_size

    def record(self, mic, wait):
        """Audio of the next sentence, or None if nobody speaks within `wait` seconds."""
        self._vad.reset()
        buf = np.zeros(0, dtype=np.float32)
        heard = []  # everything since listening began
        elapsed, started = 0.0, False
        while True:
            frame = mic.read()
            elapsed += len(frame) / RATE
            heard.append(frame.astype(np.float32) / 32768)
            buf = np.concatenate([buf, heard[-1]])
            while len(buf) >= self._window:
                self._vad.accept_waveform(buf[:self._window])
                buf = buf[self._window:]
            if not self._vad.empty():
                seg = self._vad.front
                # The detector clips soft first sounds, so take a little extra from before it.
                begin = max(0, seg.start - LEAD_IN)
                return np.concatenate(heard)[begin:seg.start + len(seg.samples)]
            started = started or self._vad.is_speech_detected()
            if (not started and elapsed > wait) or elapsed > wait + self.max_seconds + 5:
                return None


class Transcriber:
    def __init__(self, size):
        import sherpa_onnx
        d = MODELS / f"sherpa-onnx-whisper-{size}"
        self._r = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / f"{size}-encoder.int8.onnx"),
            decoder=str(d / f"{size}-decoder.int8.onnx"),
            tokens=str(d / f"{size}-tokens.txt"), num_threads=4)

    def text(self, audio) -> str:
        s = self._r.create_stream()
        s.accept_waveform(RATE, np.concatenate([audio, np.zeros(RATE // 2, dtype=np.float32)]))
        self._r.decode_stream(s)
        return clean(s.result.text)


def clean(text: str) -> str:
    """Drop noise tags like [BLANK_AUDIO] and a leading wake phrase."""
    text = re.sub(r"\[[^\]]*(?:\]|$)|\([^)]*(?:\)|$)", " ", text)  # Whisper sometimes leaves the tag open
    text = re.sub(r"^\W*(?:(?:hey|hi|okay|ok)[\s,]+)?(?:jarvis|travis)\b\W*", "", text.strip(), flags=re.I)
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
