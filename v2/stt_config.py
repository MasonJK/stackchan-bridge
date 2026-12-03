"""Speech settings for the simulator. Audio never belongs in this object."""

from dataclasses import dataclass
import ipaddress
import os
import re

MODEL_SIZES = (
    "tiny", "base", "small", "medium", "large-v2", "large-v3", "large-v3-turbo",
)
DEVICES = ("cpu", "cuda")
COMPUTE_TYPES = ("int8", "int8_float16", "float16", "float32")
BACKENDS = ("local", "remote")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770
MAX_PROMPT = 224
# Historical faster-whisper-base snapshot. Other sizes are not pinned.
BASE_REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
MODEL_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}

CUDA_UNAVAILABLE = (
    "CUDA를 사용할 수 없어요. NVIDIA 드라이버가 이 PC에서 보이는지, 그리고 CUDA 12용 cuBLAS와 "
    "cuDNN 9가 이 가상환경에 있는지 확인하세요. GPU 없이 쓰려면 STACKCHAN_STT_DEVICE=cpu 와 "
    "STACKCHAN_STT_COMPUTE=int8 로 서버를 다시 시작하세요. CPU로 자동 전환하지는 않아요."
)


class SttConfigError(ValueError):
    """A speech setting the server will not apply."""


def _flag(name: str, default: str) -> bool:
    value = os.getenv(name, default).strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise SttConfigError(f"{name} must be 1 or 0")


def _choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
    cleaned = value.strip().lower()
    if cleaned not in allowed:
        raise SttConfigError(f"{name} must be one of: {', '.join(allowed)}")
    return cleaned


@dataclass(frozen=True)
class SttSettings:
    model: str = "base"
    device: str = "cpu"
    compute_type: str = "int8"
    language_fixed: bool = True
    initial_prompt: str = ""
    beam_size: int = 3
    vad: bool = True
    backend: str = "local"
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    allow_remote: bool = False
    token: str = ""

    @classmethod
    def from_env(cls) -> "SttSettings":
        language = os.getenv("STACKCHAN_STT_LANGUAGE", "ko").strip().lower()
        if language in {"", "auto"}:
            fixed = False
        elif language == "ko":
            fixed = True
        else:
            raise SttConfigError("STACKCHAN_STT_LANGUAGE must be ko or auto")
        try:
            beam = int(os.getenv("STACKCHAN_STT_BEAM", "3"))
            port = int(os.getenv("STACKCHAN_STT_PORT", str(DEFAULT_PORT)))
        except ValueError as error:
            raise SttConfigError("STACKCHAN_STT_BEAM and STACKCHAN_STT_PORT must be integers") from error
        return cls(
            model=_choice("STACKCHAN_STT_MODEL", os.getenv("STACKCHAN_STT_MODEL", "base"), MODEL_SIZES),
            device=_choice("STACKCHAN_STT_DEVICE", os.getenv("STACKCHAN_STT_DEVICE", "cpu"), DEVICES),
            compute_type=_choice(
                "STACKCHAN_STT_COMPUTE", os.getenv("STACKCHAN_STT_COMPUTE", "int8"), COMPUTE_TYPES,
            ),
            language_fixed=fixed,
            initial_prompt=_prompt(os.getenv("STACKCHAN_STT_PROMPT", "")),
            beam_size=_beam(beam),
            vad=_flag("STACKCHAN_STT_VAD", "1"),
            backend=_choice("STACKCHAN_STT_BACKEND", os.getenv("STACKCHAN_STT_BACKEND", "local"), BACKENDS),
            host=clean_host(os.getenv("STACKCHAN_STT_HOST", DEFAULT_HOST)),
            port=_port(port),
            allow_remote=_flag("STACKCHAN_STT_ALLOW_REMOTE", "0"),
            token=_token(os.getenv("STACKCHAN_STT_TOKEN", "")),
        )

    def replace(self, **changes) -> "SttSettings":
        return SttSettings(**{**self.__dict__, **changes})

    def require_remote_target(self) -> None:
        if self.backend != "remote":
            return
        scope = network_scope(self.host)
        if scope == "unspecified":
            raise SttConfigError("0.0.0.0 이나 :: 로는 받아쓰기를 보내지 않아요.")
        if scope == "public":
            raise SttConfigError("공개 주소로는 음성을 보내지 않아요. 루프백, 사설 LAN, VPN 주소만 사용할 수 있어요.")
        if scope == "loopback":
            return
        if not self.allow_remote:
            raise SttConfigError(
                "루프백이 아닌 주소는 STACKCHAN_STT_ALLOW_REMOTE=1 이 있을 때만 쓸 수 있어요. "
                "기본값은 이 PC의 127.0.0.1 이에요."
            )
        if not self.token:
            raise SttConfigError("루프백이 아닌 받아쓰기 서버에는 STACKCHAN_STT_TOKEN 이 필요해요.")

    def transcribe_url(self) -> str:
        self.require_remote_target()
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}/v1/transcribe"

    def public(self, *, korean_ready: bool, device_error: str = "", config_error: str = "") -> dict:
        return {
            "model": self.model,
            "device": self.device,
            "computeType": self.compute_type,
            "languageFixed": self.language_fixed,
            "initialPrompt": self.initial_prompt,
            "beamSize": self.beam_size,
            "vad": self.vad,
            "backend": self.backend,
            "host": self.host,
            "port": self.port,
            "allowRemote": self.allow_remote,
            "tokenConfigured": bool(self.token),
            "scope": network_scope(self.host),
            "koreanReady": korean_ready,
            "deviceError": device_error,
            "configError": config_error,
            "models": list(MODEL_SIZES),
            "devices": list(DEVICES),
            "computeTypes": list(COMPUTE_TYPES),
        }


def _prompt(value: str) -> str:
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if any(ord(char) < 32 and char not in "\n\t" for char in cleaned):
        raise SttConfigError("STACKCHAN_STT_PROMPT contains control characters")
    if len(cleaned) > MAX_PROMPT:
        raise SttConfigError(f"STACKCHAN_STT_PROMPT must be at most {MAX_PROMPT} characters")
    return cleaned


def _token(value: str) -> str:
    cleaned = value.strip()
    if any(ord(char) < 33 or ord(char) > 126 for char in cleaned):
        raise SttConfigError("STACKCHAN_STT_TOKEN must be visible ASCII without spaces")
    if len(cleaned) > 256:
        raise SttConfigError("STACKCHAN_STT_TOKEN is too long")
    return cleaned


def _beam(value: int) -> int:
    if not 1 <= value <= 10:
        raise SttConfigError("STACKCHAN_STT_BEAM must be from 1 to 10")
    return value


def _port(value: int) -> int:
    if not 1 <= value <= 65535:
        raise SttConfigError("STACKCHAN_STT_PORT must be from 1 to 65535")
    return value


def clean_host(value: str) -> str:
    host = value.strip().lower().rstrip(".")
    if not host or len(host) > 253 or any(char in host for char in " /\\@?#%[]"):
        raise SttConfigError("받아쓰기 주소는 호스트 이름이나 IP만 적을 수 있어요.")
    if host == "localhost":
        return host
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        pass
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*", host):
        raise SttConfigError("받아쓰기 주소 형식을 확인해 주세요.")
    return host


def network_scope(host: str) -> str:
    if host == "localhost":
        return "loopback"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "name"
    if address.is_loopback:
        return "loopback"
    if address.is_unspecified:
        return "unspecified"
    if address.is_private:
        return "lan"
    return "public"


def apply_update(current: SttSettings, payload: dict) -> SttSettings:
    try:
        beam = int(payload["beamSize"])
        port = int(payload["port"])
    except (KeyError, TypeError, ValueError) as error:
        raise SttConfigError("받아쓰기 설정 값을 확인해 주세요.") from error
    token = current.token
    if isinstance(payload.get("token"), str) and payload["token"].strip():
        token = _token(payload["token"])
    elif payload.get("clearToken") is True:
        token = ""
    language_fixed = payload.get("languageFixed")
    if not isinstance(language_fixed, bool) or not isinstance(payload.get("vad"), bool):
        raise SttConfigError("받아쓰기 설정 값을 확인해 주세요.")
    if not isinstance(payload.get("allowRemote"), bool):
        raise SttConfigError("받아쓰기 설정 값을 확인해 주세요.")
    updated = SttSettings(
        model=_choice("model", str(payload.get("model", "")), MODEL_SIZES),
        device=_choice("device", str(payload.get("device", "")), DEVICES),
        compute_type=_choice("computeType", str(payload.get("computeType", "")), COMPUTE_TYPES),
        language_fixed=language_fixed,
        initial_prompt=_prompt(str(payload.get("initialPrompt", ""))),
        beam_size=_beam(beam),
        vad=payload["vad"],
        backend=_choice("backend", str(payload.get("backend", "")), BACKENDS),
        host=clean_host(str(payload.get("host", ""))),
        port=_port(port),
        allow_remote=payload["allowRemote"],
        token=token,
    )
    updated.require_remote_target()
    return updated
