"""Срезы: каждая загрузка сохраняется с сырыми ответами источников, параметрами запроса,
датой загрузки и статусом каждого источника. Срез открывается без сети, а повторный
разбор того же среза даёт тот же результат."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from .sources import ctgov, fda, ictrp

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"


def collect(start: date, end: date, *, phases: list[str], countries: list[str],
            condition: str = "", intervention: str = "", use_ctgov: bool = True,
            use_fda: bool = True, ictrp_file: str | Path | None = None,
            max_studies: int = 1000, base: dict | None = None, base_name: str = "",
            overlap_days: int = 1) -> dict:
    """Опрашивает источники. Ошибка одного источника не останавливает остальные:
    его статус «недоступен» с временем попытки попадает в срез.

    base — прошлый срез с теми же параметрами: тогда из ClinicalTrials.gov скачиваются
    только записи, обновлённые после него (с запасом overlap_days), и вливаются в прошлые.
    Получается тот же срез за всё окно, но в десятки раз меньше запросов."""
    loaded_at = datetime.now().isoformat(timespec="seconds")
    snap = {"meta": {"period": [start.isoformat(), end.isoformat()], "loaded_at": loaded_at,
                     "phases": phases, "countries": countries, "condition": condition,
                     "intervention": intervention, "sources": {}},
            "raw": {}}

    def run(name, query, fn):
        tried = datetime.now().isoformat(timespec="seconds")
        print(f"[{tried}] Опрашиваю {name}…", flush=True)
        try:
            data = fn()
            snap["raw"][name] = data
            snap["meta"]["sources"][name] = {"status": "ok", "n": len(data), "query": query,
                                             "tried_at": tried}
        except Exception as e:  # сеть, таймаут, формат файла
            snap["meta"]["sources"][name] = {"status": "недоступен", "error": str(e)[:300],
                                             "query": query, "tried_at": tried}

    since = incremental_since(base, start, phases=phases, countries=countries,
                              condition=condition, intervention=intervention,
                              overlap_days=overlap_days) if use_ctgov else None
    if use_ctgov and since:
        q = ctgov.build_query(since, end, phases, countries, condition, intervention)
        run("ctgov", q, lambda: merge_ctgov(base["raw"]["ctgov"],
                                            ctgov.fetch(q, max_studies=max_studies), start))
        src = snap["meta"]["sources"]["ctgov"]
        src["incremental"] = {"base": base_name, "since": since.isoformat()}
        if src["status"] != "ok":            # сеть упала — оставляем прошлые записи окна
            snap["raw"]["ctgov"] = merge_ctgov(base["raw"]["ctgov"], [], start)
            src["status"], src["n"] = "из прошлого среза", len(snap["raw"]["ctgov"])
    elif use_ctgov:
        q = ctgov.build_query(start, end, phases, countries, condition, intervention)
        run("ctgov", q, lambda: ctgov.fetch(q, max_studies=max_studies))
    if use_fda and "США" in countries:
        q = fda.build_query(start, end)
        run("fda", q, lambda: fda.fetch(q))
    if ictrp_file:
        run("ictrp", {"file": Path(ictrp_file).name}, lambda: ictrp.read_export(ictrp_file))
    return snap


def to_events(snap: dict) -> list[dict]:
    meta, raw = snap["meta"], snap["raw"]
    start, end = (date.fromisoformat(d) for d in meta["period"])
    loaded = meta["loaded_at"]
    events = []
    if "ctgov" in raw:
        events += ctgov.to_events(raw["ctgov"], start, end, loaded)
    if "fda" in raw:
        events += fda.to_events(raw["fda"], start, end, loaded)
    if "ictrp" in raw:
        # записи ClinicalTrials.gov из ICTRP не дублируем — они уже пришли напрямую
        regs = {"jRCT", "JPRN", "ChiCTR", "CDE"} if "ctgov" in raw else None
        events += ictrp.to_events(raw["ictrp"], start, end, loaded, only_registries=regs)
    return events


def save(snap: dict, prefix: str = "srez") -> Path:
    """Сохраняет срез в сжатом виде (.json.gz): ежечасный мониторинг не забивает диск."""
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = f"{prefix}_{datetime.now():%Y-%m-%d_%H%M%S}"
    path, n = SNAPSHOT_DIR / f"{stamp}.json.gz", 1
    while path.exists():                       # два среза в одну секунду не затирают друг друга
        n += 1
        path = SNAPSHOT_DIR / f"{stamp}_{n}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    return path


def load(path: str | Path) -> dict:
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text(encoding="utf-8"))


def list_all() -> list[Path]:
    """Все срезы, новые сверху: ручные (srez_) и автоматические (srez_auto_).
    Порядок — по времени в имени файла (после git clone все файлы «новые» по mtime)."""
    if not SNAPSHOT_DIR.exists():
        return []
    files = list(SNAPSHOT_DIR.glob("srez_*.json")) + list(SNAPSHOT_DIR.glob("srez_*.json.gz"))
    return sorted(files, key=lambda p: (stamp_of(p) or datetime.fromtimestamp(p.stat().st_mtime)),
                  reverse=True)


def rotate(prefix: str = "srez_auto", keep: int = 48) -> int:
    """Удаляет старые автоматические срезы, оставляя последние keep. Ручные не трогает."""
    files = sorted(SNAPSHOT_DIR.glob(f"{prefix}_*"), key=lambda p: p.name, reverse=True)
    for p in files[keep:]:
        p.unlink()
    return max(0, len(files) - keep)


# ---------------------------------------------------------------- догрузка только нового
def _last_update(study: dict) -> date | None:
    d = ((study.get("protocolSection", {}).get("statusModule", {}) or {})
         .get("lastUpdatePostDateStruct") or {}).get("date")
    try:
        return date.fromisoformat(d[:10]) if d and len(d) >= 10 else None
    except ValueError:
        return None


def _nct(study: dict) -> str:
    return (study.get("protocolSection", {}).get("identificationModule", {}) or {}).get("nctId", "")


def merge_ctgov(base_records: list[dict], fresh: list[dict], start: date) -> list[dict]:
    """Прошлые записи, ещё попадающие в окно, + свежие (свежая версия заменяет старую)."""
    by_id: dict[str, dict] = {}
    for st in base_records:
        lu = _last_update(st)
        if lu is None or lu >= start:
            by_id[_nct(st)] = st
    for st in fresh:
        by_id[_nct(st)] = st
    return [by_id[k] for k in sorted(by_id)]


def incremental_since(base: dict | None, start: date, *, phases, countries, condition="",
                      intervention="", overlap_days: int = 1) -> date | None:
    """С какой даты догружать. None — догрузка невозможна, нужен полный запрос."""
    if not base or "ctgov" not in base.get("raw", {}):
        return None
    m = base["meta"]
    if (m.get("phases") != phases or m.get("countries") != countries
            or (m.get("condition") or "") != condition
            or (m.get("intervention") or "") != intervention
            or m.get("sources", {}).get("ctgov", {}).get("status") != "ok"):
        return None
    loaded = datetime.fromisoformat(m["loaded_at"]).date()
    since = loaded - timedelta(days=overlap_days)
    if since <= start:                       # прошлый срез слишком старый — проще скачать всё
        return None
    return since


def stamp_of(path: Path) -> datetime | None:
    """Время среза из имени файла (mtime на GitHub — время checkout, ему верить нельзя)."""
    import re
    mt = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{6})", path.name)
    if not mt:
        return None
    return datetime.strptime(mt.group(1) + mt.group(2), "%Y-%m-%d%H%M%S")


def latest(prefix: str = "srez_auto") -> Path | None:
    if not SNAPSHOT_DIR.exists():
        return None
    files = sorted(SNAPSHOT_DIR.glob(f"{prefix}_*"), key=lambda p: p.name, reverse=True)
    return files[0] if files else None


MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]


def human(path_or_name) -> str:
    """«29 ноября 2026, 01:02 · автоматический» вместо имени файла."""
    p = Path(str(path_or_name))
    st = stamp_of(p)
    kind = "автоматический" if p.name.startswith("srez_auto") else "ручной"
    if not st:
        return p.name
    return f"{st.day} {MONTHS[st.month - 1]} {st.year}, {st:%H:%M} · {kind}"


def human_dt(iso_text: str) -> str:
    try:
        d = datetime.fromisoformat(iso_text)
    except (TypeError, ValueError):
        return str(iso_text)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M}"
