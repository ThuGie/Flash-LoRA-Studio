"""Optional, pinned ACE Flash Vulkan LM. Local conversion leaves base weights untouched."""
import ctypes
import functools
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "models" / "vulkan-runtime"
REV = "9ceb015365da1b90dbeaab9e64f8e75ca6db1e83"
LLAMA = "ed2153e708de813c35559102aed43b3085179c27"
ASSETS = (
    ("https://github.com/ACE-Music/ACE-Music-V1-Flash/releases/download/v0.3.2/acemusic-cpp-windows-x64-vulkan.zip",
     "f70b851cded24f449af7070e11777554f1dfa336e2548c676ccf6630772ffb72", "bin"),
    (f"https://codeload.github.com/ggml-org/llama.cpp/zip/{LLAMA}",
     "c2ca23ba72029d4f0e7b274b494e8ee5837b0d85fd4456b5d498739b90f26a10", "source"),
)
SIZE_GIB = 10


@functools.lru_cache(maxsize=1)
def supported():
    if os.name != "nt":
        return False
    try:
        ctypes.WinDLL("vulkan-1.dll")
        result = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=compute_cap,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        ).splitlines()[0]
        capability, memory = (item.strip() for item in result.split(","))
        return float(capability) >= 7.5 and int(memory) >= 8192
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return False


def converter(home=RUNTIME):
    return home / "source" / ("llama.cpp-" + LLAMA)


def ready(home=RUNTIME):
    try:
        version = (home / "ready").read_text(encoding="utf8")
        return version == REV and all(p.is_file() for p in (
            home / "bin/acemusic-lm.exe", home / "gguf/lm.gguf",
            converter(home) / "gguf-py/gguf/__init__.py",
        ))
    except (OSError, UnicodeError):
        return False


def settings_allowed(route, lm, dit, *, score=False, retake=False, codes=False):
    return route == "flash" and lm == "flash" and dit != "@lvw" and not (score or retake or codes)


def configure(args, models):
    os.environ["ACEMUSIC_CPP_DIR"] = str(RUNTIME / "bin")
    python_paths = (str(converter() / "gguf-py"), os.environ.get("PYTHONPATH", ""))
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, python_paths))
    args[args.index("--models") + 1] = str(RUNTIME)
    args[args.index("--lm-backend") + 1] = "cpp"
    args.extend(["--target", str((models / "lm").resolve()), "--dit", str((models / "dit").resolve()),
                 "--decoder", str((models / "decoder").resolve()), "--bits", "16",
                 "--draft-text", "0", "--draft-music", "0"])


def download(url, digest, output):
    print("Downloading " + url.rsplit("/", 1)[-1], flush=True)
    with urllib.request.urlopen(url, timeout=90) as remote, output.open("wb") as file:
        shutil.copyfileobj(remote, file)
    with output.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != digest:
            raise RuntimeError("The pinned Vulkan download checksum did not match")


def write_initial_state(engine, model, target):
    # Match the Transformers FP16 path exactly. The upstream converter otherwise
    # uses NumPy's different random sequence when the checkpoint provides no table.
    import math
    import torch
    from safetensors.torch import load_file, save_file

    sys.path.insert(0, str(engine))
    from acemusic.backend.pytorch.lm_transformers import CONTEXT

    saved = model / "loop/initial_state.safetensors"
    if saved.is_file():
        table = load_file(saved)["initial_state"]
    else:
        import json
        config = json.loads((model / "config.json").read_text("utf8"))
        width = config["text_config"]["hidden_size"]
        generator = torch.Generator(device="cpu").manual_seed(42)
        table = torch.randn(CONTEXT, width, generator=generator) / math.sqrt(width)
    save_file({"initial_state": table.half().float()}, target)


def install():
    engine, model = ROOT / "engine", ROOT / "models/lm"
    if not supported():
        raise RuntimeError("Vulkan FP16 requires Windows, the Vulkan driver and an NVIDIA SM 7.5+ GPU with at least 8 GiB")
    if ready():
        return
    if RUNTIME.exists():
        raise RuntimeError("The Vulkan install folder already exists without a ready marker")
    revision = subprocess.check_output(["git", "-C", str(engine), "rev-parse", "HEAD"], text=True).strip()
    if revision != REV or not (model / "loop/weights.safetensors").is_file():
        raise RuntimeError("Run Setup.bat to install the matching ACE runtime and base Flash weights first")
    if shutil.disk_usage(RUNTIME.parent).free < (SIZE_GIB + 6) * 2**30:
        raise RuntimeError("Allow 16 GiB free for conversion and the Studio reserve")
    with tempfile.TemporaryDirectory(prefix="vulkan-build-", dir=RUNTIME.parent) as temp:
        temp = Path(temp)
        result = temp / "runtime"
        result.mkdir()
        for url, digest, folder in ASSETS:
            archive = temp / (folder + ".zip")
            download(url, digest, archive)
            with zipfile.ZipFile(archive) as zip_file:
                zip_file.extractall(result / folder)
        source = converter(result)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(source / "gguf-py"), str(engine))))
        initial = temp / "initial.safetensors"
        raw = temp / "unlooped.gguf"
        print("Converting the local Flash LM to FP16 GGUF", flush=True)
        subprocess.run([sys.executable, str(source / "convert_hf_to_gguf.py"), str(model),
                        "--outfile", str(raw), "--outtype", "f16"], env=env, check=True)
        write_initial_state(engine, model, initial)
        (result / "gguf").mkdir()
        subprocess.run([sys.executable, str(engine / "src/cpp/convert/convert_lm.py"),
                        "--gguf", str(raw), "--lm", str(model), "--initial-state", str(initial),
                        "--out", str(result / "gguf/lm.gguf")], env=env, check=True)
        (result / "ready").write_text(REV, encoding="utf8")
        if not ready(result):
            raise RuntimeError("The Vulkan runtime did not pass the installation checks")
        result.rename(RUNTIME)
    print("Vulkan FP16 is ready", flush=True)


if __name__ == "__main__":
    install()
