"""Optional CPU-only Korean recognition. Run this module once to prepare its model."""

from importlib.util import find_spec
from io import BytesIO
from os import cpu_count
from pathlib import Path

MODEL_REPO = "Systran/faster-whisper-base"
MODEL_REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
AUDIO_CONTENT_TYPES = frozenset(("audio/webm", "audio/ogg", "audio/mp4"))
MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_AUDIO_SECONDS = 25
SAMPLE_RATE = 16_000


class SpeechError(Exception):
    """A user-facing problem with a recorded utterance."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def model_path(*, local_only: bool) -> Path:
    from huggingface_hub import snapshot_download

    path = Path(snapshot_download(
        MODEL_REPO, revision=MODEL_REVISION, allow_patterns=MODEL_FILES,
        local_files_only=local_only, token=False,
    ))
    if any(not (path / name).is_file() for name in MODEL_FILES):
        raise FileNotFoundError("The Korean model download is incomplete.")
    return path


def installed_korean_speech() -> "KoreanSpeech | None":
    if find_spec("faster_whisper") is None:
        return None
    try:
        from huggingface_hub.errors import LocalEntryNotFoundError
    except ImportError:
        return None

    try:
        return KoreanSpeech(model_path(local_only=True))
    except (LocalEntryNotFoundError, OSError):
        return None


def decode_recording(recording: bytes):
    import av
    import numpy as np

    samples = []
    count = 0
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def collect(frames):
        nonlocal count
        for frame in frames:
            count += frame.samples
            if count > MAX_AUDIO_SECONDS * SAMPLE_RATE:
                raise SpeechError("한 번에 25초 이내로 말해 주세요.", 413)
            samples.append(frame.to_ndarray().reshape(-1))

    try:
        with av.open(BytesIO(recording)) as container:
            if not container.streams.audio:
                raise SpeechError("녹음에서 음성을 찾을 수 없어요.")
            for frame in container.decode(audio=0):
                collect(resampler.resample(frame))
            collect(resampler.resample(None))
    except av.error.FFmpegError as error:
        raise SpeechError("녹음한 음성을 읽을 수 없어요. 다시 말해 주세요.") from error
    if not samples:
        raise SpeechError("녹음된 음성이 없어요. 버튼을 누른 채 말해 주세요.")
    return np.concatenate(samples).astype(np.float32) / 32768.0


class KoreanSpeech:
    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self.model = None

    def prepare(self) -> None:
        if self.model is None:
            from faster_whisper import WhisperModel
            import onnxruntime

            onnxruntime.disable_telemetry_events()
            self.model = WhisperModel(
                str(self.model_dir), device="cpu", compute_type="int8",
                cpu_threads=min(4, cpu_count() or 1), local_files_only=True,
            )

    def transcribe(self, recording: bytes) -> str:
        audio = decode_recording(recording)
        self.prepare()
        segments, _ = self.model.transcribe(
            audio, language="ko", beam_size=3, vad_filter=True, condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if not text:
            raise SpeechError("한국어 문장을 인식하지 못했어요. 버튼을 누른 채 다시 말해 주세요.")
        return text


if __name__ == "__main__":
    if find_spec("faster_whisper") is None:
        raise SystemExit("Run python -m pip install -r v2/requirements-korean.txt first.")
    print("Preparing the Korean Whisper model on this computer…", flush=True)
    KoreanSpeech(model_path(local_only=False)).prepare()
    print("Korean recognition is ready. Start StackChan V2 with python -m v2.")
