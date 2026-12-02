"""Решение по кандидату: что делать компании.

Одно правило для всех кандидатов. Проверки идут по порядку, первая сработавшая даёт решение:

  1. Права на РФ и ЕАЭС свободны?      нет — лицензия невозможна
  2. Ниша в РФ свободна?                 3 и больше альтернатив — лицензию не брать
  3. Окупаемость (выручка за окно продаж / затраты на вывод)
                                         < 1,0 — не брать; 1,0–1,5 — наблюдать
  4. Клиническая перспективность P       ниже 45 — снизить приоритет
  5. Достоверность D (RoB 2, GRADE)      средняя или высокая — брать в работу;
                                         низкая и альтернатив нет — опцион на права;
                                         низкая и 1–2 альтернативы — наблюдать

Порядок отражает цену ошибки: без прав и при занятой нише сделка невозможна или бессмысленна
при любых клинических данных; без окупаемости хороший препарат не нужен компании; низкая
достоверность не отменяет интерес, но переносит основной платёж на подтверждающие данные.
"""
from __future__ import annotations

from .manual import yes
from .revenue import TAKE, WATCH, Assumptions, cumulative

ALT_BUSY = 3          # столько альтернатив в РФ — ниша занята
P_LOW = 45.0          # ниже — низкая перспективность терапии


def _val(rec):
    return (rec or {}).get("value") if isinstance(rec, dict) else None


def _num(store: dict, key: str):
    v = _val(store.get(key))
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def revenue_ratio(store: dict) -> dict | None:
    """Окупаемость по сохранённому расчёту (поля R.* вкладки «Расчёт по РФ»)."""
    need = ("patients", "price", "cost", "launch_year", "window_end")
    vals = {k: _num(store, f"R.{k}") for k in need + ("access", "share", "retention",
                                                    "max_months", "packs", "launch_month")}
    if any(vals[k] is None for k in need) or not vals["cost"]:
        return None
    a = Assumptions(new_patients_year=vals["patients"],
                    access=vals["access"] if vals["access"] is not None else 0.6,
                    share=vals["share"] if vals["share"] is not None else 0.2,
                    monthly_retention=vals["retention"] if vals["retention"] is not None else 0.85,
                    max_months=int(vals["max_months"] or 24), packs_per_month=vals["packs"] or 1.0,
                    price_rub=vals["price"], launch_year=int(vals["launch_year"]),
                    launch_month=int(vals["launch_month"] or 1))
    total = cumulative(a, int(vals["window_end"]))
    return {"ratio": total / vals["cost"], "revenue": total, "cost": vals["cost"],
            "window": f"{a.launch_year}–{int(vals['window_end'])}"}


def d_category(D: dict) -> tuple[str | None, bool]:
    """Категория D: по точке, по интервалу внутри одной полосы, иначе по середине (приблизительно)."""
    cat = lambda v: "низкая" if v < 50 else "средняя" if v < 75 else "высокая"  # noqa: E731
    if D.get("point") is not None:
        return cat(D["point"]), False
    lo, hi = D.get("lower"), D.get("upper")
    if lo is not None and hi is not None and cat(lo) == cat(hi):
        return cat(lo), False
    if D.get("approx") is not None:
        return cat(D["approx"]), True
    return None, False


def decide(mol: dict, manual: dict, store: dict, P: dict, D: dict) -> dict:
    """Решение и путь к нему: список проверок (вопрос, значение, итог)."""
    steps = []

    def step(q, value, ok, note=""):
        steps.append({"check": q, "value": value, "passed": ok, "note": note})

    def out(action, kind, why):
        return {"action": action, "kind": kind, "why": why, "steps": steps}

    other = [t for t in mol.get("track_scores", {}) if t != "Лицензия"]
    alt_track = max(other, key=lambda t: mol["track_scores"][t]) if other else None

    # 1. права
    partner = yes(str(_val(manual.get("ru_partner")) or ""))
    in_ru = mol.get("in_russia")
    if in_ru or partner:
        step("Права на РФ и ЕАЭС свободны", "зарегистрирован в РФ" if in_ru else "права у партнёра в РФ",
             False)
        return out("Лицензия невозможна" + (f": рассмотреть трек «{alt_track}»" if alt_track else ""),
                   "stop", "права на Россию уже заняты")
    step("Права на РФ и ЕАЭС свободны",
         "нет в ГРЛС, партнёра нет" if partner is False else
         "нет в ГРЛС; партнёр не проверен" if in_ru is False else "ГРЛС не загружен", True)

    # 2. ниша
    alt = _val(manual.get("rf_alternatives"))
    try:
        n_alt = int(float(alt))
    except (TypeError, ValueError):
        step("Ниша в РФ свободна", "альтернативы не проверены", None)
        return out("Проверить альтернативы в РФ", "data", "нужно число альтернатив для той же когорты")
    if n_alt >= ALT_BUSY:
        step("Ниша в РФ свободна", f"альтернатив в РФ: {n_alt}", False)
        sub = alt_track if alt_track else None
        return out("Лицензию не брать" + (f"; проверить трек «{sub}»" if sub else ""), "stop",
                   f"ниша занята: {n_alt} альтернативы в РФ")
    step("Ниша в РФ свободна", f"альтернатив в РФ: {n_alt}", True)

    # 3. окупаемость
    r = revenue_ratio(store)
    if r is None:
        step("Окупаемость ≥ 1,5", "расчёт не сохранён", None)
        return out("Посчитать выручку в РФ", "data", "нет сохранённого расчёта на вкладке «Расчёт по РФ»")
    rt = f"{r['ratio']:.1f}× ({r['revenue'] / 1e6:,.0f} млн ₽ за {r['window']} / "\
         f"{r['cost'] / 1e6:,.0f} млн ₽)".replace(",", " ").replace(".", ",")
    if r["ratio"] < WATCH:
        step("Окупаемость ≥ 1,5", rt, False)
        return out("Не брать", "stop", "выручка не покрывает затраты на вывод")
    if r["ratio"] < TAKE:
        step("Окупаемость ≥ 1,5", rt, False)
        return out("Наблюдать", "watch", "окупается с малым запасом")
    step("Окупаемость ≥ 1,5", rt, True)

    # 4. перспективность терапии P
    if P.get("pre") is None:
        step("Перспективность P ≥ 45", "P не оценена", None)
        return out("Оценить перспективность терапии P", "data", "нет данных по факторам P")
    ptxt = f"{P['pre']:.1f}".replace(".", ",") + ("" if P.get("ranking_allowed") else
                                                  " (вне рейтинга: неполные данные)")
    if P["pre"] < P_LOW:
        step("Перспективность P ≥ 45", ptxt, False)
        return out("Снизить приоритет", "stop", "клиническая польза низкая")
    step("Перспективность P ≥ 45", ptxt, True)

    # 5. достоверность
    dc, approx = d_category(D)
    if dc is None:
        step("Достоверность D не ниже средней", "не оценена", None)
        return out("Оценить достоверность (RoB 2, GRADE)", "data", "нет оценки исследований")
    dtxt = dc + (" (≈ по середине диапазона)" if approx else "")
    if dc in ("средняя", "высокая"):
        step("Достоверность D не ниже средней", dtxt, True)
        return out("Брать в работу: переговоры о лицензии", "take",
                   "права свободны, ниша есть, окупается, данные надёжны")
    step("Достоверность D не ниже средней", dtxt, False)
    if n_alt == 0:
        return out("Опцион на права до рандомизированных данных", "option",
                   "альтернатив в РФ нет: права стоит закрепить сейчас, основной платёж — "
                   "после подтверждения эффекта")
    return out("Наблюдать до рандомизированных данных", "watch",
               "в РФ уже есть альтернатива, а эффект пока не подтверждён")
