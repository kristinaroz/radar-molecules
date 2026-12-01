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


# ---------------------------------------------------------------- точка перелома
TAKE, WATCH = 1.5, 1.0            # пороги decision(): «Брать в работу» и «Наблюдать»


def cumulative(a: Assumptions, window_end: int) -> float:
    """Выручка за окно продаж: сумма по годам от запуска до window_end включительно
    («окно до 2037» = 2037 год входит), с медленным первым годом — пациенты на терапии
    накапливаются помесячно. Так же считают досье и таблица «Расчёт выручки в РФ»."""
    return sum(year_total(replace(a, year=y))["revenue_rub"]
               for y in range(a.launch_year, max(window_end + 1, a.launch_year)))


def verdict(r: float) -> tuple[str, str]:
    """Вывод по отношению выручки за окно продаж к затратам на вывод."""
    if r >= TAKE:
        return "Брать в работу", f"выручка за окно продаж в {r:.1f} раза выше затрат"
    if r >= WATCH:
        return "Наблюдать", f"окупается с малым запасом ({r:.1f}×)"
    return "Снизить приоритет", f"не окупает затраты ({r:.1f}×)"


def ratio(a: Assumptions, cost: float, window_end: int) -> float:
    return cumulative(a, window_end) / cost if cost else 0.0


def _shift_launch(a: Assumptions, year: int) -> Assumptions:
    """Другой год запуска; год бюджета сдвигается вместе с ним (тот же год после запуска)."""
    return replace(a, launch_year=year, year=year + (a.year - a.launch_year))


LEVERS = {   # параметр: (подпись, нижняя граница, верхняя граница)
    "price_rub": ("Цена упаковки, ₽", 1.0, 50_000_000.0),
    "share": ("Доля назначений", 0.0005, 1.0),
    "new_patients_year": ("Подходящих пациентов в год", 1.0, 5_000_000.0),
    "access": ("Доступ к терапии", 0.0005, 1.0),
}


def _solve(a: Assumptions, field: str, target: float, cost: float, window_end: int):
    """Наименьшее значение параметра, при котором ratio ≥ target (выручка растёт с ним).
    None — недостижимо в разумных границах."""
    _, lo, hi = LEVERS[field]
    if ratio(replace(a, **{field: hi}), cost, window_end) < target:
        return None
    if ratio(replace(a, **{field: lo}), cost, window_end) >= target:
        return lo
    for _ in range(60):
        mid = (lo + hi) / 2
        if ratio(replace(a, **{field: mid}), cost, window_end) >= target:
            hi = mid
        else:
            lo = mid
    return hi


def latest_launch(a: Assumptions, target: float, cost: float, window_end: int,
                  earliest: int | None = None) -> int | None:
    """Самый поздний год запуска, при котором ещё ratio ≥ target."""
    first = earliest or a.launch_year - 5
    ok = [y for y in range(first, window_end + 1)
          if ratio(_shift_launch(a, y), cost, window_end) >= target]
    return max(ok) if ok else None


def thresholds(a: Assumptions, cost: float, window_end: int) -> list[dict]:
    """Для каждого рычага: текущее значение и значения, при которых вывод становится
    «Брать в работу» (≥ 1,5× затрат) и «Наблюдать» (≥ 1,0×)."""
    rows = []
    for field, (label, _, _) in LEVERS.items():
        rows.append({"field": field, "label": label, "current": getattr(a, field),
                     "take": _solve(a, field, TAKE, cost, window_end),
                     "watch": _solve(a, field, WATCH, cost, window_end)})
    rows.append({"field": "launch_year", "label": "Год запуска (не позже)",
                 "current": a.launch_year,
                 "take": latest_launch(a, TAKE, cost, window_end),
                 "watch": latest_launch(a, WATCH, cost, window_end)})
    return rows


def sensitivity(a: Assumptions, window_end: int, rel: float = 0.2) -> list[dict]:
    """«Торнадо»: как меняется выручка за окно продаж, если сдвинуть одно допущение.
    Строки отсортированы по размаху — сверху то, что влияет сильнее всего."""
    base = cumulative(a, window_end)
    variants = [
        ("Цена упаковки", f"−{rel:.0%}", f"+{rel:.0%}",
         replace(a, price_rub=a.price_rub * (1 - rel)), replace(a, price_rub=a.price_rub * (1 + rel))),
        ("Доля назначений", f"−{rel:.0%}", f"+{rel:.0%}",
         replace(a, share=a.share * (1 - rel)), replace(a, share=min(1.0, a.share * (1 + rel)))),
        ("Подходящих пациентов", f"−{rel:.0%}", f"+{rel:.0%}",
         replace(a, new_patients_year=a.new_patients_year * (1 - rel)),
         replace(a, new_patients_year=a.new_patients_year * (1 + rel))),
        ("Доступ к терапии", f"−{rel:.0%}", f"+{rel:.0%}",
         replace(a, access=a.access * (1 - rel)), replace(a, access=min(1.0, a.access * (1 + rel)))),
        ("Продолжают лечение", "−5 п.п.", "+5 п.п.",
         replace(a, monthly_retention=max(0.0, a.monthly_retention - 0.05)),
         replace(a, monthly_retention=min(0.99, a.monthly_retention + 0.05))),
        ("Год запуска", "на год позже", "на год раньше",
         _shift_launch(a, a.launch_year + 1), _shift_launch(a, a.launch_year - 1)),
    ]
    rows = []
    for label, low_l, high_l, lo_a, hi_a in variants:
        lo, hi = cumulative(lo_a, window_end), cumulative(hi_a, window_end)
        rows.append({"label": label, "low_label": low_l, "high_label": high_l,
                     "low": lo - base, "high": hi - base, "swing": abs(hi - lo)})
    rows.sort(key=lambda r: -r["swing"])
    return rows
