"""Build a clean, standalone Studio instance using only an explicit source manifest."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile

ROOT = Path(__file__).resolve().parent
LOCAL = "channel.local.json"
FILES = """
account_check.py autopilot.py channels.py clip.py connect.py connections.py control.py
director.py editor.py editorial.py find_channel.py integrations.py kitten_voice.py
new_channel.py optic_demo.py phone_demo.py presenter.py recorded_voice.py render.py
runtime.py russian_pronunciation.py setup_expressive_voice.py setup_local.py setup_voice.py
social_export.py sources.py speech.py stick_actor.py studio.py telegram_review.py
threads_copy.py topics.py vk_auth.py voice.ps1 words.mjs
auto.html index.html connect.html research.html shell.css shell.js
Start.cmd Stop.cmd Restart.cmd Connect.cmd Logon.cmd Setup-ASR.cmd Setup-Voice.cmd
requirements.txt requirements-asr.txt NOTICE.txt INSTALL.txt CONNECTIONS.txt
channel.example.json CHANNELS.md
""".split()


def validate(spec):
    keys = {"name", "subject", "audience", "style", "cta", "ideas"}
    if not isinstance(spec, dict) or set(spec) != keys:
        raise ValueError("Проверьте поля по образцу channel.example.json. Ключи подключения сюда не добавляют.")
    def line(item, field, limit):
        v = item.get(field)
        if (not isinstance(v, str) or not v.strip() or len(v) > limit
                or any(ord(ch) < 32 and not (field == "source" and ch in "\r\n\t") for ch in v)):
            raise ValueError(f"Проверьте поле {field}, максимум {limit} знаков.")
        return v.strip()
    data = {k: line(spec, k, n) for k,n in (("name",48),("subject",150),("audience",200),
                                              ("style",200),("cta",150))}
    if not isinstance(spec["ideas"], list) or not 1 <= len(spec["ideas"]) <= 300:
        raise ValueError("Добавьте от 1 до 300 идей.")
    data["ideas"] = []
    for row in spec["ideas"]:
        if not isinstance(row, dict) or set(row) != {"title", "source"}:
            raise ValueError("Для каждой идеи нужны title и source.")
        idea = {"title":line(row,"title",90),"source":line(row,"source",30000)}
        if any(other["title"].casefold() == idea["title"].casefold() or
               other["source"] == idea["source"] for other in data["ideas"]):
            raise ValueError("Названия и материалы идей не должны повторяться.")
        data["ideas"].append(idea)
    return data


def valid_port(value):
    if type(value) is not int or not 1024 <= value <= 65535 or value == 17645:
        raise ValueError("Выберите отдельный порт от 1024 до 65535, кроме 17645.")
    return value


def local(root=ROOT):
    path = root / LOCAL
    if path.is_symlink():
        raise ValueError("Используйте обычный файл channel.local.json.")
    if not path.exists():
        return None
    obj = json.loads(path.read_text("utf-8-sig"))
    return {"port":valid_port(obj["port"]), "profile":validate(obj["profile"])}


def configure(fields, root=ROOT):
    config = local(root)
    if config:
        for name in fields:
            os.environ.pop(name, None)
        os.environ["STUDIO_PORT"] = str(config["port"])
        os.environ["STUDIO_DATA"] = str(root / "data")
    return config


def initial(spec):
    return {"ideas":spec["ideas"], "profile":{k:spec[k] for k in ("style","cta")},
            "auto":dict(enabled=False, watch=False, remote=False, feeds=[], targets=[],
                        topic="both", presenter="stick", theme="paper", voice="female"),
            "next":[item["title"] for item in spec["ideas"][:5]]}


def create(spec, destination, port, root=ROOT):
    config = {"profile":validate(spec), "port":valid_port(port)}
    destination = Path(destination).absolute()
    if destination.is_symlink() or destination.exists():
        raise ValueError("Выберите новую папку. Существующие данные не изменены.")
    if not destination.parent.is_dir():
        raise ValueError("Сначала создайте родительскую папку.")
    if any((root / name).is_symlink() or not (root / name).is_file() for name in FILES):
        raise ValueError("Комплект файлов студии неполный. Проверьте исходную сборку.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "studio"
        stage.mkdir()
        for name in FILES:
            shutil.copyfile(root / name, stage / name)
        # A per-instance login shortcut must not replace a different channel.
        logon = stage / "Logon.cmd"
        template = (root / "Logon.cmd").read_text("ascii")
        import re
        template = re.sub(r"Kadr-Studio-(?:Local|\d+)\.lnk", f"Kadr-Studio-{port}.lnk", template)
        logon.write_text(template, "ascii")
        (stage / LOCAL).write_text(json.dumps(config, ensure_ascii=False, indent=2), "utf-8")
        (stage / ".gitignore").write_text(
            "data/\nprivate.bin*\nchannel.local.json\n.packages/\n.model/\n__pycache__/\n*.pyc\n.env*\n", "ascii")
        (stage / "data" / "Inbox").mkdir(parents=True)
        if destination.exists():
            raise ValueError("Папка уже занята.")
        stage.rename(destination)
    return destination


def main():
    cli = argparse.ArgumentParser(description="Создать отдельную студию из шаблона канала.")
    cli.add_argument("profile", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--port", type=int, required=True)
    args = cli.parse_args()
    try:
        spec = json.loads(args.profile.read_text("utf-8-sig"))
        port = valid_port(args.port)
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1",port))
            except OSError:
                cli.error("Порт занят или недоступен. Выберите другой.")
            folder = create(spec, args.destination, port)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(f"Готово. Откройте {folder / 'Start.cmd'}\nhttp://127.0.0.1:{port}/")
    print("Автопилот выключен. Аккаунты и история в новую папку не переносились.")


if __name__ == "__main__":
    main()
