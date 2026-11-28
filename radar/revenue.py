"""Блок 7. Модель годовой потребности и выручки в РФ.

Помесячный расчёт с разделением новых и продолжающих пациентов (пациенто-циклы,
а не плоское умножение): начавшие в июле попадают в бюджет года только с июля.
Все параметры — поля ввода на странице, ни одного числа «в коде».
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace


@dataclass
class Assumptions:
    new_patients_year: float = 1000     # подходящих пациентов в год (приток), из статистики
    access: float = 0.60                # доля с доступом к лекарственной терапии
    share: float = 0.20                 # доля назначений нашего препарата
    monthly_retention: float = 0.85     # доля продолжающих к следующему месяцу
    max_months: int = 24                # максимальная длительность терапии
    packs_per_month: float = 1.0
    price_rub: float = 40000            # чистая цена упаковки
    launch_year: int = 2028
    launch_month: int = 1
    year: int = 2029                    # год, за который считаем бюджет


SCENARIOS = {
    "Низкий": {"price": 0.8, "share": 0.5, "launch_shift": 1},
    "Базовый": {"price": 1.0, "share": 1.0, "launch_shift": 0},
    "Высокий": {"price": 1.1, "share": 1.5, "launch_shift": -1},
}


def monthly(a: Assumptions) -> list[dict]:
    """Помесячная таблица за год a.year: новые, продолжающие, упаковки, выручка."""
    starts_per_month = a.new_patients_year * a.access * a.share / 12
    launch_index = a.launch_year * 12 + a.launch_month - 1
    rows = []
    for m in range(1, 13):
        idx = a.year * 12 + m - 1
        new = starts_per_month if idx >= launch_index else 0
        continuing = 0.0
        for k in range(1, a.max_months):          # начавшие k месяцев назад
            if idx - k >= launch_index:
                continuing += starts_per_month * a.monthly_retention ** k
        on_therapy = new + continuing
        packs = on_therapy * a.packs_per_month
        rows.append({"month": m, "new": round(new, 1), "continuing": round(continuing, 1),
                     "on_therapy": round(on_therapy, 1), "packs": round(packs),
                     "revenue_rub": round(packs * a.price_rub)})
    return rows


def year_total(a: Assumptions) -> dict:
    rows = monthly(a)
    return {"patients_started": round(sum(r["new"] for r in rows)),
            "patient_months": round(sum(r["on_therapy"] for r in rows)),
            "packs": sum(r["packs"] for r in rows),
            "revenue_rub": sum(r["revenue_rub"] for r in rows)}


def scenarios(a: Assumptions) -> dict[str, dict]:
    out = {}
    for name, s in SCENARIOS.items():
        sa = replace(a, price_rub=a.price_rub * s["price"], share=min(1.0, a.share * s["share"]),
                     launch_year=a.launch_year + s["launch_shift"])
        out[name] = {**year_total(sa), "assumptions": asdict(sa)}
    return out


def decision(revenue_rub: float, years_of_sales: int, launch_cost_rub: float) -> tuple[str, str]:
    """Простое правило для демонстрации пересчёта. Пороги — допущения команды."""
    cum = revenue_rub * max(years_of_sales, 0)
    ratio = cum / launch_cost_rub if launch_cost_rub else 0
    if ratio >= 1.5:
        return "Брать в работу", f"выручка за окно продаж в {ratio:.1f} раза выше затрат"
    if ratio >= 1.0:
        return "Наблюдать", f"окупается с малым запасом ({ratio:.1f}×)"
    return "Снизить приоритет", f"не окупает затраты ({ratio:.1f}×)"
