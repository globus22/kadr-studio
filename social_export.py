"""Local manual distribution kit. The caller enforces approval and scenario integrity."""
import hashlib
import io
from pathlib import Path
import stat
import zipfile


MAX_VIDEO = 200_000_000
CHUNK = 1024 * 1024

GUIDE = """КАДР  /  Ручная публикация

Распакуйте архив. Откройте film.mp4 и проверьте звук, титры и первый кадр.
Скачивание архива ничего не публикует. Перед загрузкой сверьте отправки
в «Кадре» и на самой площадке, чтобы не разместить ролик дважды.

Файл title.txt содержит название. В файлах площадок лежат только тексты
для копирования. Для длинных постов краткая подпись может состоять
из одного заголовка. Полный исходный текст есть в post.txt.

VK Клипы  /  https://vk.com/clips
Выберите создание клипа, проверьте автора и вставьте текст vk-clips.txt.
Для публикации от сообщества сначала переключитесь на него.

YouTube Shorts  /  https://studio.youtube.com/
Создайте загрузку видео. Вставьте title.txt в название, youtube-shorts.txt
в описание. Проверьте формат ролика, аудиторию и видимость.

TikTok  /  https://www.tiktok.com/
Если загрузка доступна, выберите ролик и добавьте подпись tiktok.txt.
Проверьте обложку и кто сможет видеть видео.

Instagram Reels  /  https://www.instagram.com/
Создайте Reels, добавьте instagram-reels.txt и проверьте кадрирование
на обложке. Если на сайте нет такой функции, откройте приложение.

Дзен  /  https://dzen.ru/
Откройте Студию своего канала и выберите доступный формат видео.
Для названия используйте title.txt, для описания — dzen.txt.

RUTUBE  /  https://studio.rutube.ru/
Загрузите видео в нужный канал. Добавьте название из title.txt,
описание из rutube.txt и выберите подходящую категорию.

Проверьте ограничения площадки, права на материалы и необходимые отметки
об использовании ИИ. Перед отправкой перечитайте подпись в предпросмотре.
Если формат недоступен для аккаунта или региона, отложите загрузку.
«Кадр» не отслеживает ручные публикации. Сохраните ссылку после отправки.
"""


def _text(data, key, limit):
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str) or len(value) > limit or not value.strip() or '\0' in value:
        raise ValueError('Проверьте название и текст одобренного выпуска.')
    return value.strip().replace('\r\n', '\n').replace('\r', '\n')


def _captions(data):
    title = ' '.join(_text(data, 'title', 90).split())
    post = _text(data, 'post', 10_000)
    # Preserve qualifications and amounts. Never cut off a sentence or URL.
    first, _, rest = post.partition('\n')
    body = rest.strip() if first.strip() == title and rest.strip() else post
    combined = post if first.strip() == title else title + '\n\n' + post
    # These are editorial length targets, not provider guarantees.
    def caption(value, target):
        return value if len(value) <= target else title

    youtube = body if len(body.encode('utf-8')) <= 4800 else title
    return {
        'START.txt': GUIDE,
        'title.txt': title,
        'post.txt': post,
        'vk-clips.txt': caption(combined, 380),
        'youtube-shorts.txt': youtube,
        'tiktok.txt': caption(combined, 220),
        'instagram-reels.txt': caption(combined, 1700),
        'dzen.txt': caption(body, 1000),
        'rutube.txt': caption(body, 2500),
    }


def _copy_video(archive, folder, expected_checksum):
    file = folder / 'film.mp4'
    if folder.is_symlink() or folder.is_junction() or file.is_symlink():
        raise ValueError('Для экспорта нужен исходный файл ролика.')
    info = file.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_VIDEO:
        raise ValueError('Проверьте файл ролика. Допустимый размер — до 200 МБ.')
    digest = hashlib.sha256()
    remaining = info.st_size
    with file.open('rb') as source, archive.open('film.mp4', 'w') as target:
        while remaining:
            chunk = source.read(min(remaining, CHUNK))
            if not chunk:
                raise ValueError('Размер ролика изменился. Повторите проверку.')
            digest.update(chunk)
            target.write(chunk)
            remaining -= len(chunk)
        if source.read(1) or (expected_checksum is not None and digest.hexdigest() != expected_checksum):
            raise ValueError('Ролик изменился. Пересоберите и проверьте выпуск.')


def build(folder, data, *, expected_checksum=None):
    """Return a ZIP containing a single video and six copyable caption files."""
    texts = _captions(data)
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as archive:
        for name, text in texts.items():
            archive.writestr(name, text.replace('\n', '\r\n').encode('utf-8-sig'))
        try:
            _copy_video(archive, Path(folder), expected_checksum)
        except OSError as exc:
            raise ValueError('Не удалось прочитать ролик. Проверьте файлы выпуска.') from exc
    return output.getvalue()
