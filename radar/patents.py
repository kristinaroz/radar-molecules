"""Блок 3. Патентный модуль: главный выход — год возможного входа на рынок РФ.

Источники по надёжности:
  1. Ручная запись по РФ/ЕАЭС (Роспатент, ЕАПВ) — с номером и ссылкой, проверено экспертом.
  2. FDA Orange Book (файлы patent.txt и products.txt с сайта FDA) — ориентир по семейству,
     в РФ не действует, помечается как «оценка».

Типы патентов ведут себя по-разному: вещество — жёсткий барьер; способ получения
обходится собственным синтезом; соль, полиморф, формуляция — другой формой;
применение ограничивает показание, но не молекулу.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from .names import clean_name

REGISTRATION_YEARS = 2          # срок регистрации воспроизведённого препарата, допущение
BYPASSABLE = {"способ", "соль", "форма", "полиморф", "формуляция", "применение"}


def load_orange_book(patent_txt: str | Path, products_txt: str | Path) -> dict[str, dict]:
    """Orange Book: {очищенное МНН: {us_expiry_year, substance_patent, patents: [...]}}."""
    pat = pd.read_csv(patent_txt, sep="~", dtype=str).fillna("")
    prod = pd.read_csv(products_txt, sep="~", dtype=str).fillna("")
    prod = prod[["Ingredient", "Appl_No"]].drop_duplicates()
    df = pat.merge(prod, on="Appl_No", how="inner")
    out: dict[str, dict] = {}
    for ingredient, g in df.groupby("Ingredient", sort=True):
        key = clean_name(ingredient.split(";")[0])
        years = pd.to_datetime(g["Patent_Expire_Date_Text"], errors="coerce").dt.year.dropna()
        subst = g[g["Drug_Substance_Flag"].str.upper() == "Y"]
        subst_years = pd.to_datetime(subst["Patent_Expire_Date_Text"],
                                     errors="coerce").dt.year.dropna()
        out[key] = {
            "us_expiry_year": int(years.max()) if len(years) else None,
            "us_substance_expiry_year": int(subst_years.max()) if len(subst_years) else None,
            "patents": sorted(set(g["Patent_No"]))[:15],
        }
    return out


def entry_year(manual: dict, orange: dict | None, names: list[str],
               today: date | None = None) -> dict:
    """Год возможного входа с подтверждающей записью."""
    today = today or date.today()
    exp = manual.get("patent_ru_expiry_year", {}).get("value", "")
    ptype = manual.get("patent_type", {}).get("value", "").strip().lower()
    if exp:
        year = int(float(exp))
        if ptype in BYPASSABLE:
            return {"year": today.year + REGISTRATION_YEARS, "kind": "оценка",
                    "basis": f"патент РФ/ЕАЭС на {ptype} до {year} — обходится "
                             f"({'собственным синтезом' if ptype == 'способ' else 'другой формой или показанием'})",
                    "source": manual["patent_ru_expiry_year"].get("source", "")}
        return {"year": max(year, today.year) + REGISTRATION_YEARS,
                "kind": manual["patent_ru_expiry_year"].get("kind") or "наблюдение",
                "basis": f"патент РФ/ЕАЭС ({ptype or 'тип не указан'}) до {year} "
                         f"+ {REGISTRATION_YEARS} г. регистрации",
                "source": manual["patent_ru_expiry_year"].get("source", "")}
    if orange:
        for n in names:
            rec = orange.get(clean_name(n))
            if rec and (rec["us_substance_expiry_year"] or rec["us_expiry_year"]):
                y = rec["us_substance_expiry_year"] or rec["us_expiry_year"]
                return {"year": max(y, today.year) + REGISTRATION_YEARS, "kind": "оценка",
                        "basis": f"ориентир США: Orange Book до {y} (в РФ не действует)",
                        "source": "FDA Orange Book"}
    return {"year": None, "kind": "нет данных", "basis": "патенты не проверены", "source": ""}
