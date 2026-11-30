"""Экспертные оценки для шкал P, D, M: data/evidence.csv.

Отдельно от ручных данных, потому что здесь суждения (RoB 2, GRADE, баллы подкритериев),
а там — наблюдаемые факты. Механизм тот же: источник, дата, статус, журнал каждой правки,
в облаке — коммит в репозиторий.

Ключи:
  P.E1 … P.A3        балл подкритерия «70» или диапазон «60-80», «na» — неприменимо
  P.flag_safety      «да» — критический сигнал безопасности
  D.<группа>.grade   High / Moderate / Low / Very low   (группы: primary, safety, secondary)
  D.<группа>.R|I|D|H|B   нет серьёзных / серьёзные / очень серьёзные
  D.<группа>.rob.D1…D5   Low / Some concerns / High / NI
  D.<группа>.trial   id исследования, D.<группа>.outcome — формулировка исхода
  M.revenue_low|base|high, M.patients, M.access, M.hhi, M.regions, M.funding,
  M.legal_basis, M.ready_year, M.cagr_volume, M.cagr_money, M.<ID> — прямой балл
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from . import github_sync
from .manual import DATA_DIR
from .names import clean_name

STORE = DATA_DIR / "evidence.csv"
LOG = DATA_DIR / "evidence_log.csv"
CLOUD_PATH, CLOUD_LOG = "data/evidence.csv", "data/evidence_log_cloud.csv"
COLUMNS = ["molecule", "key", "value", "source", "date", "kind", "note"]
_pulled_at = 0.0


def load() -> pd.DataFrame:
    global _pulled_at
    if github_sync.enabled():
        import time
        if time.time() - _pulled_at > 30:
            try:
                text, _ = github_sync.get_file(CLOUD_PATH)
                if text is not None:
                    DATA_DIR.mkdir(parents=True, exist_ok=True)
                    STORE.write_text(text, encoding="utf-8")
                _pulled_at = time.time()
            except Exception as e:
                print(f"Оценки с GitHub не загрузились: {e}", flush=True)
    if STORE.exists():
        return pd.read_csv(STORE, dtype=str).fillna("").reindex(columns=COLUMNS, fill_value="")
    return pd.DataFrame(columns=COLUMNS)


def for_molecule(df: pd.DataFrame, mol: dict) -> dict[str, dict]:
    """Записи по любому названию молекулы (МНН, код, торговое), как у ручных данных."""
    names = set(mol.get("synonyms", [])) | {mol.get("molecule", ""), mol.get("display", "")}
    out: dict[str, dict] = {}
    for _, r in df.iterrows():
        if clean_name(r["molecule"]) in names or r["molecule"] in names:
            out[r["key"]] = {c: r[c] for c in COLUMNS if c not in ("molecule", "key")}
    return out


def set_values(molecule: str, values: dict[str, dict]) -> int:
    """values: {key: {value, source, kind, note}}. Пустое значение удаляет запись.
    Возвращает число изменений; каждое пишется в журнал."""
    global _pulled_at
    df = load()
    now = datetime.now()
    changes, keep = [], df.copy()
    for key, rec in values.items():
        mask = (keep["molecule"] == molecule) & (keep["key"] == key)
        old = keep.loc[mask, "value"].iloc[0] if mask.any() else ""
        new = str(rec.get("value", "") or "").strip()
        old_meta = keep.loc[mask, ["source", "kind", "note"]].iloc[0].to_dict() if mask.any() else {}
        same_meta = all(str(old_meta.get(c, "")) == str(rec.get(c, "") or "")
                        for c in ("source", "kind", "note"))
        if new == old and (same_meta or not new):
            continue
        keep = keep[~mask]
        if new:
            keep = pd.concat([keep, pd.DataFrame([{
                "molecule": molecule, "key": key, "value": new,
                "source": rec.get("source", "") or "", "date": now.date().isoformat(),
                "kind": rec.get("kind", "") or "", "note": rec.get("note", "") or ""}])],
                ignore_index=True)
        changes.append({"time": now.isoformat(timespec="seconds"), "molecule": molecule,
                        "key": key, "old": old, "new": new})
    if not changes:
        return 0
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    keep.sort_values(["molecule", "key"]).to_csv(STORE, index=False)
    log = pd.DataFrame(changes)
    log.to_csv(LOG, mode="a", header=not LOG.exists(), index=False)
    if github_sync.enabled():
        msg = f"Оценки P·D·M: {len(changes)} правок с сайта ({molecule})"
        github_sync.put_file(CLOUD_PATH, STORE.read_text(encoding="utf-8"), msg)
        old_log, _ = github_sync.get_file(CLOUD_LOG)
        github_sync.put_file(CLOUD_LOG, (old_log or "") + log.to_csv(index=False,
                                                                     header=old_log is None),
                             msg + " (журнал)")
        _pulled_at = 0.0
    return len(changes)


def log_count() -> int:
    n = 0
    for p in (LOG, DATA_DIR / "evidence_log_cloud.csv"):
        if p.exists() and not (github_sync.enabled() and p == LOG):
            n += len(pd.read_csv(p))
    return n
