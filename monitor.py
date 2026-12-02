"""Мониторинг радара: собирает свежий срез, сравнивает с прошлым запуском и присылает
в Telegram только важные изменения.

Примеры:
  python monitor.py                      # один запуск (для cron и GitHub Actions)
  python monitor.py --every 3600         # бесконечно, раз в час (для сервера / Docker)
  python monitor.py --dry-run            # ничего не отправлять, только напечатать сводку
  python monitor.py --full               # скачать всё окно заново (без догрузки)
  python monitor.py --top 10             # прислать текущий топ-10, даже если изменений нет

Срез сохраняется раз в сутки (--save-every 24), а проверка изменений идёт при каждом запуске.
ClinicalTrials.gov догружается только с даты прошлого среза — так быстрее и меньше таймаутов.

Telegram: переменные TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID или файл .env (см. .env.example).
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timedelta

from radar import ai_agent, bot, card, digest, enrich, evidence, evidence_store, manual, snapshots, telegram
from radar import refdata
from radar.grls import build_index, load_grls
from radar.patents import load_orange_book
from radar.pipeline import run


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def once(args) -> int:
    today = date.today()
    countries = [c.strip() for c in args.countries.split(",") if c.strip()]
    base_path = snapshots.latest("srez_auto") if args.incremental else None
    base = snapshots.load(base_path) if base_path else None
    snap = snapshots.collect(today - timedelta(days=args.days), today,
                             phases=args.phases.split(","), countries=countries,
                             condition=args.condition, max_studies=args.max_studies,
                             base=base, base_name=base_path.name if base_path else "")
    inc = snap["meta"]["sources"].get("ctgov", {}).get("incremental")
    log(f"ClinicalTrials.gov: догрузка с {inc['since']} поверх {inc['base']}" if inc
        else "ClinicalTrials.gov: полная загрузка окна")
    sources = snap["meta"]["sources"]
    for name, v in sources.items():
        log(f"{name}: {v['status']} {v.get('n', '')} {v.get('error', '')[:120]}")
    if all(v["status"] != "ok" for v in sources.values()):
        log("Все источники недоступны — срез не сохранён, сравнение пропущено.")
        return 1

    if args.save_snapshots:
        last = snapshots.stamp_of(base_path) if base_path else None
        age_h = (datetime.now() - last).total_seconds() / 3600 if last else None
        if age_h is None or age_h >= args.save_every:
            path = snapshots.save(snap, prefix="srez_auto")
            removed = snapshots.rotate("srez_auto", keep=args.keep)
            log(f"Срез сохранён: {path.name}; удалено старых: {removed}")
        else:
            log(f"Срез не сохраняю: прошлый сделан {age_h:.1f} ч назад "
                f"(сохраняю раз в {args.save_every} ч, состояние для сравнения обновится)")

    grls_path = args.grls or refdata.grls_file()          # data/grls.xlsx подхватывается сам
    grls_index = build_index(load_grls(grls_path)) if grls_path else None
    age = refdata.orange_age_days()
    if age is None or age > 30:                    # Orange Book сам скачивается с сайта FDA
        try:
            refdata.download_orange_book()
            log("Orange Book: свежий архив скачан с сайта FDA")
        except Exception as e:
            log(f"Orange Book с сайта FDA не скачался: {str(e)[:120]}")
    ob = refdata.orange_files()
    orange = load_orange_book(*ob) if ob else None
    manual_df = manual.load()
    cache = enrich.load_cache()
    result = run(snap, grls_index=grls_index, manual_df=manual_df, cache=cache, orange=orange)
    if args.enrich:
        names = [n for m in result["molecules"][:args.enrich * 2] if not m["auto"]
                 for n in [m["display"]]][:args.enrich]
        cache, asked = enrich.enrich(names, cache, max_new=args.enrich)
        log(f"Автозаполнение ChEMBL/PubChem: запросов {asked}")
        if asked:
            result = run(snap, grls_index=grls_index, manual_df=manual_df, cache=cache, orange=orange)

    new_state = digest.compact(result["molecules"])
    old_state = digest.load_state()
    ch = None
    if old_state is None:
        log("Первый запуск: запоминаю состояние, уведомлений о «новом» не шлю.")
    else:
        ch = digest.changes(old_state, new_state, min_score=args.min_score,
                            min_change=args.min_change)
        log("Изменения: " + ", ".join(f"{k}={len(v)}" for k, v in ch.items()))
    digest.save_state(new_state)
    try:
        n_cards = save_cards(result["molecules"], new_state)
        log(f"Карточки препаратов для бота: {n_cards}")
    except Exception as e:                      # карточки не должны мешать уведомлениям
        log(f"Карточки не обновлены: {e}")

    if args.ai:
        run_ai(result["molecules"], args.ai)

    _, groups = telegram.config()
    subs = bot.recipients(groups) or [("", {"mode": "all", "watch": []})]
    sent = 0
    for chat, cs in subs:
        watch = cs.get("watch", []) if cs.get("mode") == "watch" else []
        text = message_for(ch, new_state, watch, args, countries, len(result["molecules"]), sources)
        if not text:
            log(f"{chat or 'сводка'}: важных изменений нет — сообщение не отправлено.")
        elif args.dry_run or not telegram.configured() or not chat:
            if not args.dry_run:
                log("Telegram не настроен (нет TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). Сводка:")
            print(f"--- {chat or 'все'}{' · только список: ' + ', '.join(watch) if watch else ''}")
            print(text)
        else:
            try:
                sent += telegram.send(text, chats=[chat])
            except Exception as e:               # один закрытый чат не мешает остальным
                log(f"Не отправлено в {chat}: {e}")
    if sent:
        log(f"Отправлено в Telegram сообщений: {sent}")
    return 0


def run_ai(molecules: list[dict], n: int, max_age_days: int = 7) -> None:
    """ИИ-агент для топ-N: только если подключён YandexGPT (YANDEX_API_KEY) и находкам больше недели."""
    if not ai_agent.enabled():
        log("ИИ-агент: YandexGPT не подключён (YANDEX_API_KEY) — пропускаю.")
        return
    for m in [x for x in molecules if not x.get("hidden_reason")][:n]:
        rec = ai_agent.load_for(m)
        fresh = rec and rec.get("mode") == "live" and (
            datetime.now() - datetime.strptime(rec["run_at"], "%Y-%m-%d %H:%M")).days < max_age_days
        if fresh:
            continue
        try:
            rec = ai_agent.run(m["display"], m.get("synonyms", [])[:8])
            log(f"ИИ-агент: {m['display']} — фактов {len(rec['facts'])}")
        except Exception as e:
            log(f"ИИ-агент: {m['display']} — ошибка {str(e)[:120]}")


def message_for(ch: dict | None, state: dict, watch: list[str], args, countries: list[str],
                total: int, sources: dict) -> str | None:
    """Сообщение для одного чата: все изменения или только по его списку из бота."""
    if ch is None:
        text = (f"✅ <b>Радар молекул запущен</b>\nОтслеживаю: {', '.join(countries)}, "
                f"последние {args.days} дней. Молекул в срезе: {total}.\n"
                "Дальше буду присылать только изменения.")
    else:
        part = digest.filter_changes(ch, watch, state) if watch else ch
        text = digest.format_message(part, total=total, sources=sources, site_url=args.site_url)
        if text and watch:
            text = text.replace("🔔 <b>Радар молекул</b>", "🔔 <b>Радар молекул · ваш список</b>", 1)
    if args.top:
        top = (digest.format_watchlist(state, watch, site_url=args.site_url) if watch else
               digest.format_top(state, n=args.top, total=total, site_url=args.site_url))
        text = f"{text}\n\n{top}" if text else top
    return text


def save_cards(molecules: list[dict], state: dict, top: int = 10) -> int:
    """Карточки препаратов для бота (data/cards/cards.json): топ, списки чатов и кандидаты с досье."""
    watched = {n for _, cs in bot.recipients(telegram.config()[1]) for n in cs.get("watch", [])}
    defaults = card.load_defaults()
    dossier = set(defaults) | {card.clean_name(k) for k in defaults}
    visible = [m for m in molecules if not m.get("hidden_reason")]
    pick = visible[:top] + [m for m in molecules
                            if m["display"] in watched or card._names(m) & dossier]
    ev_df = evidence_store.load()
    cards, seen = {}, set()
    for m in pick:
        if m["display"] in seen:
            continue
        seen.add(m["display"])
        rows = evidence_store.for_molecule(ev_df, m)
        try:
            ev = evidence.evaluate(m, rows, molecules)
        except Exception:
            ev = None
        cards[m["display"]] = card.build(m, rows, ev, defaults)
    bot.save_cards(cards)
    return len(cards)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--days", type=int, default=30, help="окно: записи, обновлённые за N дней")
    p.add_argument("--countries", default="США,Япония,Китай")
    p.add_argument("--phases", default="PHASE1,PHASE2,PHASE3")
    p.add_argument("--condition", default="", help="болезнь (англ.), пусто — все")
    p.add_argument("--max-studies", type=int, default=2000)
    p.add_argument("--min-score", type=float, default=40, help="порог для «новых кандидатов»")
    p.add_argument("--min-change", type=float, default=5, help="порог изменения балла")
    p.add_argument("--enrich", type=int, default=20, help="новых запросов в ChEMBL/PubChem")
    p.add_argument("--grls", default="", help="путь к выгрузке ГРЛС (по умолчанию data/grls.xlsx, если есть)")
    p.add_argument("--keep", type=int, default=30, help="сколько автосрезов хранить")
    p.add_argument("--save-every", type=float, default=24,
                   help="сохранять срез не чаще чем раз в N часов (репозиторий не раздувается)")
    p.add_argument("--full", dest="incremental", action="store_false",
                   help="скачивать всё окно заново, без догрузки поверх прошлого среза")
    p.add_argument("--no-snapshots", dest="save_snapshots", action="store_false",
                   help="не сохранять сырые срезы (только состояние для сравнения)")
    p.add_argument("--site-url", default="", help="ссылка на сайт радара для сообщений")
    p.add_argument("--every", type=int, default=0, help="повторять каждые N секунд")
    p.add_argument("--top", type=int, default=0,
                   help="дополнительно прислать текущий топ-N (даже без изменений)")
    p.add_argument("--ai", type=int, default=0,
                   help="ИИ-агент (ГРЛС, Япония, Китай) для топ-N; нужен YANDEX_API_KEY")
    p.add_argument("--dry-run", action="store_true", help="не отправлять, только напечатать")
    args = p.parse_args()

    if not args.every:
        return once(args)
    while True:                       # режим сервера: работает, пока не остановят
        try:
            once(args)
        except Exception as e:        # один сбой не должен останавливать мониторинг
            log(f"Ошибка запуска: {e}")
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
