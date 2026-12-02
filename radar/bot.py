"""Интерактивный Telegram-бот радара: топ-5 / топ-10, свой список препаратов, карточки.

Что умеет (команды и кнопки):
  /menu, /start      меню с кнопками
  /top5, /top10      текущий топ; кнопка у каждого препарата — следить или не следить
  /list              мой список: что выбрано и текущие баллы
  /watch <название>  добавить препарат в список;  /unwatch <название> — убрать
  /only              уведомления только по моему списку
  /all               снова получать все уведомления (список сохраняется)
  /clear             очистить список
  /card <название>   карточка препарата: текст и файл Excel
  /status            режим и список

Как работает «только по моему списку»: monitor.py перед отправкой фильтрует изменения по
списку чата (radar/digest.py → filter_changes). Настройки хранятся в data/bot/subscriptions.json
(в репозитории — их видит и мониторинг в GitHub Actions).

Кто может пользоваться: чаты из TELEGRAM_CHAT_ID и личные сообщения участников этих групп
(бот проверяет членство через getChatMember). Остальным бот отвечает, что доступа нет.
"""
from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime
from pathlib import Path

import requests

from . import card as card_mod
from . import digest, telegram
from .names import clean_name

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STATE = DATA_DIR / "bot" / "subscriptions.json"
CARDS = DATA_DIR / "cards" / "cards.json"
MEMBER = {"creator", "administrator", "member", "restricted"}
HELP = (
    "🧬 <b>Радар перспективных молекул</b>\n\n"
    "📋 /top5, /top10 — текущий топ. Нажмите на препарат, чтобы следить за ним.\n"
    "⭐ /list — мой список и текущие баллы.\n"
    "🎯 /only — уведомления только по моему списку; 🔔 /all — снова все уведомления.\n"
    "➕ /watch название · ➖ /unwatch название · 🗑 /clear — очистить список.\n"
    "🗂 /card название — карточка препарата (текст + Excel).\n"
    "ℹ️ /status — текущий режим.\n\n"
    "Выбор хранится для этого чата: в группе — общий для команды, в личке — ваш собственный.")


# ------------------------------------------------------------------ Telegram API
class TG:
    """Тонкая обёртка над Bot API. В тестах подменяется объектом с тем же методом call()."""

    def __init__(self, token: str, session=None):
        self.token = token
        self.http = session or requests

    def call(self, method: str, files: dict | None = None, **params) -> dict:
        url = telegram.API.format(token=self.token, method=method)
        if files:
            data = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                    for k, v in params.items()}
            r = self.http.post(url, data=data, files=files, timeout=60)
        else:
            r = self.http.post(url, json=params, timeout=60)
        body = r.json() if r.content else {}
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {r.status_code} {str(body)[:200]}")
        return body.get("result", {})


# ------------------------------------------------------------------ состояние
def load_state(path: Path | None = None) -> dict:
    path = path or STATE
    if path.exists():
        st = json.loads(path.read_text(encoding="utf-8"))
        st.setdefault("offset", 0)
        st.setdefault("chats", {})
        return st
    return {"offset": 0, "chats": {}}


def save_state(st: dict, path: Path | None = None) -> None:
    path = path or STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def chat_settings(st: dict, chat_id) -> dict:
    return st["chats"].setdefault(str(chat_id), {"mode": "all", "watch": []})


def load_cards(path: Path | None = None) -> dict:
    path = path or CARDS
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_cards(cards: dict, path: Path | None = None) -> None:
    path = path or CARDS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")


def key(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]


# ------------------------------------------------------------------ рейтинг и поиск
def ranking(state: dict | None = None) -> list[dict]:
    """Текущий рейтинг из состояния мониторинга (data/monitor/state.json)."""
    state = digest.load_state() if state is None else state
    items = [{"name": k, **v} for k, v in (state or {}).items() if not v.get("hidden")]
    items.sort(key=lambda it: -it["score"])
    return items


def find(query: str, items: list[dict]) -> list[str]:
    """Название, МНН, код или часть названия → подходящие препараты из рейтинга."""
    q = query.strip().lower()
    if not q:
        return []
    cq = clean_name(q)
    exact = [it["name"] for it in items
             if it["name"].lower() == q or cq in {clean_name(s) for s in it.get("synonyms", [])}
             or clean_name(it["name"]) == cq]
    if exact:
        return exact[:1]
    return [it["name"] for it in items
            if q in it["name"].lower() or any(q in s.lower() for s in it.get("synonyms", []))][:8]


def by_key(k: str, items: list[dict], extra: list[str] = ()) -> str | None:
    for name in [it["name"] for it in items] + list(extra):
        if key(name) == k:
            return name
    return None


# ------------------------------------------------------------------ экраны
def _mode_line(cs: dict) -> str:
    if cs["mode"] == "watch" and cs["watch"]:
        return f"🎯 Режим: только мой список ({len(cs['watch'])})"
    return "🔔 Режим: все уведомления"


def menu_view(cs: dict) -> tuple[str, dict]:
    kb = [[_btn("📋 Топ-5", "top:5"), _btn("📋 Топ-10", "top:10")],
          [_btn("⭐ Мой список", "list"), _btn("🗂 Карточки", "cl:5")],
          [_btn("🔔 Получать всё", "m:all") if cs["mode"] == "watch" else
           _btn("🎯 Только мой список", "m:watch")]]
    return f"🧬 <b>Радар молекул</b>\n{_mode_line(cs)}\n\nЧто показать?", {"inline_keyboard": kb}


def _btn(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data[:64]}


def top_view(cs: dict, items: list[dict], n: int) -> tuple[str, dict]:
    top = items[:n]
    if not top:
        return "Рейтинг ещё не готов: мониторинг пока не запускался.", {"inline_keyboard": []}
    lines = [f"📋 <b>Топ-{n} радара</b>", _mode_line(cs), ""]
    kb = []
    for i, it in enumerate(top, 1):
        watched = it["name"] in cs["watch"]
        e, w = digest.badge(it["score"])
        areas = f", {', '.join(it.get('areas', []))}" if it.get("areas") else ""
        lines.append(f"{i}. {e} <b>{html.escape(it['name'])}</b> — {it['score']:g}, {w} "
                     f"({html.escape(it.get('track', ''))}{html.escape(areas)}){' ⭐' if watched else ''}")
        kb.append([_btn(f"{'⭐' if watched else '☆'} {i}. {it['name'][:40]}", f"t:{n}:{key(it['name'])}"),
                   _btn("🗂", f"c:{key(it['name'])}")])
    kb.append([_btn(f"⭐ Следить за всем топ-{n}", f"wt:{n}")])
    kb.append([_btn("🔔 Получать всё", "m:all") if cs["mode"] == "watch" else
               _btn("🎯 Только мой список", "m:watch")])
    lines.append("\n☆ — нажмите, чтобы следить; ⭐ — нажмите ещё раз, чтобы убрать. 🗂 — карточка.")
    return "\n".join(lines), {"inline_keyboard": kb}


def list_view(cs: dict, items: list[dict]) -> tuple[str, dict]:
    if not cs["watch"]:
        return ("⭐ Список пуст. Откройте /top5 или /top10 и нажмите на препараты, "
                "за которыми хотите следить.", {"inline_keyboard": [[_btn("📋 Топ-5", "top:5"),
                                                                       _btn("📋 Топ-10", "top:10")]]})
    by_name = {it["name"]: it for it in items}
    lines = ["⭐ <b>Мой список</b>", _mode_line(cs), ""]
    kb = []
    for name in cs["watch"]:
        it = by_name.get(name)
        if it:
            e, w = digest.badge(it["score"])
            lines.append(f"{e} <b>{html.escape(name)}</b> — {it['score']:g}, {w}")
        else:
            lines.append(f"⚪ <b>{html.escape(name)}</b> — нет в текущем срезе")
        kb.append([_btn(f"✖ {name[:40]}", f"u:{key(name)}"), _btn("🗂", f"c:{key(name)}")])
    kb.append([_btn("🔔 Получать всё", "m:all") if cs["mode"] == "watch" else
               _btn("🎯 Только мой список", "m:watch"), _btn("🗑 Очистить", "clr")])
    return "\n".join(lines), {"inline_keyboard": kb}


def cards_menu(items: list[dict], n: int) -> tuple[str, dict]:
    kb = [[_btn(f"🗂 {i}. {it['name'][:44]}", f"c:{key(it['name'])}")]
          for i, it in enumerate(items[:n], 1)]
    return "🗂 <b>Карточка препарата</b>\nВыберите препарат (или /card название):", {"inline_keyboard": kb}


# ------------------------------------------------------------------ действия со списком
def watch(cs: dict, name: str) -> str:
    if name not in cs["watch"]:
        cs["watch"].append(name)
    switched = cs["mode"] != "watch"
    cs["mode"] = "watch"
    return f"⭐ {name} — в списке." + (" Теперь уведомления только по вашему списку." if switched else "")


def unwatch(cs: dict, name: str) -> str:
    if name in cs["watch"]:
        cs["watch"].remove(name)
    if not cs["watch"]:
        cs["mode"] = "all"
        return f"☆ {name} убран. Список пуст — снова приходят все уведомления."
    return f"☆ {name} убран из списка."


def watch_top(cs: dict, items: list[dict], n: int) -> str:
    for it in items[:n]:
        if it["name"] not in cs["watch"]:
            cs["watch"].append(it["name"])
    cs["mode"] = "watch"
    return f"⭐ Слежу за топ-{n}. Уведомления — только по ним."


def set_mode(cs: dict, mode: str) -> str:
    if mode == "watch" and not cs["watch"]:
        return "Сначала выберите препараты: /top5 или /top10."
    cs["mode"] = mode
    return "🎯 Только мой список." if mode == "watch" else "🔔 Снова приходят все уведомления."


# ------------------------------------------------------------------ карточка
def card_for(name: str, items: list[dict], cards: dict) -> dict:
    if name in cards:
        return cards[name]
    it = next((x for x in items if x["name"] == name), {"name": name, "synonyms": []})
    return card_mod.build({"display": name, "synonyms": it.get("synonyms", []),
                           "score": it.get("score"), "best_track_name": it.get("track", "")})


def send_card(tg: TG, chat_id, name: str, items: list[dict], cards: dict) -> None:
    c = card_for(name, items, cards)
    for part in telegram.split_message(card_mod.to_text(c)):
        tg.call("sendMessage", chat_id=chat_id, text=part, parse_mode="HTML",
                disable_web_page_preview=True)
    tg.call("sendDocument", chat_id=chat_id, caption=f"Карточка: {c['name']}",
            files={"document": (card_mod.filename(c), card_mod.to_xlsx(c),
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


# ------------------------------------------------------------------ доступ
def allowed(tg: TG, chat: dict, user: dict | None, groups: list[str]) -> bool:
    if str(chat.get("id")) in groups:
        return True
    if chat.get("type") != "private" or not user:
        return False
    for g in groups:
        try:
            m = tg.call("getChatMember", chat_id=g, user_id=user["id"])
            if m.get("status") in MEMBER:
                return True
        except Exception:
            continue
    return False


# ------------------------------------------------------------------ обработка
def _command(text: str) -> tuple[str, str]:
    head, _, arg = text.strip().partition(" ")
    return head.split("@", 1)[0].lower(), arg.strip()


def handle(update: dict, tg: TG, st: dict, items: list[dict], cards: dict,
           groups: list[str]) -> None:
    """Одно обновление Telegram: сообщение с командой или нажатие кнопки."""
    if "callback_query" in update:
        return _callback(update["callback_query"], tg, st, items, cards, groups)
    msg = update.get("message") or {}
    chat, text = msg.get("chat") or {}, msg.get("text") or ""
    if not chat or not text:
        return None
    if not text.startswith("/") and chat.get("type") != "private":
        return None                                 # в группе бот реагирует только на команды
    if not allowed(tg, chat, msg.get("from"), groups):
        if chat.get("type") == "private":
            tg.call("sendMessage", chat_id=chat["id"],
                    text="Нет доступа: бот работает для участников группы команды радара.")
        return None
    cs = chat_settings(st, chat["id"])
    cs["title"] = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
    cs["private"] = chat.get("type") == "private"

    def reply(text_: str, kb: dict | None = None):
        tg.call("sendMessage", chat_id=chat["id"], text=text_, parse_mode="HTML",
                disable_web_page_preview=True, **({"reply_markup": kb} if kb else {}))

    if not text.startswith("/"):                    # в личке: поиск по названию
        found = find(text, items)
        if not found:
            return reply("Не нашёл такой препарат в текущем срезе. Попробуйте /top10.")
        kb = {"inline_keyboard": [[_btn(f"⭐ {n[:30]}", f"w:{key(n)}"), _btn("🗂", f"c:{key(n)}")]
                                  for n in found]}
        return reply("Нашёл:", kb)

    cmd, arg = _command(text)
    if cmd in ("/start", "/menu"):
        return reply(*menu_view(cs))
    if cmd == "/help":
        return reply(HELP)
    if cmd in ("/top5", "/top10", "/top"):
        n = 5 if cmd == "/top5" else 10 if cmd == "/top10" else max(1, min(20, int(arg) if arg.isdigit() else 10))
        return reply(*top_view(cs, items, n))
    if cmd == "/list":
        return reply(*list_view(cs, items))
    if cmd == "/status":
        return reply(f"{_mode_line(cs)}\nВ списке: {', '.join(cs['watch']) or 'пусто'}")
    if cmd == "/all":
        return reply(set_mode(cs, "all"))
    if cmd == "/only":
        return reply(set_mode(cs, "watch"))
    if cmd == "/clear":
        cs["watch"], cs["mode"] = [], "all"
        return reply("🗑 Список очищен. Приходят все уведомления.")
    if cmd in ("/watch", "/unwatch", "/card"):
        if not arg:
            return reply(*cards_menu(items, 10)) if cmd == "/card" else \
                reply(f"Напишите название: {cmd} ранозидениб")
        found = find(arg, items)
        if cmd == "/unwatch":
            found = [n for n in cs["watch"] if arg.lower() in n.lower()] or found
        if cmd == "/card" and not found:
            found = [arg]                           # карточка по данным досье, даже вне среза
        if not found:
            return reply("Не нашёл такой препарат в текущем срезе.")
        if len(found) > 1:
            kb = {"inline_keyboard": [[_btn(n[:44], f"{'c' if cmd == '/card' else 'w'}:{key(n)}")]
                                      for n in found]}
            return reply("Уточните, какой:", kb)
        name = found[0]
        if cmd == "/watch":
            return reply(watch(cs, name))
        if cmd == "/unwatch":
            return reply(unwatch(cs, name))
        return send_card(tg, chat["id"], name, items, cards)
    return reply(HELP)


def _callback(q: dict, tg: TG, st: dict, items: list[dict], cards: dict, groups: list[str]) -> None:
    msg = q.get("message") or {}
    chat = msg.get("chat") or {}
    data = q.get("data") or ""
    if not allowed(tg, chat, q.get("from"), groups):
        tg.call("answerCallbackQuery", callback_query_id=q["id"], text="Нет доступа")
        return None
    cs = chat_settings(st, chat["id"])
    toast = ""
    view = None
    watched_names = list(cs["watch"])

    def name_of(k):
        return by_key(k, items, watched_names + list(cards))

    kind, _, rest = data.partition(":")
    if kind == "top":
        view = top_view(cs, items, int(rest or 5))
    elif kind == "t":                                    # переключить ⭐ в топе
        n, _, k = rest.partition(":")
        name = name_of(k)
        if name:
            toast = unwatch(cs, name) if name in cs["watch"] else watch(cs, name)
        view = top_view(cs, items, int(n or 5))
    elif kind == "w":
        name = name_of(rest)
        toast = watch(cs, name) if name else "Препарат не найден"
    elif kind == "u":
        name = name_of(rest)
        toast = unwatch(cs, name) if name else ""
        view = list_view(cs, items)
    elif kind == "wt":
        toast = watch_top(cs, items, int(rest or 5))
        view = top_view(cs, items, int(rest or 5))
    elif kind == "m":
        toast = set_mode(cs, rest)
        view = menu_view(cs)
    elif kind == "list":
        view = list_view(cs, items)
    elif kind == "clr":
        cs["watch"], cs["mode"] = [], "all"
        toast = "Список очищен"
        view = list_view(cs, items)
    elif kind == "cl":
        view = cards_menu(items, int(rest or 5))
    elif kind == "c":
        name = name_of(rest)
        tg.call("answerCallbackQuery", callback_query_id=q["id"], text="Готовлю карточку…")
        if name:
            send_card(tg, chat["id"], name, items, cards)
        return None
    tg.call("answerCallbackQuery", callback_query_id=q["id"], text=toast[:190])
    if view and msg.get("message_id"):
        text_, kb = view
        try:
            tg.call("editMessageText", chat_id=chat["id"], message_id=msg["message_id"],
                    text=text_, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
        except RuntimeError as e:                        # «message is not modified» — не ошибка
            if "not modified" not in str(e):
                raise
    return None


# ------------------------------------------------------------------ цикл
def poll(tg: TG, groups: list[str], *, once: bool, log=print, state_path: Path | None = None,
         push=None) -> int:
    """Читает обновления и отвечает. once=True — обработать накопившееся и выйти
    (для GitHub Actions); иначе — работать постоянно с длинным опросом."""
    st = load_state(state_path)
    handled = 0
    while True:
        try:
            updates = tg.call("getUpdates", offset=st["offset"], timeout=0 if once else 25,
                              allowed_updates=["message", "callback_query"])
        except RuntimeError as e:
            if "409" in str(e) or "Conflict" in str(e):
                log("Бот уже запущен в другом месте (getUpdates занят) — выхожу.")
                return handled
            raise
        if not updates and once:
            return handled
        items, cards = ranking(), load_cards()
        for upd in updates:
            st["offset"] = upd["update_id"] + 1
            try:
                handle(upd, tg, st, items, cards, groups)
            except Exception as e:                       # одна ошибка не роняет бота
                log(f"Ошибка обработки {upd.get('update_id')}: {e}")
            handled += 1
        if updates:
            st["saved"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            save_state(st, state_path)
            if push:
                push(st)
        if once and len(updates) < 100:
            # подтвердить последние обновления, чтобы Telegram их больше не присылал
            tg.call("getUpdates", offset=st["offset"], timeout=0)
            return handled


# ------------------------------------------------------------------ получатели рассылки
def recipients(groups: list[str], st: dict | None = None) -> list[tuple[str, dict]]:
    """Кому слать сводку мониторинга: группы из TELEGRAM_CHAT_ID и личные чаты, где включён бот."""
    st = load_state() if st is None else st
    out = [(g, st["chats"].get(str(g), {"mode": "all", "watch": []})) for g in groups]
    out += [(cid, cs) for cid, cs in st["chats"].items()
            if cs.get("private") and cid not in groups]
    return out
