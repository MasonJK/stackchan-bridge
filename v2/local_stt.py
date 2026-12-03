"""Optional Korean recognition. Recordings are decoded in memory and are not written."""

from importlib.util import find_spec
from io import BytesIO
from os import cpu_count, environ, pathsep
from pathlib import Path

from .stt_config import (
    BASE_REVISION, CUDA_UNAVAILABLE, MODEL_REPOS, SttSettings,
)

MODEL_REPO = MODEL_REPOS["base"]
MODEL_REVISION = BASE_REVISION
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
AUDIO_CONTENT_TYPES = frozenset(("audio/webm", "audio/ogg", "audio/mp4"))
MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_AUDIO_SECONDS = 25
SAMPLE_RATE = 16_000
CUDA_PACKAGES = ("nvidia.cublas", "nvidia.cudnn", "nvidia.cuda_nvrtc")


class SpeechError(Exception):
    """A user-facing problem with a recorded utterance."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def model_revision(settings: SttSettings) -> str | None:
    if settings.model == "base":
        return MODEL_REVISION
    return None


def model_path(settings: SttSettings | None = None, *, local_only: bool) -> Path:
    from huggingface_hub import snapshot_download

    settings = settings or SttSettings()
    path = Path(snapshot_download(
        MODEL_REPOS[settings.model], revision=model_revision(settings),
        allow_patterns=("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"),
        local_files_only=local_only, token=False,
    ))
    if not (path / "model.bin").is_file():
        raise FileNotFoundError("The Korean model download is incomplete.")
    return path


def installed_korean_speech(settings: SttSettings | None = None) -> "KoreanSpeech | None":
    settings = settings or SttSettings()
    if settings.backend == "remote" or find_spec("faster_whisper") is None:
        return None
    try:
        from huggingface_hub.errors import LocalEntryNotFoundError
    except ImportError:
        return None
    try:
        return KoreanSpeech(model_path(settings, local_only=True), settings)
    except (LocalEntryNotFoundError, OSError, ValueError):
        return None


def expose_cuda_libraries() -> bool:
    """Make pip-installed CUDA 12 libraries visible to CTranslate2. Returns whether any were found."""
    directories = []
    for name in CUDA_PACKAGES:
        spec = find_spec(name)
        if spec is None or not spec.submodule_search_locations:
            continue
        root = Path(list(spec.submodule_search_locations)[0])
        for candidate in (root / "bin", root / "lib", root.parent / "bin"):
            if candidate.is_dir():
                directories.append(str(candidate))
    if not directories:
        return False
    unique = list(dict.fromkeys(directories))
    environ["PATH"] = pathsep.join(unique) + pathsep + environ.get("PATH", "")
    existing = environ.get("LD_LIBRARY_PATH", "")
    environ["LD_LIBRARY_PATH"] = pathsep.join(unique + ([existing] if existing else []))
    add_dll = getattr(__import__("os"), "add_dll_directory", None)
    if add_dll is not None:
        for directory in unique:
            try:
                add_dll(directory)
            except OSError:
                continue
    return True


def cuda_device_count() -> int:
    try:
        import ctranslate2
    except ImportError:
        return 0
    try:
        return int(ctranslate2.get_cuda_device_count())
    except (OSError, RuntimeError, ValueError):
        return 0


def load_options(settings: SttSettings, *, local_only: bool) -> dict:
    options = {
        "device": settings.device,
        "compute_type": settings.compute_type,
        "local_files_only": local_only,
    }
    if settings.device == "cpu":
        options["cpu_threads"] = min(4, cpu_count() or 1)
    return options


def transcribe_options(settings: SttSettings) -> dict:
    options = {
        "language": "ko" if settings.language_fixed else None,
        "beam_size": settings.beam_size,
        "vad_filter": settings.vad,
        "condition_on_previous_text": False,
    }
    if settings.initial_prompt:
        options["initial_prompt"] = settings.initial_prompt
    return options


def device_status(settings: SttSettings) -> str:
    if settings.device != "cuda":
        return ""
    if find_spec("faster_whisper") is None or find_spec("ctranslate2") is None:
        return CUDA_UNAVAILABLE
    expose_cuda_libraries()
    if cuda_device_count() < 1:
        return CUDA_UNAVAILABLE
    return ""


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
    def __init__(self, model_dir: Path, settings: SttSettings | None = None):
        self.model_dir = model_dir
        self.settings = settings or SttSettings()
        self.model = None

    def prepare(self) -> None:
        if self.model is not None:
            return
        if self.settings.device == "cuda":
            expose_cuda_libraries()
            if cuda_device_count() < 1:
                raise SpeechError(CUDA_UNAVAILABLE, 503)
        try:
            from faster_whisper import WhisperModel
            import onnxruntime

            onnxruntime.disable_telemetry_events()
            self.model = WhisperModel(str(self.model_dir), **load_options(self.settings, local_only=True))
        except SpeechError:
            raise
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            if self.settings.device == "cuda":
                raise SpeechError(CUDA_UNAVAILABLE, 503) from error
            raise

    def transcribe(self, recording: bytes) -> str:
        audio = decode_recording(recording)
        self.prepare()
        segments, _ = self.model.transcribe(audio, **transcribe_options(self.settings))
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if not text:
            raise SpeechError("한국어 문장을 인식하지 못했어요. 버튼을 누른 채 다시 말해 주세요.")
        return text


if __name__ == "__main__":
    settings = SttSettings.from_env()
    if find_spec("faster_whisper") is None:
        raise SystemExit("Run python -m pip install -r v2/requirements-korean.txt first.")
    if settings.backend == "remote":
        raise SystemExit("STACKCHAN_STT_BACKEND=remote uses another PC. This command prepares a local model.")
    print(
        f"Preparing Korean Whisper model {settings.model} on {settings.device} ({settings.compute_type})…",
        flush=True,
    )
    try:
        KoreanSpeech(model_path(settings, local_only=False), settings).prepare()
    except SpeechError as error:
        raise SystemExit(str(error)) from error
    print("Korean recognition is ready. Start StackChan V2 with python -m v2.")
