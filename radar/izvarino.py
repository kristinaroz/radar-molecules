"""Перспективность применения терапии P по методике IZVARIONO — из результатов ClinicalTrials.gov.

P 0–100: эффективность E1–E4, безопасность S1–S4, нагрузка применения и получения A1–A4.
Достоверность D считается отдельно.

Из полной записи ClinicalTrials.gov (API v2) автоматически извлекаются только однозначные значения:
  E1 — по исходу, заданному в профиле: HR с явным направлением сравнения или доли пациентов
       с исходом в группах; S1 — доли пациентов с серьёзными НЯ в группах.
Группы T и C сопоставляются только по точному совпадению названий с группами протокола.
Остальные факторы ставит эксперт по формулам методики на числах публикации (статус «эксперт»);
без значения — пропуск: диапазон [0; 100], точку не меняет.

Пороги — тестовый профиль прототипа (PROFILE). Для рабочего применения нужны пороги
показания и исхода; пользователь досье их не вводит.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime
from pathlib import Path

import requests

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FULL_DIR = DATA_DIR / "ctgov_full"
API_STUDY = "https://clinicaltrials.gov/api/v2/studies/{nct}"

# ------------------------------------------------------------------ профиль
PROFILE = {
    "version": "0.1-test",
    "basis": "тестовый профиль прототипа; пороги показаний не утверждены",
    "factors": {
        "E1": {"label": "Основной терапевтический исход", "weight": 20, "critical": True},
        "E2": {"label": "Дополнительная клиническая польза", "weight": 7},
        "E3": {"label": "Устойчивость пользы", "weight": 5},
        "E4": {"label": "Эффект в заданной подгруппе", "weight": 3},
        "S1": {"label": "Серьёзные НЯ", "weight": 10, "critical": True, "L_abs": 0.40, "L_excess": 0.10},
        "S2": {"label": "Смертельная токсичность", "weight": 5, "L_abs": 0.05, "L_excess": 0.02},
        "S3": {"label": "Прекращение препарата из-за НЯ", "weight": 5, "L_abs": 0.20, "L_excess": 0.10},
        "S4": {"label": "Тяжёлая или длительная токсичность", "weight": 5, "L_abs": 0.30, "L_excess": 0.15},
        "A1": {"label": "Сложность введения", "weight": 2, "delta": 2},
        "A2": {"label": "Число введений за 28 дней", "weight": 2, "delta": 4},
        "A3": {"label": "Дни мониторинга за 28 дней", "weight": 1, "delta": 4},
        "A4": {"label": "Неполучение первой дозы", "weight": 1, "delta": 0.10},
    },
    # минимальный клинически значимый межгрупповой эффект delta (в единицах b)
    "delta": {"difference": 0.10, "ratio": -math.log(0.80)},
    # исходы эффективности, заданные в профиле заранее: название, шаблон, направление для долей
    # (+1 — больше лучше). Исход вне списка получает статус profile_missing.
    "endpoints": [
        ("общая выживаемость", r"\boverall survival\b", 1),
        ("выживаемость без прогрессирования", r"progression[- ]free survival", 1),
        ("бессобытийная выживаемость", r"event[- ]free survival", 1),
        ("безрецидивная выживаемость", r"(relapse|recurrence|disease)[- ]free survival", 1),
        ("объективный ответ",
         r"\b(objective|overall|best overall|confirmed objective) response\b|\bORR\b|\bBOR\b", 1),
        ("полная ремиссия или полный ответ",
         r"\b(stringent )?complete (remission|response|metabolic response)\b|\bp?CR rate\b", 1),
        ("МОБ-негативность", r"minimal residual disease|measurable residual disease|\bMRD\b", 1),
        ("ответ ПСА ≥50 %", r"\bPSA\s?50\b|\bPSA (response|decline|reduction)", 1),
        ("устойчивая кастрация (контрольный пример HERO)", r"\bsustained castration\b", 1),
    ],
    # первичные исходы фазы 1 — безопасность и фармакокинетика; тогда E1 берётся по первому
    # вторичному исходу эффективности из списка выше (порядок записи, не величина эффекта)
    "safety_primary": r"adverse|toxicit|dose[- ]limiting|\bDLT|safety|tolerab|pharmacokinetic|"
                      r"maximum tolerated|\bMTD\b|recommended phase|\bRP2D\b|\bCmax\b|\bAUC\b",
    # внешний (исторический) контроль: порог эффекта выше — сравнение с другой популяцией
    "delta_external": 0.15,
}

# ------------------------------------------------------------------ модальности
# Пороги безопасности зависят от класса терапии: у CAR-T синдром высвобождения цитокинов и
# нейротоксичность ожидаемы и управляемы, у антител — инфузионные реакции. Значения —
# тестовый профиль прототипа, как и базовые пороги; утверждает клинический эксперт.
MODALITIES = {
    "small": {"label": "малая молекула", "safety": {}, "na": {},
              "why": "базовый профиль методики"},
    "biologic": {
        "label": "биопрепарат: антитело, ADC, биспецифик, белок",
        "safety": {"S1": (0.50, 0.12), "S4": (0.40, 0.15)},
        "na": {},
        "why": "инфузионные и иммуноопосредованные НЯ ожидаемы у класса; порог абсолютной "
               "частоты выше, порог превышения над контролем почти прежний"},
    "cell": {
        "label": "клеточная или генная терапия: CAR-T, TCR-T, NK, стволовые клетки, вектор",
        "safety": {"S1": (0.70, 0.25), "S2": (0.08, 0.03), "S4": (0.60, 0.20)},
        "na": {"S3": "однократное введение: прекращать после введения нечего"},
        "why": "синдром высвобождения цитокинов, нейротоксичность и цитопении ожидаемы у класса "
               "и входят в серьёзные НЯ почти у всех; S3 неприменим при однократной инфузии"},
}
MODALITY_RU = {"малая молекула": "small", "биопрепарат": "biologic", "клеточная терапия": "cell",
               "small": "small", "biologic": "biologic", "cell": "cell"}

# Исторические контроли для одногрупповых исследований: только опубликованные когорты с
# той же популяцией. Подставляются, если условия записи совпадают с шаблоном.
BENCHMARKS = [
    {"id": "SCHOLAR-1", "conditions": r"large b[- ]cell|\bdlbcl\b|\blbcl\b",
     "setting": r"refractory|relapsed|r/r", "endpoint": "объективный ответ", "p": 0.26,
     "source": "SCHOLAR-1 (Crump M. et al., Blood 2017;130:1800–1808): рефрактерная DLBCL, ORR 26 %"},
    {"id": "SCHOLAR-1", "conditions": r"large b[- ]cell|\bdlbcl\b|\blbcl\b",
     "setting": r"refractory|relapsed|r/r", "endpoint": "полная ремиссия или полный ответ", "p": 0.07,
     "source": "SCHOLAR-1 (Crump M. et al., Blood 2017;130:1800–1808): рефрактерная DLBCL, CR 7 %"},
    {"id": "MAMMOTH", "conditions": r"multiple myeloma|\bmyeloma\b",
     "setting": r"refractory|relapsed|r/r", "endpoint": "объективный ответ", "p": 0.31,
     "source": "MAMMOTH (Gandhi U.H. et al., Leukemia 2019;33:2266–2275): миелома, "
               "рефрактерная к анти-CD38, ORR 31 %"},
]


def profile_for(modality: str = "small") -> dict:
    """Пороги факторов для модальности: базовый профиль + замены порогов безопасности."""
    mod = MODALITIES.get(modality) or MODALITIES["small"]
    facs = {k: dict(v) for k, v in PROFILE["factors"].items()}
    for fid, (la, le) in mod["safety"].items():
        facs[fid].update(L_abs=la, L_excess=le)
    return {"modality": modality if modality in MODALITIES else "small", "label": mod["label"],
            "factors": facs, "na": mod["na"], "why": mod["why"]}


def modality_of(mol: dict | None, store: dict | None = None) -> str:
    """Класс терапии: решение эксперта P.modality → флаги конвейера → тип молекулы → имя."""
    v = str(((store or {}).get("P.modality") or {}).get("value", "") or "").strip().lower()
    if v in MODALITY_RU:
        return MODALITY_RU[v]
    mol = mol or {}
    mtype = str(mol.get("molecule_type") or "").lower()
    if mol.get("is_cell") or mtype in ("cell", "gene", "клеточный"):
        return "cell"
    if mol.get("is_biologic") or mtype in ("antibody", "protein", "биопрепарат", "enzyme",
                                           "oligonucleotide", "oligosaccharide"):
        return "biologic"
    from .names import is_biologic, is_cell_product
    names = [mol.get("display", "")] + list(mol.get("synonyms") or [])
    if any(is_cell_product(n or "") for n in names):
        return "cell"
    if any(is_biologic(n or "") for n in names):
        return "biologic"
    return "small"
FACTORS = list(PROFILE["factors"])
TOTAL_WEIGHT = sum(f["weight"] for f in PROFILE["factors"].values())      # 66
MIN_COVERAGE = 70.0

STATE_RU = {"observed": "из реестра", "derived": "вычислено по реестру",
            "bounded": "границы по реестру", "identified_from_bounds": "определено по границам",
            "expert": "эксперт", "missing_in_record": "нет в записи", "not_posted": "результатов нет",
            "ambiguous": "неоднозначно", "invalid": "ошибка данных",
            "not_applicable": "неприменимо", "profile_missing": "нет порога профиля",
            "fetch_error": "запись не загружена", "expert_only": "вводит эксперт",
            "external_control": "внешний контроль"}
DIRECT = {"observed", "derived", "identified_from_bounds"}


def clip(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


# ------------------------------------------------------------------ формулы (разделы 6–8)
def benefit(b: float, delta: float) -> float:
    return 100 * clip(b / (2 * delta), 0, 1)


def safety(p_t: float, p_c: float, l_abs: float, l_excess: float) -> float:
    excess = max(0.0, p_t - p_c)
    return 100 * max(0.0, 1 - max(p_t / l_abs, excess / l_excess))


def safety_bounds(t: tuple, c: tuple, l_abs: float, l_excess: float) -> tuple[float, float]:
    """p_T в [tL; tU], p_C в [cL; cU]: l = safety(tU, cL), u = safety(tL, cU)."""
    return safety(t[1], c[0], l_abs, l_excess), safety(t[0], c[1], l_abs, l_excess)


def convenience(q_t: float, q_c: float, delta: float) -> float:
    return clip(50 + 50 * (q_c - q_t) / delta, 0, 100)


def convenience_bounds(t: tuple, c: tuple, delta: float) -> tuple[float, float]:
    return convenience(t[1], c[0], delta), convenience(t[0], c[1], delta)


# ------------------------------------------------------------------ фактор
def factor(fid: str, state: str, score=None, lo=None, hi=None, **kw) -> dict:
    """score — точка; [lo; hi] — границы в баллах. Неизвестное — [0; 100]."""
    if score is not None:
        lo = hi = score
    elif lo is not None and hi is not None and abs(hi - lo) < 1e-9:
        score, state = lo, ("identified_from_bounds" if state == "bounded" else state)
    if lo is None or hi is None:
        lo, hi = 0.0, 100.0
    p = PROFILE["factors"][fid]
    return {"id": fid, "label": p["label"], "weight": p["weight"], "critical": p.get("critical", False),
            "state": state, "score": score, "lo": lo, "hi": hi,
            "value": kw.get("value", ""), "source": kw.get("source", ""), "note": kw.get("note", ""),
            "formula": kw.get("formula", "")}


# ------------------------------------------------------------------ итог (раздел 11)
def aggregate(factors: list[dict], blocked: bool = False) -> dict:
    J = [f for f in factors if f["state"] != "not_applicable"]
    W = sum(f["weight"] for f in J)
    if W == 0:
        return {"P": None, "pre": None, "coverage": 0.0, "interval_coverage": 0.0,
                "direct_coverage": 0.0, "lower": None, "upper": None, "rank": None,
                "status": "not_applicable", "reasons": ["профиль неприменим"], "category": None}
    K = [f for f in J if f["score"] is not None]
    H = [f for f in J if f["score"] is not None or (f["lo"], f["hi"]) != (0.0, 100.0)]
    WK = sum(f["weight"] for f in K)
    Z = sum(f["weight"] * f["score"] for f in K)
    pre = Z / WK if WK > 0 else None
    p_min = sum(f["weight"] * f["lo"] for f in J) / W
    p_max = sum(f["weight"] * f["hi"] for f in J) / W
    coverage = 100 * WK / W
    reasons = []
    unknown_crit = [f"{f['id']} {f['label']}" for f in J if f["critical"] and f["score"] is None]
    if blocked:
        status = "blocked"
        reasons.append("критический сигнал безопасности")
    elif unknown_crit or coverage < MIN_COVERAGE:
        status = "monitoring_only"
        if unknown_crit:
            reasons.append("нет точки по критическому фактору: " + ", ".join(unknown_crit))
        if coverage < MIN_COVERAGE:
            reasons.append(f"полнота {coverage:.0f} % < 70 %")
    else:
        status = "ranked"
    rank = (pre + p_min) / 2 if status == "ranked" and pre is not None else None
    category = None
    if pre is not None:
        category = "низкая" if pre < 45 else "средняя" if pre < 70 else "высокая"
        e1 = next((f for f in J if f["id"] == "E1"), None)
        if category == "высокая" and not (status == "ranked" and e1 and e1["score"] is not None
                                          and e1["score"] >= 50):
            reasons.append("метка «высокая» требует допуска к рейтингу и E1 ≥ 50")
        if (p_min < 45 <= p_max) or (p_min < 70 <= p_max):
            reasons.append("диапазон пересекает границу категории")
    return {"P": pre if coverage >= 100 else None, "pre": pre, "coverage": coverage,
            "interval_coverage": 100 * sum(f["weight"] for f in H) / W,
            "direct_coverage": 100 * sum(f["weight"] for f in K if f["state"] in DIRECT) / W,
            "lower": p_min, "upper": p_max, "rank": rank, "status": status,
            "reasons": reasons, "category": category}


def gap_influence(factors: list[dict]) -> list[tuple[str, float]]:
    """Влияние пропуска_i = a_i·(u_i − l_i)/W, по убыванию."""
    J = [f for f in factors if f["state"] != "not_applicable"]
    W = sum(f["weight"] for f in J) or 1
    out = [(f"{f['id']} {f['label']}", f["weight"] * (f["hi"] - f["lo"]) / W) for f in J]
    return sorted([x for x in out if x[1] > 0], key=lambda x: -x[1])


# ------------------------------------------------------------------ загрузка записи
def fetch_full(nct: str, timeout: int = 60, attempts: int = 3) -> dict:
    """GET /api/v2/studies/{NCT}?format=json — полная запись с результатами; кеш с датой."""
    FULL_DIR.mkdir(parents=True, exist_ok=True)
    path = FULL_DIR / f"{nct}.json"
    last_err = ""
    for i in range(attempts):
        try:
            r = requests.get(API_STUDY.format(nct=nct), params={"format": "json"}, timeout=timeout)
            r.raise_for_status()
            rec = {"nct": nct, "fetched_at": datetime.now().isoformat(timespec="seconds"),
                   "status": "ok", "study": r.json()}
            path.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            return rec
        except Exception as e:          # noqa: BLE001 — сеть: сохраняем последний успешный снимок
            last_err = f"{type(e).__name__}: {e}"[:200]
            time.sleep(2 * (i + 1))
    cached = load_full(nct)
    if cached:
        cached = {**cached, "status": "fetch_error_cached", "error": last_err}
        return cached
    return {"nct": nct, "status": "fetch_error", "error": last_err, "study": None}


def load_full(nct: str) -> dict | None:
    path = FULL_DIR / f"{nct}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


# ------------------------------------------------------------------ разбор записи
def _g(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _num(v) -> float | None:
    """Строка из реестра → число; «<5», «NA» и пустое — None."""
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    return float(s)


COMPARATOR_TYPES = {"ACTIVE_COMPARATOR", "PLACEBO_COMPARATOR", "SHAM_COMPARATOR", "NO_INTERVENTION"}
def arm_roles(study: dict) -> dict[str, str]:
    """Название группы → роль: T (исследуемая) или C (контроль)."""
    arms = _g(study, "protocolSection", "armsInterventionsModule", "armGroups", default=[]) or []
    roles = {}
    for a in arms:
        t = (a.get("type") or "").upper()
        role = "T" if t == "EXPERIMENTAL" else "C" if t in COMPARATOR_TYPES else ""
        if role:
            roles[_norm(a.get("label", ""))] = role
    return roles


def map_groups(groups: list[dict], roles: dict[str, str]) -> dict[str, str]:
    """id группы модуля результатов → T/C только при точном совпадении названия с группой
    протокола. Совпадения суффиксов OG000/EG000 и похожих названий недостаточно."""
    return {g["id"]: roles[_norm(g.get("title", ""))] for g in groups or []
            if _norm(g.get("title", "")) in roles}


def _pick_tc(mapping: dict[str, str]) -> tuple[str | None, str | None, str]:
    t = [g for g, r in mapping.items() if r == "T"]
    c = [g for g, r in mapping.items() if r == "C"]
    if len(t) == 1 and len(c) == 1:
        return t[0], c[0], "comparative"
    if len(t) == 1 and not c:
        return t[0], None, "single_arm"
    return None, None, "ambiguous"


POOLED = re.compile(r"\b(overall|total|all (participants|patients|subjects|cohorts|treated)|"
                    r"pooled|combined)\b", re.I)


def resolve_tc(groups: list[dict], roles: dict[str, str],
               sizes: dict[str, float] | None = None) -> tuple[str | None, str | None, str, str]:
    """Группы T и C в модуле результатов. Сначала точное совпадение названий (как раньше).
    Если оно неоднозначно, правила, не зависящие от величины эффекта:
      • один контроль и несколько доз/когорт препарата → крупнейшая группа препарата против контроля;
      • протокол без контроля и объединённая группа («Overall», «Total», «All participants») → она;
      • протокол без контроля и несколько когорт → крупнейшая когорта (обычно расширение на RP2D);
      • протокол без контроля из одной группы и одна группа в результатах → она.
    Возвращает (T, C, дизайн, пояснение)."""
    groups = groups or []
    sizes = sizes or {}
    mapping = map_groups(groups, roles)
    t, c, design = _pick_tc(mapping)
    if design != "ambiguous":
        return t, c, design, ""
    ts = [g for g, r in mapping.items() if r == "T"]
    cs = [g for g, r in mapping.items() if r == "C"]
    title = {g["id"]: g.get("title", "") for g in groups}

    def largest(ids):
        known = [i for i in ids if sizes.get(i)]
        if not known:
            return None
        return max(known, key=lambda i: (sizes[i], -ids.index(i)))
    if len(ts) > 1 and len(cs) == 1:
        big = largest(ts)
        if big:
            return big, cs[0], "comparative", (f"несколько групп препарата: взята крупнейшая "
                                               f"«{title[big][:50]}» (n={sizes[big]:g}) против контроля")
        return None, None, "ambiguous", ""
    if "C" in roles.values() or cs:
        return None, None, "ambiguous", ""
    pooled = [g["id"] for g in groups if POOLED.search(g.get("title", ""))]
    if len(pooled) == 1:
        return pooled[0], None, "single_arm", f"объединённая группа «{title[pooled[0]][:50]}»"
    if len(ts) > 1:
        big = largest(ts)
        if big:
            return big, None, "single_arm", (f"{len(ts)} когорт без контроля: взята крупнейшая "
                                             f"«{title[big][:50]}» (n={sizes[big]:g}), выбор "
                                             f"до просмотра эффекта")
    if len(groups) == 1 and roles and set(roles.values()) == {"T"}:
        return groups[0]["id"], None, "single_arm", "одна группа в протоколе и в результатах"
    return None, None, "ambiguous", ""


def endpoint(title: str) -> tuple[str, int] | None:
    """Исход из профиля: (название, направление) или None."""
    for name, rx, d in PROFILE["endpoints"]:
        if re.search(rx, title or "", re.I):
            return name, d
    return None


def _proportions(o: dict, gid: str) -> tuple[float | None, str]:
    """Доля пациентов с исходом в группе: число/знаменатель или процент/100."""
    unit = (o.get("unitOfMeasure") or "").lower()
    ptype = (o.get("paramType") or "").upper()
    vals = [m for c in o.get("classes") or [] for cat in c.get("categories") or []
            for m in cat.get("measurements") or [] if m.get("groupId") == gid]
    if len(vals) != 1:
        return None, "несколько или ни одного значения группы"
    v = _num(vals[0].get("value"))
    if v is None:
        return None, f"значение «{vals[0].get('value')}» не число"
    if "percent" in unit or "%" in unit:
        return v / 100, f"{v:g} %"
    if ptype == "COUNT_OF_PARTICIPANTS" or "participant" in unit:
        n = None
        for d in o.get("denoms") or []:
            if (d.get("units") or "").lower().startswith("participant"):
                n = next((_num(x.get("value")) for x in d.get("counts") or []
                          if x.get("groupId") == gid), None)
        if not n:
            return None, "нет знаменателя"
        if not (0 <= v <= n):
            return None, "числитель больше знаменателя"
        return v / n, f"{v:g}/{n:g}"
    return None, f"тип «{ptype or unit}» не доля"


def _order(comment: str, t_title: str, c_title: str) -> int | None:
    """Направление опубликованного контраста по тексту записи: +1 — T против C, −1 — C против T."""
    c, t, k = _norm(comment), _norm(t_title), _norm(c_title)
    if not (t and k and t in c and k in c) or t in k or k in t:
        return None
    return 1 if c.index(t) < c.index(k) else -1


def outcome_effect(o: dict, t: str, c: str) -> dict:
    """b > 0 — преимущество терапии. Порядок методики: опубликованный контраст с явным
    направлением → контраст из групповых долей. Исход должен быть задан в профиле."""
    ep = endpoint(o.get("title", ""))
    if ep is None:
        return {"state": "profile_missing", "note": "исход не задан в профиле"}
    titles = {g["id"]: g.get("title", "") for g in o.get("groups") or []}
    for an in o.get("analyses") or []:
        if set(an.get("groupIds") or []) != {t, c}:
            continue
        ptype = (an.get("paramType") or "").lower()
        val = _num(an.get("paramValue"))
        order = _order(f"{an.get('estimateComment', '')} {an.get('groupDescription', '')}",
                       titles.get(t, ""), titles.get(c, ""))
        if val is None or order is None or "hazard" not in ptype:
            continue                       # без явного направления контраст не используется
        if val <= 0:
            return {"state": "invalid", "note": "HR ≤ 0"}
        hr = val if order == 1 else 1 / val
        ci = (an.get("ciLowerLimit"), an.get("ciUpperLimit"))
        return {"state": "observed", "b": -math.log(hr), "kind": "ratio",
                "value": f"HR {hr:.3g} (ДИ {ci[0]}–{ci[1]}), {ep[0]}",
                "formula": f"b = −ln({hr:.3g})"}
    pt, nt = _proportions(o, t)
    pc, nc = _proportions(o, c)
    if pt is not None and pc is not None:
        d = ep[1]
        return {"state": "derived", "b": d * (pt - pc), "kind": "difference",
                "value": f"{ep[0]}: T {nt} · C {nc}", "formula": f"b = {d:+d}·({pt:.3f} − {pc:.3f})"}
    return {"state": "missing_in_record", "note": "нет контраста с явным направлением и групповых долей"}


def _denoms(o: dict) -> dict[str, float]:
    """Число участников по группам исхода (для выбора крупнейшей когорты)."""
    out = {}
    for d in o.get("denoms") or []:
        if (d.get("units") or "").lower().startswith("participant"):
            for x in d.get("counts") or []:
                v = _num(x.get("value"))
                if v:
                    out[x.get("groupId")] = v
    return out


def _bench_value(rec: dict | None) -> tuple[float | None, str]:
    """Доля из поля эксперта: «0.26», «26», «26 %»."""
    if not rec or str(rec.get("value", "")).strip() == "":
        return None, ""
    s = str(rec["value"]).replace("%", "").replace(",", ".").strip()
    try:
        v = float(s)
    except ValueError:
        return None, ""
    if v > 1:
        v /= 100
    if not 0 <= v <= 1:
        return None, ""
    return v, rec.get("source", "") or "эксперт команды"


def benchmark_for(ep_name: str, context: str, store: dict | None = None) -> tuple[float | None, str]:
    """Внешний контроль для одногруппового исследования: эксперт P.E1.benchmark →
    опубликованная историческая когорта той же популяции → нет."""
    v, src = _bench_value((store or {}).get("P.E1.benchmark"))
    if v is not None:
        return v, src
    for bm in BENCHMARKS:
        if bm["endpoint"] == ep_name and re.search(bm["conditions"], context, re.I) \
                and re.search(bm["setting"], context, re.I):
            return bm["p"], bm["source"]
    return None, ""


def single_arm_effect(o: dict, t: str, context: str, store: dict | None = None) -> dict:
    """E1 одногруппового исследования: доля с исходом против внешнего контроля.
    b = d·(p_T − p_ext), delta_external = 0.15 (порог выше межгруппового 0.10, потому что
    популяции сравниваются не рандомизацией). Без контроля — только верхняя граница."""
    ep = endpoint(o.get("title", ""))
    if ep is None:
        return {"state": "profile_missing", "note": "исход не задан в профиле"}
    pt, nt = _proportions(o, t)
    if pt is None:
        return {"state": "missing_in_record",
                "note": "одна группа и исход не доля (медиана времени): нужен сравнительный контраст"}
    d, delta = ep[1], PROFILE["delta_external"]
    pb, src = benchmark_for(ep[0], context, store)
    if pb is None:
        hi = benefit(d * pt, delta)
        return {"state": "bounded", "lo": 0.0, "hi": hi,
                "value": f"{ep[0]}: T {nt}, контроля нет",
                "note": "одногрупповое: укажите внешний контроль (поле «Внешний контроль E1») — "
                        "до этого известна только верхняя граница"}
    ratio = f", отношение {pt / pb:.1f}" if pb > 0 else ""
    return {"state": "external_control", "b": d * (pt - pb), "kind": "external",
            "value": f"{ep[0]}: T {nt} против внешнего контроля {pb:.0%}{ratio}",
            "formula": f"b = {d:+d}·({pt:.3f} − {pb:.3f})", "bench_source": src,
            "ratio": pt / pb if pb > 0 else None}


def _score_effect(fid: str, eff: dict, src: str) -> dict:
    if eff["state"] in ("observed", "derived", "external_control"):
        delta = PROFILE["delta_external"] if eff["kind"] == "external" else PROFILE["delta"][eff["kind"]]
        note = f"внешний контроль: {eff['bench_source']}" if eff.get("bench_source") else ""
        return factor(fid, eff["state"], benefit(eff["b"], delta), value=eff.get("value", ""),
                      source=src, note=note,
                      formula=eff.get("formula", "") + f"; delta = {delta:.3g}")
    if eff["state"] == "bounded":
        return factor(fid, "bounded", lo=eff["lo"], hi=eff["hi"], value=eff.get("value", ""),
                      source=src, note=eff.get("note", ""))
    return factor(fid, eff["state"], value=eff.get("value", ""), source=src, note=eff.get("note", ""))


def _safety_factor(fid: str, pt, pc, src: str, value: str, prof: dict | None = None,
                   bench: tuple = (None, "")) -> dict:
    p = (prof or profile_for())["factors"][fid]
    thr = f"пороги L_abs {p['L_abs']:.2f}, L_excess {p['L_excess']:.2f}"
    if pt is None:
        return factor(fid, "missing_in_record", source=src)
    if pc is not None:
        return factor(fid, "observed", safety(pt, pc, p["L_abs"], p["L_excess"]), source=src,
                      value=value, formula=f"p_T {pt:.3f}, p_C {pc:.3f}; {thr}")
    if bench[0] is not None:
        return factor(fid, "external_control", safety(pt, bench[0], p["L_abs"], p["L_excess"]),
                      source=src, value=value + f" · внешний контроль {bench[0]:.0%}",
                      formula=f"p_T {pt:.3f}, p_ext {bench[0]:.3f}; {thr}",
                      note=f"внешний контроль: {bench[1]}")
    lo, hi = safety_bounds((pt, pt), (0.0, 1.0), p["L_abs"], p["L_excess"])
    return factor(fid, "bounded", lo=lo, hi=hi, source=src, value=value, formula=thr,
                  note="контроля нет: p_C принят в [0; 1]; внешний контроль сузит диапазон")


def _context(study: dict) -> str:
    """Условия и названия записи — для подбора исторического контроля."""
    cond = _g(study, "protocolSection", "conditionsModule", "conditions", default=[]) or []
    kw = _g(study, "protocolSection", "conditionsModule", "keywords", default=[]) or []
    ident = _g(study, "protocolSection", "identificationModule", default={}) or {}
    return " | ".join(list(cond) + list(kw) + [ident.get("briefTitle", ""),
                                               ident.get("officialTitle", "")])


def evaluate_record(rec: dict, modality: str = "small", store: dict | None = None) -> dict:
    """Все факторы по одной полной записи. Возвращает {nct, design, factors, notes}."""
    prof = profile_for(modality)
    nct = rec.get("nct", "")
    study = rec.get("study")
    if not study:
        return {"nct": nct, "design": "fetch_error",
                "factors": [factor(f, "fetch_error", note=rec.get("error", "")) for f in FACTORS],
                "has_results": False}
    version = _g(study, "protocolSection", "statusModule", "lastUpdatePostDateStruct", "date",
                 default="")
    src = f"{nct}, версия {version}"
    roles = arm_roles(study)
    res = study.get("resultsSection")
    out: dict[str, dict] = {}
    notes: list[str] = []

    if not res:
        for f in FACTORS:
            out.setdefault(f, factor(f, "not_posted", source=src,
                                     note="результаты в реестре не опубликованы"))
        return {"nct": nct, "design": "не опубликованы", "factors": [out[f] for f in FACTORS],
                "has_results": False, "version": version, "notes": notes}

    context = _context(study)
    outcomes = _g(res, "outcomeMeasuresModule", "outcomeMeasures", default=[]) or []
    first = outcomes[0] if outcomes else {}
    kinds = set(roles.values())
    design = ("comparative" if kinds == {"T", "C"} else "single_arm" if kinds == {"T"}
              else resolve_tc(first.get("groups", []), roles, _denoms(first))[2])

    # E1 — первый первичный исход эффективности, заданный в профиле (порядок записи, не величина
    # эффекта). Если все первичные исходы — безопасность/ФК (фаза 1), берётся первый вторичный.
    prim = [o for o in outcomes if (o.get("type") or "").upper() == "PRIMARY"]
    sec = [o for o in outcomes if (o.get("type") or "").upper() == "SECONDARY"]
    o = next((o for o in prim if endpoint(o.get("title", ""))), None)
    e1_note = ""
    if o is None and prim and all(re.search(PROFILE["safety_primary"], x.get("title", ""), re.I)
                                  for x in prim):
        o = next((x for x in sec if endpoint(x.get("title", ""))), None)
        if o is not None:
            e1_note = "первичный исход — безопасность или ФК; E1 по первому вторичному исходу эффективности"
    if not prim:
        out["E1"] = factor("E1", "missing_in_record", source=src, note="нет первичного исхода")
    elif o is None:
        out["E1"] = factor("E1", "profile_missing", source=src,
                           note="исход эффективности не задан в профиле: "
                                + "; ".join(x.get("title", "")[:60] for x in prim[:2]))
    else:
        ot, oc, odesign, why = resolve_tc(o.get("groups"), roles, _denoms(o))
        osrc = f"{src}, «{o.get('title', '')[:80]}»"
        if ot and oc:
            out["E1"] = _score_effect("E1", outcome_effect(o, ot, oc), osrc)
        elif ot:
            out["E1"] = _score_effect("E1", single_arm_effect(o, ot, context, store), osrc)
        else:
            out["E1"] = factor("E1", "ambiguous", source=src,
                               note="группы T и C не сопоставлены по названиям")
        for x in (e1_note, why):
            if x:
                out["E1"]["note"] = (out["E1"]["note"] + "; " if out["E1"]["note"] else "") + x
                notes.append(x)
    # S1 — хотя бы одно серьёзное НЯ (eventGroups)
    ae = res.get("adverseEventsModule") or {}
    eg = ae.get("eventGroups") or []
    sizes = {g["id"]: _num(g.get("seriousNumAtRisk")) or 0 for g in eg}
    et, ec, _, why = resolve_tc(eg, roles, sizes)
    by_id = {g["id"]: g for g in eg}

    def frac(g, key):
        if not g:
            return None, ""
        x, n = _num(g.get(f"{key}NumAffected")), _num(g.get(f"{key}NumAtRisk"))
        if x is None or not n or x > n:
            return None, ""
        return x / n, f"{x:g}/{n:g}"
    if et:
        pt, vt = frac(by_id.get(et), "serious")
        pc, vc = frac(by_id.get(ec), "serious") if ec else (None, "")
        bench = _bench_value((store or {}).get("P.S1.benchmark")) if not ec else (None, "")
        out["S1"] = _safety_factor("S1", pt, pc, src + ", adverseEventsModule",
                                   f"T {vt}" + (f" · C {vc}" if vc else ""), prof, bench)
        if why:
            out["S1"]["note"] = (out["S1"]["note"] + "; " if out["S1"]["note"] else "") + why
    else:
        out["S1"] = factor("S1", "ambiguous" if eg else "missing_in_record", source=src,
                           note="группы НЯ не сопоставлены с T и C" if eg else "нет модуля НЯ")

    for fid, reason in prof["na"].items():          # неприменимо для модальности
        if fid not in out:
            out[fid] = factor(fid, "not_applicable", source=prof["label"], note=reason)
    for fid in FACTORS:                 # остальные факторы из записи не извлекаются
        out.setdefault(fid, factor(fid, "expert_only", source=src,
                                   note="ставит эксперт по формуле методики на числах публикации"))
    return {"nct": nct, "design": {"comparative": "сравнительное", "single_arm": "одногрупповое",
                                   "ambiguous": "группы не сопоставлены"}[design],
            "factors": [out[f] for f in FACTORS], "has_results": True, "version": version,
            "notes": notes}


# ------------------------------------------------------------------ молекула
def key_record(records: list[dict]) -> dict | None:
    """Исследование для расчёта выбирается до просмотра эффектов: с опубликованными
    результатами, сравнительное, старшая фаза, больше участников."""
    def rank(r):
        st = r.get("study") or {}
        design = _g(st, "protocolSection", "designModule", default={}) or {}
        ph = max((int(c) for c in "".join(design.get("phases") or []) if c.isdigit()), default=0)
        rnd = _g(design, "designInfo", "allocation") == "RANDOMIZED"
        n = _g(design, "enrollmentInfo", "count") or 0
        return (bool(st.get("resultsSection")), rnd, ph, n, r.get("nct", ""))
    ok = [r for r in records if r.get("study")]
    return max(ok, key=rank) if ok else None


def _expert(fid: str, rec: dict | None) -> dict | None:
    if not rec or str(rec.get("value", "")).strip() == "":
        return None
    v = str(rec["value"]).strip().replace(",", ".").replace("–", "-")
    src = rec.get("source", "") or "эксперт команды"
    try:
        if v.lower() in ("na", "неприменимо"):
            return factor(fid, "not_applicable", source=src, note=rec.get("note", ""))
        if "-" in v.strip("-"):
            a, b = (float(x) for x in v.split("-", 1))
            return factor(fid, "expert", lo=min(a, b), hi=max(a, b), source=src, note=rec.get("note", ""))
        return factor(fid, "expert", float(v), source=src, note=rec.get("note", ""))
    except ValueError:
        return None


def evaluate_molecule(records: list[dict], store: dict | None = None,
                      blocked: bool = False, modality: str | None = None) -> dict:
    """P молекулы: реестр → эксперт → пропуск. records — полные записи (load_full/fetch_full).
    modality — класс терапии (small / biologic / cell); решение эксперта P.modality важнее."""
    store = store or {}
    mod = MODALITY_RU.get(str((store.get("P.modality") or {}).get("value", "")).strip().lower()) \
        or modality or "small"
    prof = profile_for(mod)
    key = key_record(records)
    per_study = [evaluate_record(r, mod, store) for r in records]
    reg = next((s for s in per_study if key and s["nct"] == key.get("nct")), None)
    factors = []
    for i, fid in enumerate(FACTORS):
        if reg:
            f = reg["factors"][i]
        elif fid in prof["na"]:
            f = factor(fid, "not_applicable", source=prof["label"], note=prof["na"][fid])
        else:
            f = factor(fid, "not_posted", note="полные записи не загружены")
        if f["score"] is None:
            ex = _expert(fid, store.get(f"P.{fid}"))
            if ex is not None:
                ex["note"] = (ex["note"] + "; " if ex["note"] else "") + \
                    f"в реестре: {STATE_RU.get(f['state'], f['state'])}"
                f = ex
        factors.append(f)
    agg = aggregate(factors, blocked=blocked)
    pooling = len([s for s in per_study if s.get("has_results")]) > 1
    return {"factors": factors, **agg, "key_nct": key.get("nct") if key else None,
            "per_study": per_study, "pooling": "pooling_unavailable" if pooling else "",
            "profile": PROFILE["version"], "gaps": gap_influence(factors),
            "modality": prof["modality"], "modality_label": prof["label"],
            "modality_why": prof["why"],
            "thresholds": {fid: (prof["factors"][fid]["L_abs"], prof["factors"][fid]["L_excess"])
                           for fid in ("S1", "S2", "S3", "S4")},
            "from_registry": [f["id"] for f in factors if f["state"] in DIRECT | {"bounded"}],
            "from_external": [f["id"] for f in factors if f["state"] == "external_control"],
            "from_expert": [f["id"] for f in factors if f["state"] == "expert"]}
