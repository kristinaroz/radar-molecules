"""Отправка сообщений в Telegram через Bot API (без сторонних библиотек).

Токен и чат берутся из переменных окружения TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID
(несколько чатов — через запятую) или из файла .env в папке проекта.
Токен никогда не пишется в код и не попадает в репозиторий.

Команды:
  python -m radar.telegram chat-id   — показать id чатов, которые писали боту
  python -m radar.telegram test      — отправить тестовое сообщение
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import requests

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4000                       # у Telegram предел 4096 символов на сообщение
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env() -> None:
    """Подхватывает .env (строки KEY=VALUE), не перезаписывая уже заданные переменные."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def config() -> tuple[str | None, list[str]]:
    load_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or None
    chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
    return token, chats


def configured() -> bool:
    token, chats = config()
    return bool(token and chats)


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line
    if cur:
        parts.append(cur)
    return parts


def send(text: str, token: str | None = None, chats: list[str] | None = None) -> int:
    """Отправляет текст (HTML-разметка Telegram). Возвращает число отправленных сообщений."""
    t, c = config()
    token, chats = token or t, chats or c
    if not token or not chats:
        raise RuntimeError("Не заданы TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID")
    sent = 0
    for chat in chats:
        for part in split_message(text):
            r = requests.post(API.format(token=token, method="sendMessage"), timeout=20, json={
                "chat_id": chat, "text": part, "parse_mode": "HTML",
                "disable_web_page_preview": True})
            if not r.ok:
                raise RuntimeError(f"Telegram ответил {r.status_code}: {r.text[:200]}")
            sent += 1
    return sent


def chat_ids(token: str | None = None) -> list[tuple[str, str]]:
    token = token or config()[0]
    r = requests.get(API.format(token=token, method="getUpdates"), timeout=20)
    r.raise_for_status()
    found = {}
    for upd in r.json().get("result", []):
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if chat.get("id"):
            found[str(chat["id"])] = chat.get("title") or chat.get("username") or \
                chat.get("first_name") or ""
    return sorted(found.items())


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "chat-id":
        ids = chat_ids()
        if not ids:
            print("Пока никто не писал боту. Напишите боту /start (или добавьте его в группу "
                  "и напишите там сообщение) и повторите команду.")
        for cid, name in ids:
            print(f"{cid}\t{name}")
    elif cmd == "test":
        n = send("✅ Радар молекул подключён. Сюда будут приходить новые события.")
        print(f"Отправлено сообщений: {n}")
    else:
        print(__doc__)
