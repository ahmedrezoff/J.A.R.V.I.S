"""
audio_engine.py
---------------
All audio I/O for JARVIS.
  - Wake word detection  : openwakeword + pyaudio
  - Voice recording      : SpeechRecognition
  - Transcription        : Groq Whisper API
  - Text-to-speech       : edge-tts (async, non-blocking)
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Generator

import numpy as np
import pyaudio
import speech_recognition as sr
import edge_tts
from dotenv import load_dotenv
from groq import Groq
from openwakeword.model import Model as WakeWordModel

load_dotenv()
logger = logging.getLogger(__name__)

_OWW_SAMPLE_RATE: int  = 16_000
_OWW_CHUNK_SIZE: int   = 1_280
_OWW_CHANNELS: int     = 1
_OWW_FORMAT: int       = pyaudio.paInt16
_RECORD_PHRASE_LIMIT: int = 5

_WHISPER_MODEL: str    = "whisper-large-v3"
_TTS_VOICE: str        = "en-US-GuyNeural"
_TTS_TEMP_PREFIX: str  = "tts_out_"
_MIC_DEVICE_INDEX: int | None = 1


class AudioEngine:

    def __init__(
        self,
        groq_api_key: str | None = None,
        wake_word_model: str = "hey_jarvis",
        tts_voice: str = _TTS_VOICE,
        detection_threshold: float = 0.5,
    ) -> None:
        self._groq_client          = Groq(api_key=groq_api_key or os.getenv("GROQ_API_KEY"))
        self._wake_word_model_name = wake_word_model
        self._tts_voice            = tts_voice
        self._detection_threshold  = detection_threshold

        self._pyaudio:   pyaudio.PyAudio | None = None
        self._oww_model: WakeWordModel   | None = None

        self._tts_lock          = asyncio.Lock()
        self._tts_speaking      = threading.Event()  # mutes wake loop during TTS
        self._recording_active  = threading.Event()  # mutes wake loop during recording

        logger.info(
            "AudioEngine ready  |  model=%s  threshold=%.2f  voice=%s  mic_id=%s",
            wake_word_model, detection_threshold, tts_voice, _MIC_DEVICE_INDEX,
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def listen_for_wake_word(self) -> Generator[None, None, None]:
        """
        Infinite generator. Yields once per confirmed wake-word detection.
        Runs in a single persistent daemon thread (see main.py).
        Automatically mutes itself during TTS playback and recording
        so the assistant never re-triggers on its own voice or your command.
        """
        self._ensure_pyaudio()
        self._ensure_oww_model()
        stream = self._open_input_stream()
        logger.info("Mic open — listening for '%s'", self._wake_word_model_name)

        try:
            while True:
                # Mute during TTS or while recording — drain frames silently
                if self._tts_speaking.is_set() or self._recording_active.is_set():
                    try:
                        stream.read(_OWW_CHUNK_SIZE, exception_on_overflow=False)
                    except OSError:
                        pass
                    continue

                try:
                    raw = stream.read(_OWW_CHUNK_SIZE, exception_on_overflow=False)
                except OSError as exc:
                    logger.warning("Stream read error (skipping frame): %s", exc)
                    continue

                audio_frame = np.frombuffer(raw, dtype=np.int16)
                self._oww_model.predict(audio_frame)

                scores = self._oww_model.prediction_buffer
                confidence = max(
                    (v[-1] for v in scores.values() if len(v)),
                    default=0.0,
                )

                if confidence >= self._detection_threshold:
                    logger.info("Wake word detected!  confidence=%.3f", confidence)
                    self._drain_stream(stream)
                    yield

        finally:
            self._close_stream(stream)
            logger.info("Mic stream closed.")

    def record_and_transcribe(self) -> str:
        """Record speech then transcribe via Groq Whisper. Returns text or ''."""
        audio_data = self._record_audio()
        if audio_data is None:
            return ""
        return self._transcribe(audio_data)

    async def speak(self, text: str) -> None:
        """Async TTS — serialised, non-blocking, self-muting."""
        if not text.strip():
            return
        async with self._tts_lock:
            self._tts_speaking.set()
            try:
                await self._synthesise_and_play(text)
            except Exception as exc:
                logger.error("TTS error: %s", exc)
            finally:
                self._tts_speaking.clear()

    def shutdown(self) -> None:
        if self._pyaudio is not None:
            try:
                self._pyaudio.terminate()
                logger.info("PyAudio released.")
            except Exception:
                pass
            finally:
                self._pyaudio = None

    # ── Private — init ────────────────────────────────────────────────────────

    def _ensure_pyaudio(self) -> None:
        if self._pyaudio is None:
            self._pyaudio = pyaudio.PyAudio()

    def _ensure_oww_model(self) -> None:
        if self._oww_model is None:
            logger.info("Loading wake-word model: %s", self._wake_word_model_name)
            self._oww_model = WakeWordModel(
                wakeword_models=[self._wake_word_model_name],
                inference_framework="onnx",
            )

    # ── Private — stream management ───────────────────────────────────────────

    def _open_input_stream(self) -> pyaudio.Stream:
        assert self._pyaudio is not None
        kwargs = dict(
            rate=_OWW_SAMPLE_RATE,
            channels=_OWW_CHANNELS,
            format=_OWW_FORMAT,
            input=True,
            frames_per_buffer=_OWW_CHUNK_SIZE,
        )
        if _MIC_DEVICE_INDEX is not None:
            kwargs["input_device_index"] = _MIC_DEVICE_INDEX
        return self._pyaudio.open(**kwargs)

    @staticmethod
    def _close_stream(stream: pyaudio.Stream) -> None:
        try:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
        except Exception:
            pass

    @staticmethod
    def _drain_stream(stream: pyaudio.Stream, frames: int = 5) -> None:
        for _ in range(frames):
            try:
                stream.read(_OWW_CHUNK_SIZE, exception_on_overflow=False)
            except OSError:
                break

    # ── Private — recording ───────────────────────────────────────────────────

    def _record_audio(self) -> sr.AudioData | None:
        recognizer = sr.Recognizer()
        recognizer.dynamic_energy_threshold = True

        try:
            mic_kwargs = {"sample_rate": _OWW_SAMPLE_RATE}
            if _MIC_DEVICE_INDEX is not None:
                mic_kwargs["device_index"] = _MIC_DEVICE_INDEX

            with sr.Microphone(**mic_kwargs) as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.3)
                logger.info("Recording (up to %ds)...", _RECORD_PHRASE_LIMIT)

                # ← Signal the wake-word loop to mute itself now
                self._recording_active.set()
                try:
                    audio = recognizer.listen(
                        source,
                        timeout=3,
                        phrase_time_limit=_RECORD_PHRASE_LIMIT,
                    )
                finally:
                    self._recording_active.clear()

            logger.info("Recording complete.")
            return audio

        except sr.WaitTimeoutError:
            logger.warning("No speech detected within timeout.")
            self._recording_active.clear()
            return None
        except Exception as exc:
            logger.error("Recording error: %s", exc)
            self._recording_active.clear()
            return None

    # ── Private — transcription ───────────────────────────────────────────────

    def _transcribe(self, audio_data: sr.AudioData) -> str:
        wav_bytes = audio_data.get_wav_data(convert_rate=16_000, convert_width=2)
        wav_file  = io.BytesIO(wav_bytes)
        wav_file.name = "audio.wav"

        try:
            logger.info("Transcribing via Groq Whisper...")
            response = self._groq_client.audio.transcriptions.create(
                file=wav_file,
                model=_WHISPER_MODEL,
                response_format="text",
                language="en",
            )
            transcript: str = (
                response.strip()
                if isinstance(response, str)
                else response.text.strip()
            )
            logger.info("Transcript → %r", transcript)
            return transcript

        except Exception as exc:
            logger.error("Transcription error: %s", exc)
            return ""

    # ── Private — TTS ─────────────────────────────────────────────────────────

    async def _synthesise_and_play(self, text: str) -> None:
        with tempfile.NamedTemporaryFile(
            suffix=".mp3", prefix=_TTS_TEMP_PREFIX, delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)

        try:
            communicate = edge_tts.Communicate(text=text, voice=self._tts_voice)
            await communicate.save(str(tmp_path))
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._play_mp3, tmp_path)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    @staticmethod
    def _play_mp3(path: Path) -> None:
        """
        Play an MP3 using pygame — no ffmpeg required, works natively on Windows.
        Run `pip install pygame` once if not already installed.
        """
        try:
            import pygame
            pygame.mixer.init()
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.play()
            import time
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
            pygame.mixer.quit()
        except ImportError:
            logger.error("pygame not installed. Run: pip install pygame")
        except Exception as exc:
            logger.error("Playback error: %s", exc)