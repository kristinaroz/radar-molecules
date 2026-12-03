"""Три шкалы по методикам команды: перспективность терапии P (методика IZVARIONO, radar/izvarino.py), достоверность D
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
P_ITEMS = [  # методика IZVARIONO: (ID, название, целый вес); сумма 66
    ("E1", "Основной терапевтический исход", 20), ("E2", "Дополнительная клиническая польза", 7),
    ("E3", "Устойчивость пользы", 5), ("E4", "Эффект в заданной подгруппе", 3),
    ("S1", "Серьёзные НЯ", 10), ("S2", "Смертельная токсичность", 5),
    ("S3", "Прекращение препарата из-за НЯ", 5), ("S4", "Тяжёлая или длительная токсичность", 5),
    ("A1", "Сложность введения", 2), ("A2", "Число введений за 28 дней", 2),
    ("A3", "Дни мониторинга за 28 дней", 1), ("A4", "Неполучение первой дозы", 1),
]
P_BLOCKS = {"E": ("Эффективность", 35), "S": ("Безопасность", 25), "A": ("Применение и получение", 6)}
P_HINTS = {
    "E": "s = 100·clip(b / 2δ; 0; 1): нет преимущества 0, δ → 50, 2δ и больше → 100",
    "S": "s = 100·max(0; 1 − max(p_T / L_abs; избыток / L_excess))",
    "A": "s = clip(50 + 50·(q_C − q_T) / Δ; 0; 100): как у контроля → 50",
}

# Как значение каждого фактора получается из реестра и как его ставит эксперт, если
# результатов в реестре нет. Формулы и пороги — тестовый профиль методики IZVARIONO.
_E_FALLBACK = ("эксперт", "результатов в реестре нет: та же формула по числам публикации; "
               "одногрупповое исследование — только диапазон по внешнему ориентиру: "
               "≥ 1,5× ориентира → 65–80; в 1,1–1,5 раза → 60–75; на уровне → 40–55; ниже → 10–25")
P_RUBRIC = {
    "E1": ("Основной терапевтический исход: контраст исследуемой терапии T и контроля C по первичной "
           "точке ключевого исследования", [
        ("формула", "s = 100·clip(b / 2δ; 0; 1): b ≤ 0 → 0; ½δ → 25; δ → 50; 1,5δ → 75; ≥ 2δ → 100"),
        ("δ", "разность долей — 0,10 (10 п. п.); HR, ОР, ОШ — ln(1/0,80) = 0,223: "
              "HR 0,80 → 50, HR 0,64 → 100, HR 1,00 → 0"),
        _E_FALLBACK,
    ], "реестр: первичный исход из профиля — HR с явным направлением или доли по группам; иначе эксперт"),
    "E2": ("Дополнительная клиническая польза: вторичные исходы эффективности", [
        ("формула", "как E1 для каждого запланированного вторичного исхода; вес 7 делится между ними "
                    "поровну, неоценённый исход — [0; 100]"), _E_FALLBACK,
    ], "эксперт: публикация"),
    "E3": ("Устойчивость пользы: отдельный сравнительный исход длительности", [
        ("формула", "как E1; повтор первичного исхода не учитывается"), _E_FALLBACK,
    ], "эксперт: публикация"),
    "E4": ("Эффект в заранее заданной подгруппе", [
        ("формула", "как E1 по контрасту T и C внутри подгруппы; подгруппа только в критериях "
                    "включения результат не подтверждает"), _E_FALLBACK,
    ], "эксперт: публикация"),
    "S1": ("Хотя бы одно серьёзное нежелательное явление", [
        ("формула", "p = seriousNumAffected / seriousNumAtRisk по группе; избыток = max(0; p_T − p_C); "
                    "s = 100·max(0; 1 − max(p_T / 0,40; избыток / 0,10))"),
        ("пример", "p_C 0,20: p_T 0,10 → 75; 0,20 → 50; 0,25 → 37,5; 0,30 → 0"),
        ("без контроля", "p_C принимается в [0; 1] — диапазон"),
        ("эксперт", "результатов в реестре нет: та же формула по таблице безопасности публикации; "
                    "без чисел — 80–100 реже стандарта, 60–79 на уровне, 40–59 чаще, 0–39 намного чаще"),
    ], "реестр: adverseEventsModule.eventGroups; иначе эксперт"),
    "S2": ("Смертельная токсичность с заданной атрибуцией", [
        ("формула", "как S1, L_abs 0,05, L_excess 0,02; смертность от всех причин — не S2"),
        ("эксперт", "по публикации: 100 — связанных смертей нет; 70 — < 1 %; 40 — 1–3 %; 0 — > 3 %"),
    ], "эксперт: публикация"),
    "S3": ("Окончательное прекращение препарата из-за НЯ", [
        ("формула", "как S1, L_abs 0,20, L_excess 0,10"),
        ("эксперт", "по публикации: ≤ 5 % → 80–100; 5–10 % → 60–79; 10–20 % → 40–59; > 20 % → 0–39"),
    ], "эксперт: публикация"),
    "S4": ("Тяжёлая (степень ≥ 3), длительная или неразрешившаяся токсичность", [
        ("формула", "как S1, L_abs 0,30, L_excess 0,15"),
        ("эксперт", "по публикации: 80–100 обратима без мер; 60–79 управляется перерывом или снижением "
                    "дозы; 40–59 требует госпитализации; 0–39 необратима"),
    ], "эксперт: публикация"),
    "A1": ("Сложность одного введения: q = 0 внутрь; 1 самостоятельная инъекция; 2 амбулаторно "
           "специалистом; 3 стационар или специализированная процедура", [
        ("формула", "s = clip(50 + 50·(q_C − q_T) / 2; 0; 100): T 1, C 2 → 75; как у контроля → 50"),
        ("без контроля", "q_C в [0; 3] — диапазон"),
    ], "эксперт: протокол и инструкция"),
    "A2": ("Число обязательных введений за дни 1–28: ежедневно 28, дважды в день 56, "
           "еженедельно 4, раз в 2–3 недели 2", [
        ("формула", "как A1, Δ = 4: на 2 введения меньше → 75, больше → 25"),
    ], "эксперт: протокол"),
    "A3": ("Дополнительные дни очного мониторинга за 28 дней", [
        ("формула", "как A1, Δ = 4 дня: на 4 дня больше контроля → 0"),
    ], "эксперт: протокол"),
    "A4": ("Доля назначенных, не получивших первую дозу по организационной или производственной "
           "причине", [
        ("формула", "как A1, Δ = 0,10: T 0,05, C 0,10 → 75; неизвестная причина — диапазон"),
    ], "эксперт: публикация"),
}


def rubric_text(iid: str) -> str:
    what, anchors, src = P_RUBRIC[iid]
    return what + ". " + "; ".join(f"{a} — {b}" for a, b in anchors) + f". Источник: {src}."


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


IZV_STATUS = {"observed": "REGISTRY", "derived": "REGISTRY", "identified_from_bounds": "REGISTRY",
              "bounded": "BOUNDED", "expert": "EXPERT", "not_applicable": "NOT_APPLICABLE",
              "external_control": "EXTERNAL"}
STATUS_RU.update({"REGISTRY": "из реестра", "BOUNDED": "границы по реестру", "EXPERT": "эксперт",
                  "EXTERNAL": "внешний контроль"})


def clinical(mol: dict, manual: dict, store: dict) -> dict:
    """P по методике IZVARIONO: результаты ClinicalTrials.gov → балл эксперта → пропуск."""
    from . import izvarino
    ncts = [t["id"] for t in mol.get("trials", []) if t.get("registry") == "ClinicalTrials.gov"]
    records = [r for n in sorted(set(ncts)) if (r := izvarino.load_full(n))]
    flags = []
    if (store.get("P.flag_safety") or {}).get("value") in ("да", "yes", "1", "true"):
        flags.append("критический сигнал безопасности — экспертная проверка")
    R = izvarino.evaluate_molecule(records, store, blocked=bool(flags),
                                   modality=izvarino.modality_of(mol, store))
    items = []
    for f in R["factors"]:
        it = Item(f["id"], f["label"], float(f["weight"]))
        if f["score"] is not None:
            it.score = f["score"]
        elif (f["lo"], f["hi"]) != (0.0, 100.0):
            it.lo, it.hi = f["lo"], f["hi"]
        it.status = IZV_STATUS.get(f["state"], "MISSING")
        it.auto = f["state"] in izvarino.DIRECT | {"bounded", "external_control"}
        it.source = f["source"]
        it.note = "; ".join(x for x in (f["value"], f["formula"], f["note"]) if x)
        items.append(it)
    crit = [f"{f['id']} {f['label']}" for f in R["factors"] if f["critical"] and f["score"] is None]
    return {"items": items, "factors": R["factors"], "pre": R["pre"], "coverage": R["coverage"],
            "lower": R["lower"], "upper": R["upper"], "rank": R["rank"],
            "interval_coverage": R["interval_coverage"], "direct_coverage": R["direct_coverage"],
            "status": R["status"], "category": R["category"], "reasons": R["reasons"],
            "critical_missing": crit, "flags": flags, "ranking_allowed": R["status"] == "ranked",
            "key_nct": R["key_nct"], "n_records": len(records), "gaps": R["gaps"],
            "from_registry": R["from_registry"], "from_expert": R["from_expert"],
            "from_external": R["from_external"], "modality": R["modality"],
            "modality_label": R["modality_label"], "modality_why": R["modality_why"],
            "thresholds": R["thresholds"],
            "coverage_label": coverage_label(R["coverage"])}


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
# Повышение уровня GRADE (GRADE Handbook, 5.2): большой эффект (RR > 2 или < 0,5) — на 1 уровень,
# очень большой (RR > 5 или < 0,2) — на 2, градиент доза–ответ — на 1. Применяется только когда
# ни один домен не оценён как «очень серьёзные»; выше «высокой» не поднимает.
# Нужен прежде всего одногрупповым исследованиям клеточной терапии в рефрактерных популяциях,
# где драматический эффект против исторического контроля — основное доказательство.
GRADE_UP = {"нет": 0, "большой эффект": 1, "очень большой эффект": 2, "градиент доза–ответ": 1}
GRADE_ORDER = ["Very low", "Low", "Moderate", "High"]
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
    return {"tool": "неприменим", "start": "Low",
            "why": "нерандомизированное сравнение: RoB 2 неприменим, риск смешивания"}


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
            return "серьёзные", ("одногрупповое: нет контрольной группы"
                                 if "одногрупп" in tool["why"] else "нерандомизированное сравнение: риск смешивания")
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
    up = val("U")
    upgrade = {"judgement": up or None, "levels": 0, "applied": False, "why": ""}
    q_items = []
    for d, name, w in GRADE_DOMAINS:
        j, why = val(d), ""
        if not j and grade_auto:
            j, why = auto_domain(d, trial, tool)
        q_items.append({"id": d, "name": name, "weight": w, "judgement": j or None,
                        "q": GRADE_JUDGE.get(j), "auto": bool(why), "why": why})
    if grade and GRADE_UP.get(up, 0) > 0:
        if any(x["judgement"] == "очень серьёзные" for x in q_items):
            upgrade["why"] = "не применено: есть домен «очень серьёзные»"
        else:
            old = grade
            grade = GRADE_ORDER[min(GRADE_ORDER.index(grade) + GRADE_UP[up], 3)]
            upgrade.update(levels=GRADE_UP[up], applied=grade != old,
                           why=f"{GRADE_RU[old]} → {GRADE_RU[grade]} ({up})")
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
            "grade": grade, "grade_preliminary": grade_auto, "upgrade": upgrade,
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
    from .decision import decide
    return {"P": P, "D": D, "M": M, "rec": recommendation(P, D, M),
            "decision": decide(mol, manual, store_rows, P, D)}
