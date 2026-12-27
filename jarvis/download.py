"""Download the local speech models:  python -m jarvis.download"""
import tarfile

import requests

from . import config

SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
WAKE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1"
VOICES = {
    "piper": ("vits-piper-en_GB-alan-medium", "en_GB-alan-medium.onnx"),
    "miro": ("vits-piper-en_GB-miro-high", "en_GB-miro-high.onnx"),
    "southern": ("vits-piper-en_GB-southern_english_male-medium", "en_GB-southern_english_male-medium.onnx"),
    "supertonic": ("sherpa-onnx-supertonic-3-tts-int8-2026-05-11", "voice.bin"),
    "kokoro": ("kokoro-int8-en-v0_19", "model.int8.onnx"),
}


def fetch(url, dest):
    part = dest.with_name(dest.name + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total, done = int(r.headers.get("content-length", 0)), 0
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r  {dest.name}  {done * 100 // total}%", end="", flush=True)
    print()
    if total and done != total:
        raise OSError(f"{dest.name}: download was cut off, run this again")
    part.replace(dest)


def fetch_archive(url, folder, must_exist):
    if (config.MODELS / folder / must_exist).exists():
        return
    archive = config.MODELS / url.rsplit("/", 1)[1]
    fetch(url, archive)
    with tarfile.open(archive) as t:
        t.extractall(config.MODELS, filter="data")
    archive.unlink()


def main():
    cfg = config.load()
    config.MODELS.mkdir(exist_ok=True)
    for name in ("hey_jarvis_v0.1.onnx", "melspectrogram.onnx", "embedding_model.onnx"):
        if not (config.MODELS / name).exists():
            fetch(f"{WAKE}/{name}", config.MODELS / name)
    if not (config.MODELS / "silero_vad.onnx").exists():
        fetch(f"{SHERPA}/asr-models/silero_vad.onnx", config.MODELS / "silero_vad.onnx")
    w = cfg["ears"]["whisper"]
    fetch_archive(f"{SHERPA}/asr-models/sherpa-onnx-whisper-{w}.tar.bz2",
                  f"sherpa-onnx-whisper-{w}", f"{w}-tokens.txt")
    if cfg["voice"]["engine"] in VOICES:
        folder, model = VOICES[cfg["voice"]["engine"]]
        fetch_archive(f"{SHERPA}/tts-models/{folder}.tar.bz2", folder, model)
    print("All models are ready.")


if __name__ == "__main__":
    main()
