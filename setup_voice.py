"""Provision the pinned Tiny Voca Russian model and its local dependencies."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from importlib import invalidate_caches
from importlib.util import find_spec
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

import runtime
import speech


REVISION = '406538817cc365e55b6571c12b81ca74e4cb878c'
UPSTREAM = 'https://huggingface.co/egnch/tiny-voca-ru/resolve/' + REVISION
ARTIFACTS = {
    'onnx/model.onnx': '52427c7cba5cd0ae92634d93fd52ed7fb42935617bb3393f0d89a9d069210f42',
    'onnx/model.json': '7d2e5e81352cc4bf84dad569dc52ce5d1e444e3010685564bdb68b38c68d5ee7',
    'onnx/omograph.onnx': '420bb1c83a5c3b5de01692fc7f73be333c6ffb181c30fe32b42294ebaa205b7d',
    'LICENSE': 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
    'NOTICE': 'b4aa174906ece3851ad63e42f219e00ea289a30ffc37b8d11b812de15b60e3dd',
}


def verified(path, checksum):
    if not path.is_file():
        return False
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest() == checksum


def fetch(entry):
    name, checksum = entry
    dest = speech.MODEL_ROOT / name
    if verified(dest, checksum):
        return
    print('Downloading:', name, flush=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as directory:
        path = Path(directory) / dest.name
        address = f'{UPSTREAM}/{name}?download=true'
        with urlopen(Request(address, headers={'User-Agent': 'Kadr-Voice-Setup/1.0'}), timeout=90) as src, path.open('wb') as dst:
            shutil.copyfileobj(src, dst)
        if not verified(path, checksum):
            raise RuntimeError(f'SHA-256 mismatch: {name}')
        path.replace(dest)


def main():
    missing = [name for name in ('numpy', 'onnxruntime', 'tiny_voca_ru') if find_spec(name) is None]
    if missing:
        options = ['tiny-voca-ru==0.2.3']
        if missing == ['tiny_voca_ru']:
            options.insert(0, '--no-deps')
        else:
            options[0] = 'tiny-voca-ru[onnx]==0.2.3'
        subprocess.run([sys.executable, '-E', '-s', '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--only-binary=:all:', '--target', str(runtime.LIB), *options], check=True)
        invalidate_caches()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, ARTIFACTS.items()))
    speech.narrate(['Проверяем русскую озвучку.'], 'female')
    print('OK: Russian neural narration', flush=True)


if __name__ == '__main__':
    main()
