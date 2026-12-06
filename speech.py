"""Local Russian neural narration. The model is provisioned by Setup-Voice.cmd."""
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path


MODEL_ROOT = Path(__file__).resolve().parent / '.model' / 'tiny-voca-ru'
ENGINE_FILE = MODEL_ROOT.parent / 'narrator.txt'
SAMPLE_RATE = 24000
VOICES = {'female': 'F', 'male': 'M'}
MODEL_NAMES = ('onnx/model.onnx', 'onnx/model.json', 'onnx/omograph.onnx')
MISSING = 'Для нейронной озвучки запустите Setup-Voice.cmd и соберите выпуск заново.'


def engine_name():
    try:
        name = ENGINE_FILE.read_text('ascii').strip()
    except FileNotFoundError:
        return 'tiny-voca-ru'
    if name not in ('tiny-voca-ru', 'kitten-tts-2-mini', 'kitten-tts-2-pico'):
        raise ValueError('Проверьте настройку движка озвучки.')
    return name


def available():
    return (all((MODEL_ROOT / name).is_file() for name in MODEL_NAMES)
            and all(find_spec(name) is not None for name in ('tiny_voca_ru', 'numpy', 'onnxruntime')))


@lru_cache(maxsize=1)
def _engine():
    from tiny_voca_ru import Synthesizer
    from tiny_voca_ru.frontend.stress import FullStress

    synth = Synthesizer(MODEL_ROOT, backend='onnx', device='cpu',
                        providers=['CPUExecutionProvider'], local_files_only=True)
    stress = FullStress(model_path=MODEL_ROOT / 'onnx' / 'omograph.onnx', local_files_only=True)
    if synth.sample_rate != SAMPLE_RATE or not set(VOICES.values()) <= set(synth.voices):
        raise ValueError('Модель озвучки повреждена. Выполните Setup-Voice.cmd.')
    return synth, stress


def narrate(lines, mode):
    """Return mono PCM16 at 24 kHz, one clip per input scene."""
    engine = engine_name()
    if engine.startswith('kitten-'):
        import kitten_voice
        return kitten_voice.narrate(lines, mode, engine)
    if not available():
        raise ValueError(MISSING)
    import numpy as np

    synth, stress = _engine()
    clips = []
    for line in lines:
        spoken = synth.synthesize(line, voice=VOICES[mode], speed=1.03, pitch_range=1.1,
                                  stress=stress, pause_seconds=0.09, peak=0.90)
        samples = spoken.audio
        if (samples.ndim != 1 or samples.size < SAMPLE_RATE // 10 or
                not np.isfinite(samples).all() or np.max(np.abs(samples)) < 0.01):
            raise ValueError('В одной из сцен звук не сгенерировался. Проверьте текст озвучки.')
        samples = np.pad(samples, (0, SAMPLE_RATE // 10))
        clips.append(np.rint(samples * 32767).astype('<i2').tobytes())
    return clips
