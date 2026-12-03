"""Install the pinned MediaPipe browser runtime and face model on this PC."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

VERSION = "1.2.3"
RUNTIME_URL = f"https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-{VERSION}.tgz"
RUNTIME_SHA256 = "469602650dab70256df387983ea44e85fa66020335bae85a54fa8fda062ca0a0"
MODEL_NAME = "blaze_face_short_range.tflite"
MODEL_URL = f"https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/{MODEL_NAME}"
MODEL_SHA256 = "b4578f35940bf5a1a655214a1cce5cab13eba73c1297cd78e1a04c2380b0152f"
RUNTIME_FILES = (
    "vision_bundle.mjs",
    "wasm/vision_wasm_internal.js",
    "wasm/vision_wasm_internal.wasm",
    "wasm/vision_wasm_module_internal.js",
    "wasm/vision_wasm_module_internal.wasm",
)
TARGET = Path(__file__).parent / "web" / "vendor" / "mediapipe"


def download(url: str, expected_sha256: str) -> bytes:
    with urlopen(url, timeout=45) as response:
        content = response.read()
    if sha256(content).hexdigest() != expected_sha256:
        raise ValueError(f"Checksum did not match: {url}")
    return content


def install() -> None:
    runtime = download(RUNTIME_URL, RUNTIME_SHA256)
    model = download(MODEL_URL, MODEL_SHA256)
    TARGET.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=TARGET.parent) as temporary:
        staging = Path(temporary)
        with tarfile.open(fileobj=BytesIO(runtime), mode="r:gz") as archive:
            for name in RUNTIME_FILES:
                member = archive.getmember(f"package/{name}")
                if not member.isfile():
                    raise ValueError(f"Invalid runtime file: {name}")
                with archive.extractfile(member) as content:
                    path = staging / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content.read())
        (staging / MODEL_NAME).write_bytes(model)
        for name in (*RUNTIME_FILES, MODEL_NAME):
            path = TARGET / name
            path.parent.mkdir(parents=True, exist_ok=True)
            (staging / name).replace(path)


if __name__ == "__main__":
    print("Downloading the MediaPipe runtime and face model…", flush=True)
    try:
        install()
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        raise SystemExit(f"Camera setup failed: {error}") from error
    print("Camera tracking assets are ready. Start V2 with python -m v2.")
