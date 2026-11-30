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

from radar import digest, enrich, manual, snapshots, telegram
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
    if old_state is None:
        log("Первый запуск: запоминаю состояние, уведомлений о «новом» не шлю.")
        text = (f"✅ <b>Радар молекул запущен</b>\nОтслеживаю: {', '.join(countries)}, "
                f"последние {args.days} дней. Молекул в срезе: {len(result['molecules'])}.\n"
                "Дальше буду присылать только изменения.")
    else:
        ch = digest.changes(old_state, new_state, min_score=args.min_score,
                            min_change=args.min_change)
        log("Изменения: " + ", ".join(f"{k}={len(v)}" for k, v in ch.items()))
        text = digest.format_message(ch, total=len(result["molecules"]), sources=sources,
                                     site_url=args.site_url)
    digest.save_state(new_state)
    if args.top:
        top = digest.format_top(new_state, n=args.top, total=len(result["molecules"]),
                                site_url=args.site_url)
        text = f"{text}\n\n{top}" if text else top

    if not text:
        log("Важных изменений нет — сообщение не отправлено.")
    elif args.dry_run or not telegram.configured():
        if not args.dry_run:
            log("Telegram не настроен (нет TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). Сводка:")
        print(text)
    else:
        log(f"Отправлено в Telegram сообщений: {telegram.send(text)}")
    return 0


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
