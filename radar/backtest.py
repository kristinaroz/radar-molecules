"""Ретроспективная проверка радара (бэктест).

Вопрос: если бы радар работал раньше, заметил бы он препараты, которые российские
компании потом действительно лицензировали? Для каждой сделки строится срез «как на дату»
за 1 и 2 года до сделки, и смотрим, на каком месте оказался препарат среди всех молекул.

Как избегаем «подглядывания в будущее»:
* берём только исследования, впервые опубликованные в окне до даты отсечения;
* статус остановки/отзыва учитываем, только если запись обновлена до даты отсечения;
* результаты учитываем, только если они опубликованы до даты отсечения;
* одобрения FDA — только с датой до отсечения;
* ГРЛС, патенты, ручные данные и ChEMBL не используются ни для препарата, ни для фона:
  все молекулы в равных условиях (иначе зарегистрированный позже препарат получил бы
  штраф «уже есть в РФ», а фон — нет).

Запуск из консоли:  python -m radar.backtest
"""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

from . import snapshots
from .events import parse_date
from .names import clean_name
from .pipeline import run
from .sources import ctgov, fda

CASES_DEFAULT = Path(__file__).resolve().parent / "backtest_cases.csv"
PHASES = ["PHASE1", "PHASE2", "PHASE3"]
COUNTRIES = ["США", "Япония", "Китай"]
NEGATIVE_STATUSES = set(ctgov.STATUS_EVENT)


def out_dir() -> Path:
    return snapshots.DATA_DIR / "backtest"


def load_cases(path: str | Path | None = None) -> list[dict]:
    """Сделки: из data/backtest_cases.csv, если команда его создала, иначе встроенный список."""
    p = Path(path) if path else snapshots.DATA_DIR / "backtest_cases.csv"
    if not p.exists():
        p = CASES_DEFAULT
    with open(p, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["names"] = [n.strip() for n in r["names"].split(";") if n.strip()]
        r["deal_date"] = date.fromisoformat(r["deal_date"].strip())
    return rows


def _date_of(sm: dict, key: str) -> date | None:
    return parse_date((sm.get(key) or {}).get("date"))


def as_of(study: dict, cutoff: date) -> dict | None:
    """Запись исследования такой, какой её можно было видеть на дату cutoff.
    None — запись тогда ещё не была опубликована."""
    s = copy.deepcopy(study)
    sm = s.setdefault("protocolSection", {}).setdefault("statusModule", {})
    first = _date_of(sm, "studyFirstPostDateStruct")
    if first and first > cutoff:
        return None
    last = _date_of(sm, "lastUpdatePostDateStruct")
    if last and last > cutoff:
        # что произошло после отсечения, радар тогда знать не мог
        if sm.get("overallStatus") in NEGATIVE_STATUSES:
            sm["overallStatus"] = "UNKNOWN"
            sm.pop("whyStopped", None)
        sm["lastUpdatePostDateStruct"] = {"date": cutoff.isoformat()}
    res = _date_of(sm, "resultsFirstPostDateStruct")
    if res and res > cutoff:
        sm.pop("resultsFirstPostDateStruct", None)
        s["hasResults"] = False
    return s


def build_snapshot(cutoff: date, window_days: int, names: list[str], *,
                   max_background: int = 4000, use_fda: bool = True, fetcher=None,
                   fda_fetcher=None) -> dict:
    """Срез «как на дату»: фон — все новые исследования окна, плюс исследования препарата
    в том же окне (чтобы он не потерялся, если фон обрезан лимитом)."""
    fetcher = fetcher or ctgov.fetch
    fda_fetcher = fda_fetcher or fda.fetch
    start = cutoff - timedelta(days=window_days)
    q_bg = ctgov.build_query(start, cutoff, PHASES, COUNTRIES, date_field="StudyFirstPostDate")
    q_tg = ctgov.build_query(start, cutoff, PHASES, COUNTRIES, intervention=" OR ".join(names),
                             date_field="StudyFirstPostDate")
    background = fetcher(q_bg, max_studies=max_background)
    target = fetcher(q_tg, max_studies=500)
    by_id: dict[str, dict] = {}
    for st in background + target:
        nct = ctgov._get(st, "protocolSection", "identificationModule", "nctId", default="")
        rec = as_of(st, cutoff)
        if rec is not None:
            by_id[nct or str(len(by_id))] = rec
    raw = {"ctgov": [by_id[k] for k in sorted(by_id)]}
    sources = {"ctgov": {"status": "ok", "n": len(raw["ctgov"]), "query": q_bg,
                         "background": len(background), "target": len(target),
                         "truncated": len(background) >= max_background,
                         "tried_at": datetime.now().isoformat(timespec="seconds")}}
    if use_fda:
        q_fda = fda.build_query(start, cutoff)
        try:
            raw["fda"] = fda_fetcher(q_fda)
            sources["fda"] = {"status": "ok", "n": len(raw["fda"]), "query": q_fda}
        except Exception as e:  # FDA необязателен для проверки
            sources["fda"] = {"status": "недоступен", "error": str(e)[:200], "query": q_fda}
    return {"meta": {"period": [start.isoformat(), cutoff.isoformat()],
                     "loaded_at": cutoff.isoformat() + "T00:00:00", "phases": PHASES,
                     "countries": COUNTRIES, "condition": "", "intervention": "",
                     "sources": sources, "backtest": True},
            "raw": raw}


def rank_of(molecules: list[dict], names: list[str]) -> dict:
    """Место препарата среди видимых молекул среза (одинаковый балл — одинаковое место)."""
    wanted = {clean_name(n) for n in names}
    visible = [m for m in molecules if not m.get("hidden_reason")]
    target = next((m for m in molecules if wanted & (set(m["synonyms"]) | {m["molecule"]})), None)
    n = len(visible)
    if target is None:
        return {"found": False, "n": n}
    rank = 1 + sum(1 for m in visible if m["score"] > target["score"])
    top_pct = round(100 * rank / n, 1) if n else None
    return {"found": True, "n": n, "rank": rank, "top_pct": top_pct, "score": target["score"],
            "track": target["best_track_name"], "why": target["why"],
            "display": target["display"], "n_trials": target["n_trials"],
            "max_phase": target["max_phase"]}


def verdict(r: dict) -> str:
    if not r.get("found"):
        return "не найден: нет новых исследований в окне"
    n, rank = r["n"], r["rank"]
    if rank <= max(10, math.ceil(0.10 * n)):
        return "✓ в топ-10%"
    if rank <= math.ceil(0.25 * n):
        return "✓ в топ-25%"
    return "замечен, но ниже топ-25%"


def run_case(case: dict, lead_years: int, *, window_days: int = 180,
             max_background: int = 4000, force: bool = False, fetcher=None,
             fda_fetcher=None) -> dict:
    deal = case["deal_date"]
    try:
        cutoff = deal.replace(year=deal.year - lead_years)
    except ValueError:                       # 29 февраля
        cutoff = deal.replace(year=deal.year - lead_years, day=28)
    d = out_dir()
    d.mkdir(parents=True, exist_ok=True)
    key = f"{clean_name(case['names'][0])}_{cutoff.isoformat()}_{window_days}d"
    path = d / f"{key}.json.gz"
    if path.exists() and not force:          # повторный запуск — без сети, тот же результат
        snap = snapshots.load(path)
    else:
        snap = build_snapshot(cutoff, window_days, case["names"], max_background=max_background,
                              fetcher=fetcher, fda_fetcher=fda_fetcher)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
    res = run(snap, grls_index=None, manual_df=None, cache={}, today=cutoff)
    r = rank_of(res["molecules"], case["names"])
    src = snap["meta"]["sources"]["ctgov"]
    r.update({"drug": case["drug"], "partner_ru": case["partner_ru"],
              "developer": case["developer"], "deal_date": deal.isoformat(),
              "lead_years": lead_years, "cutoff": cutoff.isoformat(),
              "window_days": window_days, "background_trials": src.get("n"),
              "truncated": src.get("truncated", False), "source": case.get("source", ""),
              "snapshot": path.name})
    r["verdict"] = verdict(r)
    return r


def run_all(cases: list[dict] | None = None, leads: tuple[int, ...] = (1, 2), *,
            window_days: int = 180, max_background: int = 4000, force: bool = False,
            progress=None, fetcher=None, fda_fetcher=None) -> list[dict]:
    cases = cases if cases is not None else load_cases()
    jobs = [(c, y) for c in cases for y in leads]
    results = []
    for i, (case, lead) in enumerate(jobs, 1):
        if progress:
            progress(i, len(jobs), f"{case['drug']}: за {lead} г. до сделки")
        try:
            results.append(run_case(case, lead, window_days=window_days,
                                    max_background=max_background, force=force,
                                    fetcher=fetcher, fda_fetcher=fda_fetcher))
        except Exception as e:               # сеть: отмечаем и идём дальше
            results.append({"drug": case["drug"], "partner_ru": case["partner_ru"],
                            "deal_date": case["deal_date"].isoformat(), "lead_years": lead,
                            "found": False, "verdict": f"ошибка загрузки: {str(e)[:120]}",
                            "source": case.get("source", "")})
    save_results(results, window_days)
    return results


def summary(results: list[dict]) -> dict[int, dict]:
    """Сколько препаратов радар поставил бы в топ-10% и топ-25% — по каждому сроку."""
    out: dict[int, dict] = {}
    for r in results:
        s = out.setdefault(r["lead_years"], {"total": 0, "top10": 0, "top25": 0, "found": 0})
        if r["verdict"].startswith("ошибка"):
            continue
        s["total"] += 1
        s["found"] += bool(r.get("found"))
        s["top10"] += r["verdict"] == "✓ в топ-10%"
        s["top25"] += r["verdict"] in ("✓ в топ-10%", "✓ в топ-25%")
    return out


def save_results(results: list[dict], window_days: int) -> Path:
    d = out_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / "results.json"
    p.write_text(json.dumps({"run_at": datetime.now().isoformat(timespec="seconds"),
                             "window_days": window_days, "results": results},
                            ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def load_results() -> dict | None:
    p = out_dir() / "results.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ретроспективная проверка радара на реальных сделках")
    ap.add_argument("--cases", help="CSV со сделками (по умолчанию встроенный список)")
    ap.add_argument("--lead", type=int, nargs="+", default=[1, 2], help="за сколько лет до сделки")
    ap.add_argument("--window", type=int, default=180, help="окно новых исследований, дней")
    ap.add_argument("--max", type=int, default=4000, help="максимум исследований фона")
    ap.add_argument("--force", action="store_true", help="скачать заново, не брать сохранённое")
    a = ap.parse_args(argv)
    res = run_all(load_cases(a.cases), tuple(a.lead), window_days=a.window,
                  max_background=a.max, force=a.force,
                  progress=lambda i, n, t: print(f"[{i}/{n}] {t}", flush=True))
    print()
    for r in res:
        place = (f"место {r['rank']} из {r['n']} (топ-{r['top_pct']}%), балл {r['score']:g}"
                 if r.get("found") else "—")
        print(f"{r['drug']:<26} за {r['lead_years']} г.: {place} · {r['verdict']}")
    for lead, s in sorted(summary(res).items()):
        print(f"За {lead} г. до сделки: в топ-10% — {s['top10']} из {s['total']}, "
              f"в топ-25% — {s['top25']} из {s['total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
