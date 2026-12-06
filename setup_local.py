from pathlib import Path
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
PACKAGES = HERE / ".packages"
REV = "536b0662742c02347bc0e980a01041f333bce120"
MODEL = {
    "config.json": "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    "model.bin": "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
}


def verified(folder, name):
    try:
        with (folder / name).open("rb") as src:
            return hashlib.file_digest(src, "sha256").hexdigest() == MODEL[name]
    except FileNotFoundError:
        return False


def install_model():
    target = HERE / ".model"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        for name in MODEL:
            if verified(target, name):
                continue
            print("Downloading Whisper small:", name, flush=True)
            url = f"https://huggingface.co/Systran/faster-whisper-small/resolve/{REV}/{name}"
            path = Path(tmp) / name
            with urllib.request.urlopen(url, timeout=90) as src, path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if not verified(path.parent, name):
                raise RuntimeError(f"SHA-256 mismatch: {name}")
            path.replace(target / name)


def check(kind):
    import runtime
    if kind == "base":
        import render
        render.font(26)
        render.font(26, False)
        subprocess.run([runtime.FF, "-version"], check=True, stdout=subprocess.DEVNULL)
    elif kind == "speech":
        import faster_whisper
        import numpy
    else:
        if not all(verified(runtime.model_dir, name) for name in MODEL):
            raise SystemExit("Whisper small: missing or invalid files.")
        from faster_whisper import WhisperModel
        WhisperModel(str(runtime.model_dir), device="cpu", compute_type="int8",
                     local_files_only=True, cpu_threads=2)


def probe(kind, quiet=False):
    command = [sys.executable, "-E", "-s", __file__, "--probe", kind]
    return subprocess.run(command, cwd=HERE, stderr=subprocess.DEVNULL if quiet else None).returncode == 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asr", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--probe", choices=("base", "speech", "model"))
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Python 3.13 for Windows.")
    if args.probe:
        check(args.probe)
        return
    for test, file in (("base", "requirements.txt"), ("speech", "requirements-asr.txt")):
        if test == "speech" and not args.asr:
            break
        if not probe(test, quiet=not args.check_only):
            if args.check_only:
                raise SystemExit(f"Missing dependency: {test}")
            print("Installing local packages:", file, flush=True)
            subprocess.run([sys.executable, "-E", "-s", "-m", "pip", "install",
                            "--disable-pip-version-check", "--only-binary=:all:",
                            "--upgrade", "--target", str(PACKAGES), "-r", str(HERE / file)],
                           check=True, cwd=HERE)
            if not probe(test):
                raise SystemExit(f"Installation incomplete: {test}")
    if args.asr and not probe("model", quiet=not args.check_only):
        if args.check_only:
            raise SystemExit("Model check failed.")
        install_model()
        if not probe("model"):
            raise SystemExit("Whisper check failed.")
    print("OK: " + ("video + speech recognition" if args.asr else "video"))


if __name__ == "__main__":
    main()

