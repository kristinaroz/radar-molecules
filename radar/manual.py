"""Ручные данные эксперта: то, что не берётся из API (патенты РФ, закупки, SMILES,
права, пометки к досье). Каждое значение хранится с источником, датой и признаком
«наблюдение» или «оценка». Каждое изменение пишется в журнал — кейс учитывает
объём ручных исправлений."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from . import github_sync

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STORE = DATA_DIR / "manual_inputs.csv"
LOG = DATA_DIR / "manual_log.csv"
COLUMNS = ["molecule", "field", "value", "source", "date", "kind"]

FIELDS = {
    "patent_ru_expiry_year": "Год окончания ключевого патента в РФ/ЕАЭС",
    "patent_type": "Тип ключевого патента: вещество / способ / соль / форма / применение",
    "market_rub_year": "Объём рынка РФ, ₽ в год (Курсор, ЕИС)",
    "rf_alternatives": "Число альтернатив в РФ для той же когорты",
    "ru_partner": "Права на РФ уже отданы партнёру: да / нет",
    "developer_country": "Страна разработчика: Китай / Япония / США / другая",
    "developer_city": "Город разработчика (англ. или рус.: Shanghai / Шанхай) — точка на глобусе",
    "developer_company": "Компания-разработчик",
    "smiles": "SMILES структуры (из PubChem или ChEMBL)",
    "inchikey": "InChIKey (если нет SMILES)",
    "api_manufacturers_rf": "Число производителей готовой формы в РФ (спрос на АФС)",
    "import_single_country": "Субстанция ввозится из одной страны: да / нет",
    "transfer_open": "Разработчик открыт к трансферу: да / нет",
    "reg_path_clear": "Понятен путь регистрации в РФ: да / нет",
    "approved_in": "Одобрен в (США, Япония, Китай — через запятую)",
    "regulator_refusal": "Отказ регулятора или отзыв заявки: да / нет",
    "primary_endpoint_failed": "Провал первичной конечной точки: да / нет",
    "dossier_action": "Досье: рекомендуемое действие",
    "dossier_basis": "Досье: главное основание (одна фраза с числом)",
    "dossier_risk": "Досье: основной риск",
    "dossier_review": "Досье: условие пересмотра",
    "cohort": "Досье: когорта (стадия, метастазы, линия, биомаркёры)",
    "mechanism": "Досье: мишень и механизм",
}


CLOUD_LOG = "data/manual_log_cloud.csv"     # журнал правок облачного сайта (в репозитории)
_pulled_at = 0.0


def _pull_from_github(max_age_s: float = 30) -> None:
    """В облаке: свежая таблица ручных данных из репозитория (не чаще раза в 30 с)."""
    global _pulled_at
    import time
    if time.time() - _pulled_at < max_age_s:
        return
    try:
        text, _ = github_sync.get_file("data/manual_inputs.csv")
        if text is not None:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            STORE.write_text(text, encoding="utf-8")
        _pulled_at = time.time()
    except Exception as e:                    # сеть: работаем с тем, что есть на диске
        print(f"Ручные данные с GitHub не загрузились: {e}", flush=True)


def load() -> pd.DataFrame:
    if github_sync.enabled():
        _pull_from_github()
    if STORE.exists():
        df = pd.read_csv(STORE, dtype=str).fillna("")
        return df.reindex(columns=COLUMNS, fill_value="")
    return pd.DataFrame(columns=COLUMNS)


def save(df: pd.DataFrame) -> int:
    """Сохраняет таблицу и пишет в журнал каждое изменённое значение. Возвращает число правок."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    old = load()
    df = df.reindex(columns=COLUMNS, fill_value="").fillna("").astype(str)
    df = df[(df["molecule"] != "") & (df["field"] != "")]
    key = ["molecule", "field"]
    merged = df.merge(old, on=key, how="outer", suffixes=("", "_old"), indicator=True)
    changes = []
    now = datetime.now().isoformat(timespec="seconds")
    for _, r in merged.iterrows():
        new_v = r["value"] if r["_merge"] != "right_only" else ""
        old_v = r["value_old"] if r["_merge"] != "left_only" else ""
        if str(new_v) != str(old_v):
            changes.append({"time": now, "molecule": r["molecule"], "field": r["field"],
                            "old": old_v, "new": new_v})
    df.sort_values(key).to_csv(STORE, index=False)
    if changes:
        log = pd.DataFrame(changes)
        log.to_csv(LOG, mode="a", header=not LOG.exists(), index=False)
        if github_sync.enabled():
            _push_to_github(log, len(changes))
    return len(changes)


def _push_to_github(log: pd.DataFrame, n: int) -> None:
    """В облаке: таблица и журнал правок уходят коммитом в репозиторий — общие для всех."""
    global _pulled_at
    msg = f"Ручные данные: {n} правок с сайта"
    github_sync.put_file("data/manual_inputs.csv", STORE.read_text(encoding="utf-8"), msg)
    old_log, _ = github_sync.get_file(CLOUD_LOG)
    add = log.to_csv(index=False, header=old_log is None)
    github_sync.put_file(CLOUD_LOG, (old_log or "") + add, msg + " (журнал)")
    _pulled_at = 0.0


def set_value(molecule: str, field: str, value: str, source: str = "", kind: str = "оценка"):
    df = load()
    mask = (df["molecule"] == molecule) & (df["field"] == field)
    row = {"molecule": molecule, "field": field, "value": value, "source": source,
           "date": datetime.now().date().isoformat(), "kind": kind}
    df = pd.concat([df[~mask], pd.DataFrame([row])], ignore_index=True)
    return save(df)


def as_dict(df: pd.DataFrame) -> dict[str, dict[str, dict]]:
    """{molecule: {field: {value, source, date, kind}}}"""
    out: dict[str, dict[str, dict]] = {}
    for _, r in df.iterrows():
        out.setdefault(r["molecule"], {})[r["field"]] = {
            "value": r["value"], "source": r["source"], "date": r["date"], "kind": r["kind"]}
    return out


def log_count() -> int:
    """Ручных правок всего: журнал этого компьютера + журнал облачного сайта (если есть)."""
    n = 0
    for p in (LOG, DATA_DIR / "manual_log_cloud.csv"):
        if p.exists() and not (github_sync.enabled() and p == LOG):
            n += len(pd.read_csv(p))
    return n


def yes(v) -> bool | None:
    if v is None or str(v).strip() == "":
        return None
    return str(v).strip().lower() in ("да", "yes", "true", "1", "+")
