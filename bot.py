"""Telegram-бот радара: отвечает на команды и кнопки (топ-5/10, мой список, карточки).

  python bot.py           # работать постоянно: ответы сразу (компьютер, сервер, Docker)
  python bot.py --once    # обработать накопившиеся команды и выйти (GitHub Actions, раз в 15 мин)

Токен и группы — TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID (переменные окружения или .env).
Выбор пользователей хранится в data/bot/subscriptions.json. Если задан RADAR_GITHUB_TOKEN,
постоянно работающий бот сразу записывает выбор и в репозиторий — его увидит мониторинг.
Одновременно может работать только один экземпляр: второй получит от Telegram ошибку 409 и выйдет.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

from radar import bot, github_sync, telegram


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def push_state(st: dict) -> None:
    """Постоянный режим: сохранить выбор пользователей в репозиторий (если настроен GitHub)."""
    if not github_sync.enabled():
        return
    try:
        github_sync.put_file("data/bot/subscriptions.json",
                             json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True),
                             "Бот: выбор препаратов в чатах")
    except Exception as e:
        log(f"Не удалось записать выбор в GitHub: {e}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--once", action="store_true", help="обработать накопившееся и выйти")
    args = p.parse_args()
    token, groups = telegram.config()
    if not token or not groups:
        log("Нет TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID — бот не запущен.")
        return 1
    tg = bot.TG(token)
    try:
        tg.call("setMyCommands", commands=[
            {"command": "menu", "description": "Меню"},
            {"command": "top5", "description": "Топ-5 и выбор препаратов"},
            {"command": "top10", "description": "Топ-10 и выбор препаратов"},
            {"command": "list", "description": "Мой список"},
            {"command": "card", "description": "Карточка препарата"},
            {"command": "only", "description": "Уведомления только по моему списку"},
            {"command": "all", "description": "Снова все уведомления"},
            {"command": "help", "description": "Что умеет бот"}])
    except Exception as e:
        log(f"Команды меню не обновлены: {e}")
    if args.once:
        n = bot.poll(tg, groups, once=True, log=log)
        log(f"Обработано обновлений: {n}")
        return 0
    log("Бот запущен. Остановить — Ctrl+C.")
    while True:
        try:
            bot.poll(tg, groups, once=False, log=log, push=push_state)
            return 0                                      # 409: работает другой экземпляр
        except KeyboardInterrupt:
            return 0
        except Exception as e:                            # сеть пропала — подождать и продолжить
            log(f"Ошибка: {e}; повтор через 10 с")
            time.sleep(10)


if __name__ == "__main__":
    sys.exit(main())
