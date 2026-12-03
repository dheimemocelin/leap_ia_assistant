"""Local transcription for already validated WhatsApp audio."""

import asyncio
import re
import shutil
import tempfile
from pathlib import Path

from app.channels.audio import AudioError, AudioFile


class LocalWhisperSpeechToText:
    def __init__(self, executable: str, model_path: str, *, timeout: float):
        self.executable = Path(executable).resolve()
        self.model_path = Path(model_path).resolve()
        if (
            not executable
            or not self.executable.is_file()
            or not model_path
            or not self.model_path.is_file()
        ):
            raise ValueError("Local Whisper binary and model are required")
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise ValueError("FFmpeg is required for local Whisper")
        self.ffmpeg = ffmpeg
        self.timeout = timeout

    async def transcribe(self, audio: AudioFile) -> str:
        ramdisk = Path("/dev/shm")
        with tempfile.TemporaryDirectory(
            prefix="lia-stt-", dir=ramdisk if ramdisk.is_dir() else None
        ) as folder:
            wave_path = Path(folder) / "voice.wav"
            output = Path(folder) / "transcript"
            try:
                async with asyncio.timeout(self.timeout):
                    await self._run(
                        self.ffmpeg,
                        "-nostdin",
                        "-v",
                        "error",
                        "-protocol_whitelist",
                        "pipe",
                        "-f",
                        "ogg" if audio.mime == "audio/ogg" else "wav",
                        "-i",
                        "pipe:0",
                        "-map",
                        "0:a:0",
                        "-t",
                        str(audio.duration + 0.25),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-c:a",
                        "pcm_s16le",
                        str(wave_path),
                        content=audio.content,
                    )
                    # Each encoder step covers 20 ms. Leave padding for short clips.
                    context = "512" if audio.duration <= 4 else "0"
                    await self._run(
                        str(self.executable),
                        "-m",
                        str(self.model_path),
                        "-f",
                        str(wave_path),
                        "-l",
                        "pt",
                        "-t",
                        "2",
                        "-ng",
                        "--audio-ctx",
                        context,
                        "-otxt",
                        "-of",
                        str(output),
                    )
            except TimeoutError:
                raise AudioError("stt_timeout") from None
            try:
                with output.with_suffix(".txt").open("rb") as transcript:
                    raw = transcript.read(16_001)
                if len(raw) > 16_000:
                    raise AudioError("stt_response_size")
                text = re.sub(r"\[[^\]\n]*\]", "", raw.decode("utf-8"))
                text = " ".join(text.split())
            except (OSError, UnicodeError):
                raise AudioError("stt_invalid_response") from None
            if not text:
                raise AudioError("no_speech")
            if len(text) > 4000:
                raise AudioError("empty_or_oversize_transcript")
            return text

    @staticmethod
    async def _run(*argv: str, content: bytes | None = None):
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE
                if content is not None
                else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            raise AudioError("stt_connection_error") from None
        try:
            await process.communicate(content)
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        if process.returncode:
            raise AudioError("stt_provider_error")
