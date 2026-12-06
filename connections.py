"""Per-user Windows DPAPI vault. No network or browser access."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import json
import os
import tempfile
import new_channel

VAULT = Path(__file__).resolve().with_name("private.bin")
FIELDS = frozenset("""
TELEGRAM_CHAT_ID TELEGRAM_BOT_TOKEN
YOUTUBE_ANALYTICS YOUTUBE_API_KEY YOUTUBE_CHANNEL_ID YOUTUBE_PRIVACY YOUTUBE_ACCESS_TOKEN
YOUTUBE_CLIENT_ID YOUTUBE_CLIENT_SECRET YOUTUBE_REFRESH_TOKEN
VK_GROUP_ID VK_ACCESS_TOKEN VK_ID_APP VK_ID_SESSION VK_ID_PENDING_SESSION INSTAGRAM_USER_ID INSTAGRAM_ACCESS_TOKEN
THREADS_USER_ID THREADS_ACCESS_TOKEN
KADR_S3_BUCKET KADR_S3_REGION KADR_S3_ACCESS_KEY_ID KADR_S3_SECRET_ACCESS_KEY
STUDIO_USE_AI OPENAI_API_KEY STUDIO_MODEL
STUDIO_USE_HEYGEN HEYGEN_CONSENT HEYGEN_API_KEY HEYGEN_AVATAR_ID HEYGEN_VOICE_ID
""".split())

# A second channel must never silently inherit the first channel's accounts.
new_channel.configure(FIELDS)


class Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("ptr", ct.POINTER(ct.c_ubyte))]


def _transform(raw, decrypt=False):
    if os.name != "nt":
        raise OSError("Требуется Windows.")
    data = (ct.c_ubyte * len(raw)).from_buffer_copy(raw)
    source, target = Blob(len(raw), data), Blob()
    lib = ct.WinDLL("crypt32.dll", use_last_error=True, winmode=0x800)
    fn = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    fn.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.POINTER(Blob),
                   ct.c_void_p, ct.c_void_p, wt.DWORD, ct.POINTER(Blob)]
    fn.restype = wt.BOOL
    release = ct.WinDLL("kernel32.dll", winmode=0x800).LocalFree
    release.argtypes, release.restype = [ct.c_void_p], ct.c_void_p
    try:
        # CRYPTPROTECT_UI_FORBIDDEN, never CRYPTPROTECT_LOCAL_MACHINE.
        if not fn(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
            raise OSError("Доступ к хранилищу DPAPI невозможен.")
        return ct.string_at(target.ptr, target.size)
    finally:
        ct.memset(data, 0, len(raw))
        if target.ptr:
            ct.memset(target.ptr, 0, target.size)
            release(target.ptr)


def _validate(values):
    if not isinstance(values, dict) or not values.keys() <= FIELDS:
        raise ValueError("Неизвестная настройка.")
    if any(not isinstance(v, str) or not 0 < len(v) <= 8192 or
           any(ord(ch) < 32 or ord(ch) == 127 for ch in v)
           for v in values.values()):
        raise ValueError("Значение должно быть одной строкой до 8192 знаков.")
    return values


def read():
    if not VAULT.exists():
        return {}
    if VAULT.is_symlink() or not 0 < VAULT.stat().st_size < 2_000_000:
        raise ValueError("Неверный файл настроек.")
    return _validate(json.loads(_transform(VAULT.read_bytes(), True)))


def save(values):
    data = _transform(json.dumps(_validate(values), ensure_ascii=False).encode())
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=VAULT.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, VAULT)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def load():
    """Call once in the local server process before importing providers."""
    try:
        values = read()
    except (ValueError, OSError, RecursionError):
        import sys
        print("Не удалось открыть private.bin. Проверьте учётную запись Windows и Connect.cmd.", file=sys.stderr)
        return False
    for k, v in values.items():
        os.environ.setdefault(k, v)
    return True

