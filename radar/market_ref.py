"""Справочники для расчёта по РФ: цены по категориям препаратов и данные о пациентах.

Цены — ориентиры по реальным российским ценам аналогов (ЖНВЛП, Видаль, пресса), их можно
править на сайте: правка сохраняется в data/price_categories.csv (в облаке — в репозиторий).
Пустая цена — данных нет, вводится вручную.

Пациенты: население России × заболеваемость на 100 тыс. × доли подгрупп. У Росстата нет
открытого API (есть ЕМИСС fedstat.ru с выгрузкой файлов), а заболеваемость по локализациям
публикует МНИОИ им. Герцена в ежегодном отчёте (PDF), поэтому ориентиры зашиты сюда
с источниками и обновляются раз в год.
"""
from __future__ import annotations

import pandas as pd

from . import github_sync
from .manual import DATA_DIR

PRICES = DATA_DIR / "price_categories.csv"
CLOUD_PRICES = "data/price_categories.csv"
COLUMNS = ["category", "price_rub", "unit", "packs_per_month", "example", "source", "kind"]

DEFAULT_PRICES = [
    {"category": "Таргетная онко-таблетка, орфанная гематология", "price_rub": 650000,
     "unit": "упаковка на 28 дней", "packs_per_month": 1.0,
     "example": "гилтеритиниб (ингибитор FLT3, ОМЛ)",
     "source": "Фармвестник: гилтеритиниб в ЖНВЛП, предельная цена", "kind": "факт"},
    {"category": "Ингибитор CDK4/6, класс с дженериками", "price_rub": 132400,
     "unit": "упаковка", "packs_per_month": 1.0,
     "example": "Рисарг (рибоциклиб, российский дженерик)",
     "source": "Видаль: цена от 132 400 ₽", "kind": "факт"},
    {"category": "Ингибитор PD-1 (моноклональное антитело)", "price_rub": 126600,
     "unit": "флакон 200 мг", "packs_per_month": 1.5,
     "example": "камрелизумаб «Арейма» — сделка Петровакс и Hengrui из ретроспективы",
     "source": "Коммерсантъ: предельная цена 126,6 тыс. ₽ за флакон; введение раз в 2–3 недели",
     "kind": "факт"},
    {"category": "Конъюгат антитело–препарат (ADC)", "price_rub": 400000,
     "unit": "курс 28 дней", "packs_per_month": 1.0,
     "example": "энфортумаб ведотин (Падцев Онко) — открытой цены в РФ нет",
     "source": "допущение команды (досье 9MW2821)", "kind": "допущение"},
    {"category": "Клеточная терапия (CAR-T)", "price_rub": None,
     "unit": "одна процедура", "packs_per_month": 1.0,
     "example": "зарегистрированных в РФ цен нет",
     "source": "впишите по условиям разработчика", "kind": "нет данных"},
]

POPULATION_RU = 146_119_928     # постоянное население на 1 января 2025 г., Росстат
POPULATION_SOURCE = "Росстат: численность постоянного населения на 1 января 2025 г."

# Пресеты расчёта пациентов: (новых случаев в год или None, заболеваемость на 100 тыс., доли)
PATIENT_PRESETS = {
    "ОМЛ с мутацией IDH1/2, рецидив (HMPL-306)": {
        "incidence": 4.0, "cases": None,
        "shares": [("мутация IDH1 или IDH2", 15.6), ("рецидив или рефрактерность", 50.0)],
        "source": "ОМЛ 3–5 на 100 тыс. (клин. рекомендации 2024); IDH1 6 % + IDH2 9,6 % "
                  "(Клиническая онкогематология, 2024); доля рецидивов — допущение команды"},
    "Уротелиальный рак после платины и ИО (9MW2821)": {
        "incidence": None, "cases": 6000,
        "shares": [("доходят до 2-й линии и дальше", 30.0)],
        "source": "≈6 000 смертей от рака мочевого пузыря в год (Видаль) как оценка "
                  "распространённой болезни; доля — допущение команды"},
    "HR+/HER2− распространённый рак молочной железы (далпициклиб)": {
        "incidence": None, "cases": 85000,
        "shares": [("HR+/HER2−", 70.0), ("распространённая стадия", 15.0)],
        "source": "≈85 тыс. новых случаев РМЖ в год (Известия); доли — допущения команды"},
}


def load_prices() -> pd.DataFrame:
    if github_sync.enabled():
        try:
            text, _ = github_sync.get_file(CLOUD_PRICES)
            if text is not None:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                PRICES.write_text(text, encoding="utf-8")
        except Exception as e:      # сеть или токен — работаем с локальной копией
            print(f"Справочник цен с GitHub не загрузился: {e}", flush=True)
    if PRICES.exists():
        df = pd.read_csv(PRICES)
        return df.reindex(columns=COLUMNS)
    return pd.DataFrame(DEFAULT_PRICES, columns=COLUMNS)


def save_prices(df: pd.DataFrame) -> None:
    df = df.reindex(columns=COLUMNS)
    df = df[df["category"].fillna("").str.strip() != ""]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    text = df.to_csv(index=False)
    PRICES.write_text(text, encoding="utf-8")
    if github_sync.enabled():
        github_sync.put_file(CLOUD_PRICES, text, "Справочник цен по категориям")


def category_price(df: pd.DataFrame, category: str) -> dict | None:
    row = df[df["category"] == category]
    if row.empty:
        return None
    r = row.iloc[0].to_dict()
    price = r.get("price_rub")
    r["price_rub"] = None if price is None or pd.isna(price) else float(price)
    ppm = r.get("packs_per_month")
    r["packs_per_month"] = 1.0 if ppm is None or pd.isna(ppm) else float(ppm)
    return r


def patients(cases: float | None, incidence: float | None, shares: list[float],
             population: int = POPULATION_RU) -> float:
    """Подходящих пациентов в год = (случаев в год или население × заболеваемость / 100 тыс.)
    × произведение долей (в процентах)."""
    base = cases if cases else (population * (incidence or 0) / 100_000)
    for s in shares:
        base *= s / 100
    return base
