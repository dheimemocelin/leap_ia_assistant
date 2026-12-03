"""Local feminine Brazilian Portuguese speech for WhatsApp voice replies."""

import asyncio
import os
import re
import shutil
import sys
import tempfile
import wave
from pathlib import Path


class LocalKokoroVoice:
    def __init__(self, directory: str):
        self.directory = Path(directory).resolve()
        self.ffmpeg = shutil.which("ffmpeg")
        if (
            not directory
            or not self.ffmpeg
            or not all(
                (self.directory / file).is_file()
                for file in ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin")
            )
            or not (self.directory / "runtime/kokoro_onnx").is_dir()
        ):
            raise ValueError("Local Kokoro model, packages and FFmpeg are required")

    async def synthesize(self, text: str) -> bytes:
        if not 1 <= len(text.strip()) <= 1000:
            raise ValueError("Voice reply exceeds synthesis limits")
        ramdisk = Path("/dev/shm")
        with tempfile.TemporaryDirectory(
            prefix="lia-voice-", dir=ramdisk if ramdisk.is_dir() else None
        ) as folder:
            wav, ogg = Path(folder) / "voice.wav", Path(folder) / "voice.ogg"
            env = {
                **os.environ,
                "PYTHONPATH": str(self.directory / "runtime"),
                "OMP_NUM_THREADS": "2",
            }
            async with asyncio.timeout(35):
                await self._run(
                    sys.executable,
                    str(Path(__file__).resolve()),
                    str(self.directory),
                    str(wav),
                    data=text.encode(),
                    env=env,
                )
                await self._run(
                    self.ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(wav),
                    "-ac",
                    "1",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "24k",
                    str(ogg),
                )
            with ogg.open("rb") as stream:
                content = stream.read(1_000_001)
            if not content.startswith(b"OggS") or len(content) > 1_000_000:
                raise ValueError("Invalid synthesized audio")
            return content

    @staticmethod
    async def _run(*argv, data=None, env=None):
        process = await asyncio.create_subprocess_exec(
            *argv,
            env=env,
            stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await process.communicate(data)
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        if process.returncode:
            raise RuntimeError("Local voice synthesis failed")


def speech_text(text: str) -> str:
    text = re.sub(
        r"Sou a Lia, atendente da Leapmotor\.",
        "Aqui é a Lia, da Leapmotor.",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b([BC])10\b", r"\1 dez", text, flags=re.IGNORECASE)
    text = re.sub(
        r"R\$\s*(\d[\d.]*),00\b",
        lambda match: match[1].replace(".", "") + " reais",
        text,
    )
    return text


def _synthesize(directory: Path, output: Path):
    # Optional packages are isolated from the web app in the synthesis process.
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(directory / "kokoro-v1.0.int8.onnx"),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    kokoro = Kokoro.from_session(session, str(directory / "voices-v1.0.bin"))
    samples, sample_rate = kokoro.create(
        speech_text(sys.stdin.read()),
        "pf_dora",
        lang="pt-br",
        speed=0.96,
        sentence_pause=0.32,
        clause_pause=0.13,
    )
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(output), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes(pcm)


if __name__ == "__main__":
    _synthesize(Path(sys.argv[1]), Path(sys.argv[2]))
