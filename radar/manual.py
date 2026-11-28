"""Ручные данные эксперта: то, что не берётся из API (патенты РФ, закупки, SMILES,
права, пометки к досье). Каждое значение хранится с источником, датой и признаком
«наблюдение» или «оценка». Каждое изменение пишется в журнал — кейс учитывает
объём ручных исправлений."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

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


def load() -> pd.DataFrame:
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
    return len(changes)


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
    return len(pd.read_csv(LOG)) if LOG.exists() else 0


def yes(v) -> bool | None:
    if v is None or str(v).strip() == "":
        return None
    return str(v).strip().lower() in ("да", "yes", "true", "1", "+")
