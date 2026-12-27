"""Local Swedish speech recognition and synthesis with an Edge fallback."""

import asyncio
from io import BytesIO
import logging
import os
from pathlib import Path
import threading
from time import perf_counter
import wave

LOCAL = Path(__file__).resolve().parent.parent / "local"
STT_TIMEOUT = 35
LOG = logging.getLogger("uvicorn.error")


class SpeechBusy(RuntimeError):
    pass


def model_path(name):
    if name not in {"base", "small"}:
        raise ValueError("JARVIS_WHISPER_MODEL måste vara base eller small.")
    return LOCAL / f"whisper-{name}"


def trim_kokoro_edges(audio):
    import numpy as np

    frame_size = 480  # 20 ms at Kokoro's 24 kHz.
    frames = audio[:audio.size // frame_size * frame_size].reshape(-1, frame_size)
    if not len(frames):
        return audio
    levels = np.sqrt(np.mean(frames * frames, axis=1))
    active = np.flatnonzero(levels > levels.max() * 0.02)
    if not len(active):
        return audio
    # Keep 80 ms at each end so soft onsets and releases stay intact.
    start = max(0, (int(active[0]) - 4) * frame_size)
    end = (int(active[-1]) + 5) * frame_size
    return audio[start:end]


class SpeechServices:
    def __init__(self, path=None):
        default_model = "base" if (model_path("base") / "model.bin").is_file() else "small"
        self.model_path = Path(path) if path else model_path(os.getenv("JARVIS_WHISPER_MODEL", default_model))
        self.model = None
        self.lock = threading.Lock()
        self.kokoro_lock = threading.Lock()
        self.kokoro = None
        self.piper_lock = threading.Lock()
        self.piper = None
        self.engine = os.getenv("JARVIS_TTS_ENGINE", "edge")
        self.voice = os.getenv("JARVIS_KOKORO_VOICE", "Nils")
        if self.engine not in {"edge", "kokoro", "piper"}:
            raise ValueError("JARVIS_TTS_ENGINE måste vara edge, kokoro eller piper.")

    def transcribe(self, audio: bytes, cancelled=None) -> str:
        if not self.lock.acquire(blocking=False):
            raise SpeechBusy("Whisper arbetar fortfarande. Försök igen om en stund.")
        try:
            if cancelled and cancelled.is_set():
                return ""
            self.load_whisper()
            if cancelled and cancelled.is_set():
                return ""
            started = perf_counter()
            segments, _ = self.model.transcribe(
                BytesIO(audio), language="sv", beam_size=1, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 650, "speech_pad_ms": 250},
                condition_on_previous_text=False,
            )
            words = []
            for segment in segments:
                if cancelled and cancelled.is_set():
                    return ""
                words.append(segment.text.strip())
            LOG.info("Whisper decode and inference: %.0f ms", (perf_counter() - started) * 1000)
            return " ".join(words).strip()
        finally:
            self.lock.release()

    def load_whisper(self):
        if self.model is not None:
            return
        if not (self.model_path / "model.bin").is_file():
            raise RuntimeError("Lokal Whisper-modell saknas. Följ installationsguiden.")
        started = perf_counter()
        from faster_whisper import WhisperModel

        self.model = WhisperModel(
            str(self.model_path), device="cpu", compute_type="int8",
            cpu_threads=4, local_files_only=True,
        )
        LOG.info("Whisper import and model load: %.0f ms", (perf_counter() - started) * 1000)

    def warm_whisper(self):
        with self.lock:
            self.load_whisper()

    def synthesize_kokoro(self, text):
        if not self.kokoro_lock.acquire(blocking=False):
            raise SpeechBusy("Kokoro arbetar fortfarande.")
        try:
            import soundfile
            import torch
            from kokoro_sv import SwedishKokoro

            if self.kokoro is None:
                torch.set_num_threads(4)
                self.kokoro = SwedishKokoro(voices_repo="Joakim/kokoro-sv-voices", device="cpu")
            audio = self.kokoro.synthesize(text, voice=self.voice)
            if not audio.size:
                raise RuntimeError("Kokoro gav inget ljud.")
            output = BytesIO()
            soundfile.write(output, trim_kokoro_edges(audio), 24000, format="WAV")
            return output.getvalue()
        finally:
            self.kokoro_lock.release()

    def synthesize_piper(self, text):
        if not self.piper_lock.acquire(blocking=False):
            raise SpeechBusy("Piper arbetar fortfarande.")
        try:
            if self.piper is None:
                from piper import PiperVoice

                path = LOCAL / "piper-model" / "sv_SE-nst-medium.onnx"
                self.piper = PiperVoice.load(path)
            output = BytesIO()
            with wave.open(output, "wb") as wav:
                self.piper.synthesize_wav(text, wav)
            return output.getvalue()
        finally:
            self.piper_lock.release()

    def synthesize_local(self, text):
        if self.engine == "piper":
            return self.synthesize_piper(text)
        return self.synthesize_kokoro(text)

    async def render(self, text):
        if self.engine != "edge":
            try:
                audio = await asyncio.wait_for(asyncio.to_thread(self.synthesize_local, text), 12)
                return audio, "audio/wav"
            except Exception as error:
                LOG.warning("%s to Edge fallback (%s)", self.engine, type(error).__name__)
        return await self.speak(text), "audio/mpeg"

    async def speak(self, text: str) -> bytes:
        import edge_tts

        async def synthesize():
            audio = bytearray()
            async for chunk in edge_tts.Communicate(text, "sv-SE-MattiasNeural").stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
                    if len(audio) > 8_000_000:
                        raise RuntimeError("Ljudsvaret är för stort.")
            if not audio:
                raise RuntimeError("Rösttjänsten gav inget ljud.")
            return bytes(audio)

        return await asyncio.wait_for(synthesize(), timeout=15)


def download_model(name="base"):
    from faster_whisper.utils import download_model as download

    path = model_path(name)
    path.mkdir(parents=True, exist_ok=True)
    download(name, output_dir=str(path))
