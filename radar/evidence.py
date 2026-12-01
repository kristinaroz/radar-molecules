"""Три шкалы по методикам команды: клиническая перспективность P, достоверность D
(RoB 2 и GRADE, Cochrane) и рыночная перспективность M в РФ.

Источники правил:
  «Инструкция по оценке лекарственных молекул. Методика 2.0» — веса P, RoB 2, GRADE, матрица;
  «Учёт недостающих данных. Протокол пропусков 1.0» — пропуски, интервалы, полнота, Srank;
  «Оценка рыночной перспективности в РФ 1.0» — 12 подкритериев M и их нормализация.

Решения по расхождениям между документами (зафиксированы здесь, чтобы их было видно):
  * Достоверность считается по Протоколу пропусков (интервал [D_l; D_u]); точка выводится
    только при оценке всех пяти доменов GRADE. Это строже, чем точка T в Методике 2.0,
    и не выдаёт неполную оценку за точную.
  * Блок «Зрелость» внутри P обозначен Z (Z1), чтобы не путать с рыночной шкалой M.
  * Выводятся три шкалы раздельно и не усредняются (Протокол пропусков, п. 7.3).

Принцип: код только считает. Суждения RoB 2 и GRADE выносит эксперт команды; из реестров
код подставляет то, что там действительно есть (дизайн, фаза, ослепление, статус),
со статусом «предварительно, по записи реестра». Пропуск — None, а не 0.
Все веса и пороги — внутренняя невалидированная модель, не официальные шкалы Cochrane/GRADE.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

STATUSES = ["FACT", "CALCULATED", "PROXY", "FORECAST", "MISSING", "NOT_APPLICABLE", "CONFLICT"]
STATUS_RU = {"FACT": "факт", "CALCULATED": "расчёт", "PROXY": "косвенная оценка",
             "FORECAST": "прогноз", "MISSING": "нет данных", "NOT_APPLICABLE": "неприменимо",
             "CONFLICT": "противоречие"}
LAMBDA = 0.5                   # чувствительность сортировки к неопределённости (п. 7.2)
MIN_COVERAGE = 70.0            # ниже — вне основного рейтинга


@dataclass
class Item:
    id: str
    label: str
    weight: float                       # исходный вес, доля единицы
    score: float | None = None          # точечный балл 0–100 или None
    lo: float | None = None             # обоснованный диапазон, если есть
    hi: float | None = None
    status: str = "MISSING"
    source: str = ""
    note: str = ""
    auto: bool = False                  # подставлено кодом из данных, а не экспертом

    def bounds(self) -> tuple[float, float]:
        if self.lo is not None and self.hi is not None:
            return self.lo, self.hi
        if self.score is not None:
            return self.score, self.score
        return 0.0, 100.0

    def informative(self) -> bool:
        lo, hi = self.bounds()
        return not (lo == 0.0 and hi == 100.0)


def clip(z: float, a: float = 0.0, b: float = 1.0) -> float:
    return min(b, max(a, z))


def norm_linear(x: float | None, low: float, high: float, higher_better: bool = True):
    if x is None or high <= low:
        return None
    z = (x - low) / (high - low) if higher_better else (high - x) / (high - low)
    return 100 * clip(z)


def norm_log(x: float | None, low: float, high: float):
    """S_log = 100·clip(ln(x/L)/ln(U/L)); x = 0 → 0, отрицательное недопустимо."""
    if x is None:
        return None
    if x < 0:
        raise ValueError("отрицательное значение недопустимо")
    if x == 0:
        return 0.0
    return 100 * clip(math.log(x / low) / math.log(high / low))


def aggregate(items: list[Item], lam: float = LAMBDA) -> dict:
    """Протокол пропусков, формулы (1)–(7) и (16)."""
    for it in items:
        if it.weight <= 0 or not math.isfinite(it.weight):
            raise ValueError(f"недопустимый вес у {it.id}")
        for v in (it.score, it.lo, it.hi):
            if v is not None and not (0 <= v <= 100):
                raise ValueError(f"балл вне 0–100 у {it.id}")
        if it.lo is not None and it.hi is not None and it.lo > it.hi:
            raise ValueError(f"нижняя граница больше верхней у {it.id}")
    app = [it for it in items if it.status != "NOT_APPLICABLE"]
    total = sum(it.weight for it in app)
    if total == 0:
        return {"pre": None, "coverage": 0.0, "lower": None, "upper": None, "width": None,
                "interval_coverage": 0.0, "direct_coverage": 0.0, "rank": None,
                "coverage_label": "неприменимо"}
    w = {it.id: it.weight / total for it in app}
    known = [it for it in app if it.score is not None]
    wa = sum(w[it.id] for it in known)
    z = sum(w[it.id] * it.score for it in known)
    pre = z / wa if wa > 0 else None
    smin = sum(w[it.id] * it.bounds()[0] for it in app)
    smax = sum(w[it.id] * it.bounds()[1] for it in app)
    cint = 100 * sum(w[it.id] for it in app if it.informative())
    cdir = 100 * sum(w[it.id] for it in known if it.status in ("FACT", "CALCULATED"))
    cov = 100 * wa
    return {"pre": pre, "coverage": cov, "lower": smin, "upper": smax, "width": smax - smin,
            "interval_coverage": cint, "direct_coverage": cdir,
            "rank": None if pre is None else (1 - lam) * pre + lam * smin,
            "coverage_label": coverage_label(cov)}


def coverage_label(c: float) -> str:
    if c >= 100:
        return "полная"
    if c >= 90:
        return "высокая"
    if c >= 70:
        return "достаточная для предварительного рейтинга"
    if c >= 50:
        return "ограниченная, мониторинг"
    return "недостаточная, вне основного рейтинга"


# ===================================================================== P: клиника
P_ITEMS = [  # (ID, название, вес) — Методика 2.0, таблица 4
    ("E1", "Первичный исход", .20), ("E2", "Вторичные исходы", .07),
    ("E3", "Длительность эффекта", .05), ("E4", "Целевая подгруппа", .03),
    ("S1", "Тяжёлые и серьёзные НЯ", .10), ("S2", "Смертельные НЯ", .05),
    ("S3", "Прекращение терапии", .05), ("S4", "Управляемость", .05),
    ("C1", "Дополнительная польза", .08), ("C2", "Безопасность против альтернатив", .04),
    ("C3", "Польза при резистентности", .03),
    ("N1", "Ограниченность терапии в РФ", .07), ("N2", "Тяжесть и прогноз", .04),
    ("N3", "Недостаточный охват", .04),
    ("Z1", "Зрелость разработки", .05),
    ("A1", "Путь введения", .02), ("A2", "Частота введения", .02), ("A3", "Мониторинг", .01),
]
P_BLOCKS = {"E": ("Эффективность", .35), "S": ("Безопасность", .25),
            "C": ("Конкурентная ценность", .15), "N": ("Медицинская потребность", .15),
            "Z": ("Зрелость", .05), "A": ("Удобство", .05)}
P_HINTS = {
    "E": "результаты КИ относительно ориентира профиля: 100 исключительный … 0 нет эффекта",
    "S": "100 исключительно благоприятная … 0 неприемлемое соотношение пользы и риска",
    "C": "100 существенное превосходство … 0 уступает альтернативам",
    "N": "100 нет удовлетворительных вариантов в РФ … 0 потребности нет",
    "A": "100 существенное улучшение относительно стандарта … 0 существенное ухудшение",
}


def maturity(mol: dict) -> Item:
    """Z1 по таблице M1 Методики 2.0. Успешность фазы по одному статусу не подтверждается,
    поэтому завершённая фаза без подтверждения даёт диапазон, а не точку."""
    it = Item("Z1", "Зрелость разработки", .05, auto=True, source="реестры КИ, Drugs@FDA")
    if mol.get("approved_in"):
        it.score, it.status = 100.0, "FACT"
        it.note = "регистрационное одобрение: " + ", ".join(mol["approved_in"])
        return it
    ph = mol.get("max_phase") or 0
    trials = [t for t in mol.get("trials", []) if (t.get("phase") or "").endswith(str(ph))]
    ongoing = any(t.get("status") in ("RECRUITING", "ACTIVE_NOT_RECRUITING", "NOT_YET_RECRUITING",
                                      "ENROLLING_BY_INVITATION") for t in trials)
    table = {3: (75, 90, "III фаза"), 2: (40, 60, "II фаза"), 1: (10, 25, "I фаза")}
    if ph not in table:
        it.note = "фаза не определена"
        return it
    run_score, done_score, name = table[ph]
    if ongoing:
        it.score, it.status, it.note = float(run_score), "FACT", f"{name} в процессе"
    else:
        it.lo, it.hi, it.status = float(run_score), float(done_score), "PROXY"
        it.note = f"{name} завершена, успешность не подтверждена результатами — диапазон"
    return it


def need_proxy(manual: dict) -> Item:
    """N1 из числа альтернатив в РФ (ручные данные) — косвенный диапазон, не точка."""
    it = Item("N1", "Ограниченность терапии в РФ", .07)
    v = (manual.get("rf_alternatives") or {}).get("value")
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return it
    it.auto, it.status, it.source = True, "PROXY", "ручные данные: rf_alternatives"
    it.lo, it.hi = (75.0, 100.0) if n == 0 else (50.0, 75.0) if n <= 2 else (0.0, 50.0)
    it.note = f"альтернатив в РФ: {n} — диапазон, точку ставит эксперт"
    return it


def clinical(mol: dict, manual: dict, store: dict) -> dict:
    items = []
    for iid, label, wgt in P_ITEMS:
        it = Item(iid, label, wgt)
        if iid == "Z1":
            it = maturity(mol)
        elif iid == "N1":
            it = need_proxy(manual)
        _apply_expert(it, store.get(f"P.{iid}"))
        items.append(it)
    agg = aggregate(items)
    blocks = {}
    for b, (name, bw) in P_BLOCKS.items():
        sub = [it for it in items if it.id.startswith(b)]
        blocks[b] = {"name": name, "weight": bw, **aggregate(sub)}
    crit = [f"{it.id} {it.label}" for it in items
            if it.id in ("E1", "S1") and not it.informative()]   # диапазон — уже оценка
    flags = []
    if (store.get("P.flag_safety") or {}).get("value") in ("да", "yes", "1", "true"):
        flags.append("критический сигнал безопасности — экспертная проверка")
    allowed = agg["pre"] is not None and agg["coverage"] >= MIN_COVERAGE and not crit and not flags
    return {"items": items, "blocks": blocks, **agg, "critical_missing": crit, "flags": flags,
            "ranking_allowed": allowed}


def _apply_expert(it: Item, rec: dict | None) -> None:
    """Значение эксперта: число «70» или диапазон «60-80». Перекрывает автоподстановку."""
    if not rec or str(rec.get("value", "")).strip() == "":
        return
    v = str(rec["value"]).strip().replace(",", ".").replace("–", "-").replace(";", "-")
    st = rec.get("kind") or "FACT"
    if v.lower() in ("na", "неприменимо", "not_applicable"):
        it.score = it.lo = it.hi = None
        it.status, it.note = "NOT_APPLICABLE", rec.get("note", "")
    elif "-" in v.strip("-"):
        a, b = (float(x) for x in v.split("-", 1))
        it.score, it.lo, it.hi = None, min(a, b), max(a, b)
        it.status = st if st != "FACT" else "PROXY"
    else:
        it.score, it.lo, it.hi, it.status = float(v), None, None, st
    it.auto = False
    it.source = rec.get("source", "") or "эксперт команды"
    it.note = rec.get("note", "") or it.note


# ===================================================================== D: RoB 2 и GRADE
GROUPS = [("primary", "Основные клинически значимые исходы", .50),
          ("safety", "Критические исходы безопасности", .30),
          ("secondary", "Другие значимые исходы", .20)]
GRADE_DOMAINS = [("R", "Риск систематической ошибки", .30), ("I", "Неточность", .30),
                 ("D", "Косвенность", .20), ("H", "Несогласованность", .10),
                 ("B", "Публикационное смещение", .10)]
GRADE_JUDGE = {"нет серьёзных": 100.0, "серьёзные": 50.0, "очень серьёзные": 0.0}
GRADE_LEVELS = {"High": (75, 100), "Moderate": (50, 74), "Low": (25, 49), "Very low": (0, 24)}
GRADE_RU = {"High": "высокая", "Moderate": "умеренная", "Low": "низкая", "Very low": "очень низкая"}
ROB_DOMAINS = [("D1", "Рандомизация"), ("D2", "Отклонения от вмешательств"),
               ("D3", "Отсутствующие данные"), ("D4", "Измерение исхода"),
               ("D5", "Выбор сообщаемого результата")]
ROB_LEVELS = ["Low", "Some concerns", "High", "NI"]


def rob2_overall(judgements: dict) -> dict:
    """Итог RoB 2 по общему правилу Cochrane: хоть один домен High → High; все Low → Low;
    иначе Some concerns. Несколько Some concerns могут давать High — это решает эксперт,
    код только поднимает флаг. NI не равен высокому риску; домен с NI оставляет итог открытым."""
    vals = [judgements.get(d) for d, _ in ROB_DOMAINS]
    missing = [d for d, v in zip((d for d, _ in ROB_DOMAINS), vals) if v in (None, "", "NI")]
    if "High" in vals:
        res = "High"
    elif missing:
        res = None
    elif all(v == "Low" for v in vals):
        res = "Low"
    else:
        res = "Some concerns"
    flag = (res == "Some concerns" and sum(v == "Some concerns" for v in vals) >= 3)
    return {"overall": res, "missing": missing,
            "flag": "3+ домена с опасениями: эксперт проверяет, не High ли итог" if flag else ""}


def tool_for(trial: dict | None) -> dict:
    """Какой инструмент риска ошибки применим и с какого уровня начинает GRADE."""
    if not trial:
        return {"tool": None, "start": None, "why": "нет исследования"}
    if trial.get("randomized"):
        return {"tool": "RoB 2", "start": "High", "why": "рандомизированное КИ"}
    if (trial.get("design_model") or "").upper() == "SINGLE_GROUP":
        return {"tool": "неприменим", "start": "Low",
                "why": "одногрупповое: RoB 2 неприменим, отдельно указать отсутствие контроля"}
    return {"tool": "ROBINS-I", "start": "Low", "why": "нерандомизированное сравнительное"}


def key_trial(mol: dict) -> dict | None:
    """Главное исследование для предзаполнения: старшая фаза, рандомизация, больше участников."""
    def rank(t):
        ph = max((int(c) for c in (t.get("phase") or "") if c.isdigit()), default=0)
        return (ph, bool(t.get("randomized")), t.get("enrollment") or 0, t.get("id", ""))
    trials = [t for t in mol.get("trials", []) if t.get("registry") != "Drugs@FDA"]
    return max(trials, key=rank) if trials else None


def auto_domain(domain: str, trial: dict | None, tool: dict) -> tuple[str, str]:
    """Домен GRADE, который можно предварительно оценить по записи реестра.
    Возвращает (суждение, почему) или ("", "") — домен остаётся неизвестным (расширяет диапазон)."""
    if not trial:
        return "", ""
    n = trial.get("enrollment") or 0
    if domain == "R":
        if tool["tool"] == "неприменим":
            return "серьёзные", "одногрупповое: нет контрольной группы"
        if tool["tool"] == "ROBINS-I":
            return "серьёзные", "нерандомизированное сравнение: риск смешивания"
    if domain == "I":
        if n and n < 100:
            return "серьёзные", f"мало участников (n={n}): широкий доверительный интервал"
        if n >= 300 and trial.get("randomized"):
            return "нет серьёзных", f"крупное РКИ (n={n})"
    return "", ""


def outcome_credibility(group: str, store: dict, mol: dict) -> dict:
    """Один исход: категория GRADE эксперта + домены → [D_l; D_u] (Протокол, ф. 10–11)."""
    def val(k):
        return str((store.get(f"D.{group}.{k}") or {}).get("value", "") or "").strip()
    trial_id = val("trial")
    trial = next((t for t in mol.get("trials", []) if t["id"] == trial_id), None) \
        if trial_id else key_trial(mol)
    if not trial_id and not val("grade"):
        # предварительная оценка опирается на исследование с результатами, если оно есть:
        # идущее без результатов исследование ещё не доказательство
        with_res = [t for t in mol.get("trials", []) if t.get("has_results")
                    and t.get("registry") != "Drugs@FDA"]
        if with_res:
            trial = key_trial({"trials": with_res})
    tool = tool_for(trial)
    rob = rob2_overall({d: val(f"rob.{d}") or None for d, _ in ROB_DOMAINS}) \
        if tool["tool"] == "RoB 2" else {"overall": None, "missing": [], "flag": ""}
    grade = val("grade") or None
    if grade not in GRADE_LEVELS:
        grade = None
    # Эксперт ещё не оценил исход → предварительная оценка по записи реестра: стартовый
    # уровень GRADE по дизайну и домены, которые видны из реестра. Это диапазон, не точка.
    grade_auto = grade is None and tool["start"] is not None
    if grade_auto:
        grade = tool["start"]
        if grade == "High" and not (trial or {}).get("has_results"):
            grade = "Moderate"      # РКИ без опубликованных в реестре результатов — на уровень ниже
    q_items = []
    for d, name, w in GRADE_DOMAINS:
        j, why = val(d), ""
        if not j and grade_auto:
            j, why = auto_domain(d, trial, tool)
        q_items.append({"id": d, "name": name, "weight": w, "judgement": j or None,
                        "q": GRADE_JUDGE.get(j), "auto": bool(why), "why": why})
    known = [x for x in q_items if x["q"] is not None]
    ql = sum(x["weight"] * x["q"] for x in known)
    qu = ql + 100 * sum(x["weight"] for x in q_items if x["q"] is None)
    cov = 100 * sum(x["weight"] for x in known)
    if grade:
        lg, ug = GRADE_LEVELS[grade]
        dl, du = lg + (ug - lg) * ql / 100, lg + (ug - lg) * qu / 100
        point = dl if cov >= 100 else None
    else:
        dl = du = point = None
    return {"group": group, "outcome": val("outcome") or (trial or {}).get("primary_outcome", ""),
            "trial": trial, "tool": tool, "rob": rob,
            "rob_domains": {d: val(f"rob.{d}") or None for d, _ in ROB_DOMAINS},
            "grade": grade, "grade_preliminary": grade_auto,
            "domains": q_items, "Ql": ql, "Qu": qu, "coverage": cov,
            "lower": dl, "upper": du, "point": point}


def credibility(mol: dict, store: dict) -> dict:
    """Группы исходов 50/30/20 (ф. 12). Неизвестная группа — [0; 100] только во внешних
    границах. Точка — лишь когда у всех групп есть точки."""
    outs = {g: outcome_credibility(g, store, mol) for g, _, _ in GROUPS}
    lo = sum(b * (outs[g]["lower"] if outs[g]["lower"] is not None else 0) for g, _, b in GROUPS)
    hi = sum(b * (outs[g]["upper"] if outs[g]["upper"] is not None else 100) for g, _, b in GROUPS)
    point = (sum(b * outs[g]["point"] for g, _, b in GROUPS)
             if all(outs[g]["point"] is not None for g, _, _ in GROUPS) else None)
    missing = [name for g, name, _ in GROUPS if outs[g]["grade"] is None]
    prelim = [name for g, name, _ in GROUPS if outs[g]["grade_preliminary"]]
    known = len(missing) < len(GROUPS)
    approx = point if point is not None else ((lo + hi) / 2 if known else None)
    if point is not None:
        note = ""
    elif not known:
        note = "нет исследований для оценки — диапазон 0–100"
    elif prelim:
        note = ("≈ середина диапазона, предварительно: уровень GRADE взят по дизайну "
                "исследования из реестра, домены — по числу участников и наличию контроля. "
                "Точное значение ставит эксперт (RoB 2 / GRADE)")
    else:
        note = "≈ середина диапазона: домены GRADE оценены не полностью"
    return {"outcomes": outs, "lower": lo, "upper": hi, "point": point, "approx": approx,
            "preliminary": bool(prelim), "missing_groups": missing, "note": note}


# ===================================================================== M: рынок РФ
M_ITEMS = [("M1", "Выручка", .30), ("M2", "Целевая популяция", .20),
           ("M3.1", "Терапевтические альтернативы", .06), ("M3.2", "Концентрация рынка", .05),
           ("M3.3", "Будущие конкуренты", .04), ("M4.1", "Охват лечением", .08),
           ("M4.2", "Финансирование", .04), ("M4.3", "География", .03),
           ("M5.1", "Правовая задержка", .10), ("M5.2", "Правовое основание", .05),
           ("M6.1", "Физический рост закупок", .03), ("M6.2", "Денежный рост закупок", .02)]
STAGE_COEF = {1: 0.2, 2: 0.5, 3: 1.0}           # M3.3: зрелость конкурента; одобрен → 1.5
FUNDING = {"широкое": 100, "с ограничениями": 75, "отдельные группы": 50, "единичные": 25,
           "нет": 0}
LEGAL = {"подтверждена": 100, "договор": 75, "возможна лицензия": 50, "препятствия": 25,
         "нет пути": 0}


def _num(store: dict, key: str):
    rec = store.get(key)
    if not rec:
        return None, None
    try:
        return float(str(rec.get("value")).replace(" ", "").replace(",", ".")), rec
    except (TypeError, ValueError):
        return None, rec


def competitors(mol: dict, all_mols: list[dict]) -> tuple[float | None, int]:
    """M3.3: молекулы среза с теми же болезнями, взвешенные по зрелости (0,2/0,5/1,0/1,5)."""
    conds = {c.lower() for c in mol.get("conditions", []) if c}
    if not conds:
        return None, 0
    n_eff, n = 0.0, 0
    for o in all_mols:
        if o is mol or o["display"] == mol["display"] or o.get("hidden_reason"):
            continue
        if conds & {c.lower() for c in o.get("conditions", []) if c}:
            n += 1
            n_eff += 1.5 if o.get("approved_in") else STAGE_COEF.get(o.get("max_phase") or 0, 0.2)
    return n_eff, n


def market(mol: dict, manual: dict, store: dict, all_mols: list[dict] | None = None,
           today: date | None = None) -> dict:
    today = today or date.today()
    items = {iid: Item(iid, label, w) for iid, label, w in M_ITEMS}

    # M1 — выручка из расчёта по РФ (сохраняется кнопкой на вкладке «Расчёт по РФ»)
    r, rec = _num(store, "M.revenue_base")
    if r is not None:
        lo, _ = _num(store, "M.revenue_low")
        hi, _ = _num(store, "M.revenue_high")
        it = items["M1"]
        it.score, it.status, it.auto = norm_log(r, 1e7, 1e9), "FORECAST", True
        if lo is not None and hi is not None:
            it.lo, it.hi = sorted((norm_log(lo, 1e7, 1e9), norm_log(hi, 1e7, 1e9)))
        it.source, it.note = rec.get("source", "расчёт по РФ"), \
            f"база {r / 1e6:,.1f} млн ₽/год, шкала 10 млн – 1 млрд ₽ (лог.)".replace(",", " ").replace(".", ",")
    # M2 — целевая популяция
    n, rec = _num(store, "M.patients")
    if n is not None:
        it = items["M2"]
        it.score, it.auto = norm_log(n, 100, 100000), True
        it.status = rec.get("kind") or "PROXY"
        it.source, it.note = rec.get("source", ""), f"{n:,.0f} пациентов/год, шкала 100–100 000 (лог.)".replace(",", " ")
    # M3.1 — альтернативы: 100 / (1 + Nc)
    alt = (manual.get("rf_alternatives") or {}).get("value")
    try:
        nc = int(float(alt))
        it = items["M3.1"]
        it.score, it.status, it.auto = 100 / (1 + nc), "FACT", True
        it.source, it.note = (manual["rf_alternatives"].get("source") or "ручные данные"), f"альтернатив: {nc}"
    except (TypeError, ValueError):
        pass
    # M3.2 — концентрация: 100·(1 − HHI/10000)
    hhi, rec = _num(store, "M.hhi")
    if hhi is not None:
        it = items["M3.2"]
        it.score, it.status, it.auto = 100 * (1 - clip(hhi / 10000)), rec.get("kind") or "CALCULATED", True
        it.source, it.note = rec.get("source", ""), f"HHI {hhi:.0f}"
    # M3.3 — будущие конкуренты из самого среза
    if all_mols:
        neff, cnt = competitors(mol, all_mols)
        if neff is not None:
            it = items["M3.3"]
            it.score, it.status, it.auto = 100 / (1 + neff), "PROXY", True
            it.source = "срез радара: молекулы с теми же болезнями"
            it.note = f"программ: {cnt}, взвешенно N_eff = {neff:.1f}"
    # M4.1 — охват: 100·k_a
    ka, rec = _num(store, "M.access")
    if ka is not None:
        it = items["M4.1"]
        it.score, it.status, it.auto = 100 * clip(ka), rec.get("kind") or "FORECAST", True
        it.source, it.note = rec.get("source", ""), f"доступ к терапии {ka:.0%}"
    # M4.2, M5.2 — категории
    for key, iid, table in (("M.funding", "M4.2", FUNDING), ("M.legal_basis", "M5.2", LEGAL)):
        rec = store.get(key)
        if rec and rec.get("value") in table:
            it = items[iid]
            it.score, it.status = float(table[rec["value"]]), rec.get("kind") or "FACT"
            it.source, it.note = rec.get("source", ""), rec["value"]
    if items["M5.2"].score is None and str((manual.get("ru_partner") or {}).get("value", "")).lower() in ("да", "yes", "1", "true"):
        it = items["M5.2"]
        it.score, it.status, it.auto = 25.0, "PROXY", True
        it.source, it.note = "ручные данные: ru_partner", "права в РФ у другой компании — нужна смена стратегии"
    # M4.3 — география: регионы с поставками / регионы всего
    reg, rec = _num(store, "M.regions")
    if reg is not None:
        it = items["M4.3"]
        it.score, it.status = 100 * clip(reg / 89), rec.get("kind") or "FACT"
        it.source, it.note = rec.get("source", ""), f"регионов с поставками: {reg:.0f} из 89"
    # M5.1 — правовая задержка по патенту РФ/ЕАЭС (Tmax = 10 лет)
    py = (manual.get("patent_ru_expiry_year") or {}).get("value")
    try:
        y_legal = int(float(py))
        y_ready, rec = _num(store, "M.ready_year")
        y_ready = int(y_ready) if y_ready else today.year + 2
        delay = max(0, y_legal - y_ready)
        it = items["M5.1"]
        it.score, it.status, it.auto = 100 * clip(1 - delay / 10), "CALCULATED", True
        it.source = manual["patent_ru_expiry_year"].get("source") or "ручные данные"
        it.note = f"патент до {y_legal}, готовность {y_ready}: задержка {delay} г."
    except (TypeError, ValueError):
        pass
    # M6 — рост закупок: CAGR, пороги −10…+20 %/год
    for key, iid in (("M.cagr_volume", "M6.1"), ("M.cagr_money", "M6.2")):
        g, rec = _num(store, key)
        if g is not None:
            it = items[iid]
            it.score, it.status = 100 * clip((g + 10) / 30), rec.get("kind") or "CALCULATED"
            it.source, it.note = rec.get("source", ""), f"CAGR {g:+.1f}%/год"
    for iid in items:                                   # прямое значение эксперта важнее
        _apply_expert(items[iid], store.get(f"M.{iid}"))
    lst = list(items.values())
    agg = aggregate(lst)
    crit = [f"{i} {items[i].label}" for i in ("M1", "M2") if not items[i].informative()]
    flags = []
    if items["M5.1"].score is None and items["M5.2"].score is None:
        flags.append("правовой статус не проверен — рекомендация запуска невозможна")
    if items["M5.2"].score is not None and items["M5.2"].score <= 25:
        flags.append("правовое препятствие для выбранной стратегии")
    allowed = agg["pre"] is not None and agg["coverage"] >= MIN_COVERAGE and not crit
    band = None
    if allowed:
        p = agg["pre"]
        band = ("приоритетная продуктовая экспертиза" if p >= 80 else "углублённый анализ" if p >= 60
                else "дополнительная проверка" if p >= 40 else "мониторинг" if p >= 20
                else "снижение приоритета")
    return {"items": lst, **agg, "critical_missing": crit, "flags": flags,
            "ranking_allowed": allowed, "band": band}


# ===================================================================== рекомендация
def _band(lo: float | None, hi: float | None, cuts: tuple[float, float]) -> str | None:
    """Категория по интервалу: определена, только если весь интервал в одной полосе."""
    if lo is None or hi is None:
        return None
    cat = lambda v: "Низкая" if v < cuts[0] else "Средняя" if v < cuts[1] else "Высокая"  # noqa: E731
    return cat(lo) if cat(lo) == cat(hi) else None


MATRIX = {("Высокая", "Низкая"): "Низкий приоритет", ("Высокая", "Средняя"): "Рассмотреть",
          ("Высокая", "Высокая"): "Приоритетный анализ",
          ("Средняя", "Низкая"): "Низкий приоритет", ("Средняя", "Средняя"): "Дополнительный анализ",
          ("Средняя", "Высокая"): "Проверка доказательств",
          ("Низкая", "Низкая"): "Снизить приоритет", ("Низкая", "Средняя"): "Наблюдение",
          ("Низкая", "Высокая"): "Активный мониторинг"}


def recommendation(P: dict, D: dict, M: dict) -> dict:
    """Матрица Методики 2.0 (п. 11) — только после проверки блокировок."""
    reasons = []
    if P["critical_missing"]:
        reasons.append("нет ключевого результата: " + ", ".join(P["critical_missing"]))
    reasons += P["flags"]
    if P["pre"] is not None and P["coverage"] < MIN_COVERAGE:
        reasons.append(f"полнота P {P['coverage']:.0f}% < 70%")
    p_cat = _band(P["pre"], P["pre"], (45, 70)) if P["pre"] is not None else None
    d_cat = (_band(D["point"], D["point"], (50, 75)) if D["point"] is not None
             else _band(D["lower"], D["upper"], (50, 75)))
    d_approx = False
    if d_cat is None and D.get("approx") is not None:       # интервал пересекает порог
        d_cat, d_approx = _band(D["approx"], D["approx"], (50, 75)), True
    if d_cat is None:
        reasons.append("достоверность не определена: " + (D["note"] or "интервал пересекает пороги"))
    if reasons or p_cat is None:
        return {"category": "Экспертная проверка / сбор данных", "p_cat": p_cat, "d_cat": d_cat,
                "reasons": reasons or ["P не рассчитана"], "market": M.get("band"),
                "market_flags": M["flags"]}
    notes = ["достоверность приблизительная (середина диапазона) — уточнить RoB 2 / GRADE"] \
        if d_approx or D.get("preliminary") else []
    return {"category": MATRIX[(d_cat, p_cat)], "p_cat": p_cat, "d_cat": d_cat, "reasons": notes,
            "market": M.get("band"), "market_flags": M["flags"], "preliminary": bool(notes)}


def evaluate(mol: dict, store_rows: dict, all_mols: list[dict] | None = None,
             today: date | None = None) -> dict:
    manual = mol.get("manual", {})
    P = clinical(mol, manual, store_rows)
    D = credibility(mol, store_rows)
    M = market(mol, manual, store_rows, all_mols, today)
    return {"P": P, "D": D, "M": M, "rec": recommendation(P, D, M)}
