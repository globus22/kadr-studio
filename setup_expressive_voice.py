"""Install a pinned Kitten TTS 2 Russian voice locally and select it for synthesis."""
from concurrent.futures import ThreadPoolExecutor
from importlib import invalidate_caches
from importlib.util import find_spec
from pathlib import Path
import argparse
import shutil
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

import kitten_voice
import runtime
import speech
from russian_pronunciation import OMOGRAPH_MODEL
from setup_voice import ARTIFACTS as RUSSIAN_ARTIFACTS, fetch, verified


ARTIFACTS = {
    'kitten-tts-2-mini': ('8e89ae2a718ee4bb893c67d67657e520e6112faf', {
        'config.json': 'fb960637bf495a6cd363044ca4fb5d358cb7eba7fb3eb233c1914455f64e72fa',
        'vocab.json': 'b007200ac2a7973ac25c509f8346815076b9d9f33758cb0bfe4de99e2f58f851',
        'voices_ru.npz': 'f998f1fce7b19a0714c47b99aaaa06c8ab94be13e1dfb3acf8a6a6c2b97a05f2',
        'kitten_tts_2_mini_int4.onnx': '1b81e037d2381934d1c3d13dd63b5cbf7243cf78273d4135b5aa7288ff93d2a8',
    }),
    'kitten-tts-2-pico': ('a5632deac7d92f6178db814d933eba746a97f2dc', {
        'config.json': '1600abd72549d49eca909e12778e3562a7999f2aa90686072952f48a427a63b2',
        'vocab.json': 'f96ba7baac25095152c28d9d23bca33685cd7411aad802f9fb1c9a3d2b06d046',
        'voices_ru.npz': '76f67e934c4400dbc0f10efb135e8c9011781d0f23286bd45a0a9d29a6c43c3d',
        'kitten_tts_2_pico_ru_int4.onnx': 'cc9f192600bfb54d320aa3e08c0eb214d2d029adff290a6f84b2368d51ee2024',
    }),
}


def _pip(*packages):
    subprocess.run([sys.executable, '-E', '-s', '-m', 'pip', 'install', '--disable-pip-version-check',
                    '--only-binary=:all:', '--target', str(runtime.LIB), *packages], check=True)
    invalidate_caches()


def install_dependencies():
    if find_spec('kittenml') is None:
        _pip('--no-deps', 'kittenml==0.9.9')
    required = {'phonemizer': 'phonemizer==3.6.0', 'espeakng_loader': 'espeakng_loader==0.2.4',
                'numpy': 'numpy', 'onnxruntime': 'onnxruntime', 'huggingface_hub': 'huggingface-hub'}
    missing = [version for module, version in required.items() if find_spec(module) is None]
    if any(find_spec(name) is None for name in ('attrs','dlinfo','joblib')):
        if required['phonemizer'] not in missing:
            missing.append(required['phonemizer'])
    if missing:
        _pip(*missing)
    if find_spec('tiny_voca_ru') is None:
        _pip('--no-deps', 'tiny-voca-ru==0.2.3')
    fetch((OMOGRAPH_MODEL, RUSSIAN_ARTIFACTS[OMOGRAPH_MODEL]))


def install_model(name, source=None):
    revision, files = ARTIFACTS[name]
    target = kitten_voice.MODEL_ROOT / name
    target.mkdir(parents=True, exist_ok=True)

    def fetch(entry):
        file, checksum = entry
        dest = target / file
        if verified(dest, checksum):
            return
        print('Installing:', file, flush=True)
        with tempfile.TemporaryDirectory(dir=target) as directory:
            temp = Path(directory) / file
            if source is not None:
                shutil.copyfile(source / file, temp)
            else:
                url = f'https://huggingface.co/KittenML/{name}/resolve/{revision}/{file}?download=true'
                request = Request(url, headers={'User-Agent': 'Kadr-Voice-Setup/2.0'})
                with urlopen(request, timeout=90) as remote, temp.open('wb') as output:
                    shutil.copyfileobj(remote, output)
            if not verified(temp, checksum):
                raise ValueError(f'SHA-256 mismatch: {file}')
            temp.replace(dest)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, files.items()))


def activate(name):
    for mode in ('female','male'):
        kitten_voice.narrate(['Проверим голос. Как звучит эта фраза?'],mode,name)
    speech.ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=speech.ENGINE_FILE.parent) as directory:
        prepared = Path(directory) / 'narrator.txt'
        prepared.write_text(name, encoding='ascii')
        prepared.replace(speech.ENGINE_FILE)
    print('OK:',name,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',choices=ARTIFACTS,default='kitten-tts-2-mini')
    parser.add_argument('--source',type=Path)
    parser.add_argument('--prepare-only',action='store_true')
    args=parser.parse_args()
    install_dependencies()
    install_model(args.model,args.source)
    if not args.prepare_only:
        activate(args.model)
