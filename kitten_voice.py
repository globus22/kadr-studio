"""Offline Russian Kitten TTS 2 Mini/Pico using the official ONNX frontend."""
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from russian_pronunciation import RussianFrontend


MODEL_ROOT = Path(__file__).resolve().parent / '.model'
SAMPLE_RATE = 24000
MISSING = 'Для новой русской озвучки запустите Setup-Voice.cmd и соберите выпуск заново.'

# Model files are pinned and checked by the installer. These lengths also detect an interrupted copy.
MODELS = {
    'kitten-tts-2-mini': {
        'files': {'config.json': 18475, 'vocab.json': 1324, 'voices_ru.npz': 6792308,
                  'kitten_tts_2_mini_int4.onnx': 47468831},
        'voices': {'female': 'Anastasia', 'male': 'Dmitri'},
    },
    'kitten-tts-2-pico': {
        'files': {'config.json': 20304, 'vocab.json': 1313, 'voices_ru.npz': 2089956,
                  'kitten_tts_2_pico_ru_int4.onnx': 3966773},
        'voices': {'female': 'Tatiana', 'male': 'Sergei'},
    },
}
DEPENDENCIES = ('kittenml', 'numpy', 'onnxruntime', 'huggingface_hub', 'espeakng_loader',
                'phonemizer', 'tiny_voca_ru')


def engine_name(name=None):
    """Find the requested installed engine, or choose the first complete tier."""
    candidates = (name,) if name is not None else MODELS
    for candidate in candidates:
        spec = MODELS.get(candidate)
        if spec is None:
            continue
        root = MODEL_ROOT / candidate
        try:
            if all((root / file).stat().st_size == size for file, size in spec['files'].items()):
                return candidate
        except OSError:
            continue
    return None


def available(name=None):
    return bool(engine_name(name) and all(find_spec(dep) is not None for dep in DEPENDENCIES))


@lru_cache(maxsize=1)
def _engine(name):
    from kittenml.kittentts2_tiny import KittenTTS2Tiny

    # A local repository path keeps both model and phoneme lookups on disk.
    engine = KittenTTS2Tiny(str(MODEL_ROOT / name), weights='int4', backend='cpu', threads=4)
    # kittenml 0.9.9 exposes a read-only frontend property backed by this cache.
    engine._frontend = RussianFrontend(engine.frontend, MODEL_ROOT / 'tiny-voca-ru')
    if engine.sample_rate != SAMPLE_RATE:
        raise ValueError('Локальная модель озвучки настроена на неожиданную частоту звука.')
    return engine


def narrate(lines, mode, name=None):
    """Return separate mono PCM16 clips at 24 kHz for the provided scenes."""
    if mode not in ('female', 'male'):
        raise ValueError('Выберите женский или мужской голос.')
    active = engine_name(name)
    if not active or not available(active):
        raise ValueError(MISSING)

    import numpy as np

    voice = MODELS[active]['voices'][mode]
    engine = _engine(active)
    clips = []
    for line in lines:
        samples = engine.generate(line, voice=voice, language='ru')
        if (samples.ndim != 1 or samples.size < SAMPLE_RATE // 10 or
                not np.isfinite(samples).all() or np.max(np.abs(samples)) < 0.01):
            raise ValueError('В одной из сцен не удалось сгенерировать речь. Проверьте текст озвучки.')
        peak = float(np.max(np.abs(samples)))
        samples = samples * min(1.0, 0.9 / peak)
        samples = np.pad(samples, (0, SAMPLE_RATE // 10))
        clips.append(np.rint(samples * 32767).astype('<i2').tobytes())
    return clips
