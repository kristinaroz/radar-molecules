"""Сводка изменений для уведомлений: что нового между прошлым и текущим запуском.

Сравнение идёт с компактным состоянием прошлого запуска (data/monitor/state.json),
поэтому не нужно хранить все сырые срезы. Отбирается только важное, чтобы не спамить.
"""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STATE = DATA_DIR / "monitor" / "state.json"
IMPORTANT = {"results": "результаты", "approval": "одобрение", "new_indication": "новое показание",
             "withdrawn": "отзыв исследования", "stopped": "остановка исследования",
             "suspended": "приостановка исследования", "refusal": "отказ регулятора",
             "new_trial": "новое исследование", "submission": "подача заявки"}
NEGATIVE = {"withdrawn", "stopped", "suspended", "refusal"}
LABEL_TO_TYPE = {
    "Результаты": "results", "Регистрация: одобрение": "approval",
    "Регистрация: новое показание": "new_indication", "Отзыв исследования": "withdrawn",
    "Остановка исследования": "stopped", "Приостановка исследования": "suspended",
    "Регистрация: отказ или отзыв": "refusal",
    "Новый протокол / новое исследование": "new_trial",
    "Регистрация: подача или принятие заявки": "submission",
}


def compact(molecules: list[dict]) -> dict:
    """То, что нужно помнить о прошлом запуске."""
    return {m["display"]: {
        "score": m["score"], "track": m["best_track_name"], "areas": m["areas"],
        "events": sorted({f"{t['id']}|{t['event']}" for t in m["trials"]}),
        "url": next((t["url"] for t in m["trials"] if t["url"]), ""),
        "synonyms": m["synonyms"][:10],
        "hidden": bool(m.get("hidden_reason")),
    } for m in molecules}


def load_state() -> dict | None:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True),
                     encoding="utf-8")


def _find_old(old: dict, name: str, synonyms: list[str]):
    if name in old:
        return old[name]
    for k, v in old.items():           # молекулу могли переименовать после склейки
        if set(synonyms) & set(v.get("synonyms", [])):
            return v
    return None


def changes(old: dict, new: dict, *, min_score: float = 40, min_change: float = 5) -> dict:
    out = {"new": [], "up": [], "down": [], "alerts": []}
    for name, m in sorted(new.items(), key=lambda kv: -kv[1]["score"]):
        if m.get("hidden"):        # описательные названия и старые препараты — без уведомлений
            continue
        prev = _find_old(old, name, m["synonyms"])
        fresh = sorted(set(m["events"]) - set(prev["events"] if prev else []))
        kinds = []
        for e in fresh:
            sid, label = e.split("|", 1)
            t = LABEL_TO_TYPE.get(label)
            if t in IMPORTANT:
                kinds.append((t, sid))
        reason = "; ".join(f"{IMPORTANT[t]} ({sid})" for t, sid in kinds[:3])
        item = {"name": name, "score": m["score"], "track": m["track"], "areas": m["areas"],
                "url": m["url"], "reason": reason}
        if prev is None:
            if m["score"] >= min_score:
                out["new"].append(item)
            continue
        delta = round(m["score"] - prev["score"], 1)
        item["old"] = prev["score"]
        if any(t in NEGATIVE for t, _ in kinds) and (m["areas"] or prev["score"] >= min_score):
            out["alerts"].append(item)
        elif delta >= min_change:
            out["up"].append(item)
        elif delta <= -min_change:
            out["down"].append(item)
        elif m["score"] >= min_score and any(t in ("approval", "new_indication", "results")
                                             for t, _ in kinds):
            out["up"].append(item)     # важное событие без большого сдвига балла
    return out


SCALE = [(90, "✅", "очень перспективно"), (70, "✴️", "перспективно"),
         (50, "🔸", "умеренно"), (0, "⚪", "низкий приоритет")]


def badge(score: float) -> tuple[str, str]:
    """Значок и словесная категория балла: ✅ 90–100, ✴️ 70–89, 🔸 50–69, ⚪ 0–49."""
    return next((e, w) for cut, e, w in SCALE if score >= cut)


def legend() -> str:
    bounds = ["90–100", "70–89", "50–69", "0–49"]
    return "Шкала: " + " · ".join(f"{e} {b} {w}" for (_, e, w), b in zip(SCALE, bounds))


def _line(it: dict) -> str:
    areas = f", {', '.join(it['areas'])}" if it["areas"] else ""
    move = f"{it['old']:g} → {it['score']:g}" if "old" in it else f"{it['score']:g} баллов"
    link = f' · <a href="{html.escape(it["url"])}">источник</a>' if it["url"] else ""
    why = f"\n   {html.escape(it['reason'])}" if it["reason"] else ""
    e, w = badge(it["score"])
    return (f"{e} <b>{html.escape(it['name'])}</b> — {move}, {w} ({html.escape(it['track'])}"
            f"{html.escape(areas)}){link}{why}")


def format_message(ch: dict, *, total: int, sources: dict, site_url: str = "",
                   limit: int = 8) -> str | None:
    blocks = [("🆕 Новые кандидаты", ch["new"]), ("📈 Приоритет вырос", ch["up"]),
              ("📉 Приоритет снизился", ch["down"]), ("⚠️ Тревожные сигналы", ch["alerts"])]
    if not any(items for _, items in blocks):
        return None
    lines = [f"🔔 <b>Радар молекул</b> · {datetime.now():%d.%m.%Y %H:%M}"]
    for title, items in blocks:
        if items:
            lines.append(f"\n<b>{title}</b>")
            lines += [_line(it) for it in items[:limit]]
            if len(items) > limit:
                lines.append(f"   …и ещё {len(items) - limit}")
    bad = [k for k, v in sources.items() if v.get("status") != "ok"]
    lines.append(f"\nВсего молекул в срезе: {total}"
                 + (f" · недоступны: {', '.join(bad)}" if bad else ""))
    lines.append(f"<i>{legend()}</i>")
    if site_url:
        lines.append(f'<a href="{html.escape(site_url)}">Открыть радар</a>')
    return "\n".join(lines)


def format_top(state: dict, *, n: int = 10, total: int, site_url: str = "") -> str:
    """Текущий топ радара — по запросу (--top N), независимо от того, были ли изменения."""
    items = [{"name": k, **v} for k, v in state.items() if not v.get("hidden")]
    items.sort(key=lambda it: -it["score"])
    lines = [f"📋 <b>Радар молекул: текущий топ-{n}</b> · {datetime.now():%d.%m.%Y %H:%M}"]
    for i, it in enumerate(items[:n], 1):
        areas = f", {', '.join(it['areas'])}" if it["areas"] else ""
        link = f' · <a href="{html.escape(it["url"])}">источник</a>' if it["url"] else ""
        e, w = badge(it["score"])
        lines.append(f"{i}. {e} <b>{html.escape(it['name'])}</b> — {it['score']:g}, {w} "
                     f"({html.escape(it['track'])}{html.escape(areas)}){link}")
    lines.append(f"\nВсего молекул в срезе: {total}")
    lines.append(f"<i>{legend()}</i>")
    if site_url:
        lines.append(f'<a href="{html.escape(site_url)}">Открыть радар</a>')
    return "\n".join(lines)


def _matches(name: str, watch: list[str], state: dict) -> bool:
    if name in watch:
        return True
    syn = set(state.get(name, {}).get("synonyms", []))
    return any(w in syn or set(state.get(w, {}).get("synonyms", [])) & syn for w in watch)


def filter_changes(ch: dict, watch: list[str], state: dict) -> dict:
    """Только изменения по препаратам из списка чата (режим «только мой список» в боте)."""
    return {k: [it for it in items if _matches(it["name"], watch, state)] for k, items in ch.items()}


def format_watchlist(state: dict, watch: list[str], *, site_url: str = "") -> str:
    """Текущие баллы препаратов из списка чата — вместо общего топа."""
    lines = [f"⭐ <b>Ваш список</b> · {datetime.now():%d.%m.%Y %H:%M}"]
    for name in watch:
        it = state.get(name)
        if it is None:
            lines.append(f"⚪ <b>{html.escape(name)}</b> — нет в текущем срезе")
            continue
        e, w = badge(it["score"])
        link = f' · <a href="{html.escape(it["url"])}">источник</a>' if it.get("url") else ""
        lines.append(f"{e} <b>{html.escape(name)}</b> — {it['score']:g}, {w} "
                     f"({html.escape(it['track'])}){link}")
    lines.append(f"<i>{legend()}</i>")
    if site_url:
        lines.append(f'<a href="{html.escape(site_url)}">Открыть радар</a>')
    return "\n".join(lines)
