"""Срезы: каждая загрузка сохраняется с сырыми ответами источников, параметрами запроса,
датой загрузки и статусом каждого источника. Срез открывается без сети, а повторный
разбор того же среза даёт тот же результат."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path

from .sources import ctgov, fda, ictrp

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"


def collect(start: date, end: date, *, phases: list[str], countries: list[str],
            condition: str = "", intervention: str = "", use_ctgov: bool = True,
            use_fda: bool = True, ictrp_file: str | Path | None = None,
            max_studies: int = 1000) -> dict:
    """Опрашивает источники. Ошибка одного источника не останавливает остальные:
    его статус «недоступен» с временем попытки попадает в срез."""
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

    if use_ctgov:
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
    """Все срезы, новые сверху: ручные (srez_) и автоматические (srez_auto_)."""
    if not SNAPSHOT_DIR.exists():
        return []
    files = list(SNAPSHOT_DIR.glob("srez_*.json")) + list(SNAPSHOT_DIR.glob("srez_*.json.gz"))
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def rotate(prefix: str = "srez_auto", keep: int = 48) -> int:
    """Удаляет старые автоматические срезы, оставляя последние keep. Ручные не трогает."""
    files = sorted(SNAPSHOT_DIR.glob(f"{prefix}_*"), key=lambda p: p.name, reverse=True)
    for p in files[keep:]:
        p.unlink()
    return max(0, len(files) - keep)
