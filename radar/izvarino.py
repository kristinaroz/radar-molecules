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
        ("объективный ответ", r"\b(objective|overall) response rate\b", 1),
        ("полная ремиссия или полный ответ", r"\bcomplete (remission|response)\b", 1),
        ("устойчивая кастрация (контрольный пример HERO)", r"\bsustained castration\b", 1),
    ],
}
FACTORS = list(PROFILE["factors"])
TOTAL_WEIGHT = sum(f["weight"] for f in PROFILE["factors"].values())      # 66
MIN_COVERAGE = 70.0

STATE_RU = {"observed": "из реестра", "derived": "вычислено по реестру",
            "bounded": "границы по реестру", "identified_from_bounds": "определено по границам",
            "expert": "эксперт", "missing_in_record": "нет в записи", "not_posted": "результатов нет",
            "ambiguous": "неоднозначно", "invalid": "ошибка данных",
            "not_applicable": "неприменимо", "profile_missing": "нет порога профиля",
            "fetch_error": "запись не загружена", "expert_only": "вводит эксперт"}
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


def _score_effect(fid: str, eff: dict, src: str) -> dict:
    if eff["state"] in ("observed", "derived"):
        delta = PROFILE["delta"][eff["kind"]]
        return factor(fid, eff["state"], benefit(eff["b"], delta), value=eff.get("value", ""),
                      source=src, formula=eff.get("formula", "") + f"; delta = {delta:.3g}")
    return factor(fid, eff["state"], value=eff.get("value", ""), source=src, note=eff.get("note", ""))


def _safety_factor(fid: str, pt, pc, src: str, value: str) -> dict:
    p = PROFILE["factors"][fid]
    if pt is None:
        return factor(fid, "missing_in_record", source=src)
    if pc is not None:
        return factor(fid, "observed", safety(pt, pc, p["L_abs"], p["L_excess"]), source=src,
                      value=value, formula=f"p_T {pt:.3f}, p_C {pc:.3f}")
    lo, hi = safety_bounds((pt, pt), (0.0, 1.0), p["L_abs"], p["L_excess"])
    return factor(fid, "bounded", lo=lo, hi=hi, source=src, value=value,
                  note="контроля нет: p_C принят в [0; 1]")


def evaluate_record(rec: dict) -> dict:
    """Все факторы по одной полной записи. Возвращает {nct, design, factors, notes}."""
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

    if not res:
        for f in FACTORS:
            out.setdefault(f, factor(f, "not_posted", source=src,
                                     note="результаты в реестре не опубликованы"))
        return {"nct": nct, "design": "не опубликованы", "factors": [out[f] for f in FACTORS],
                "has_results": False, "version": version}

    outcomes = _g(res, "outcomeMeasuresModule", "outcomeMeasures", default=[]) or []
    first = outcomes[0].get("groups", []) if outcomes else []
    t, c, design = _pick_tc(map_groups(first, roles))

    def tc_for(groups):
        return _pick_tc(map_groups(groups, roles))[:2]

    # E1 — первый первичный исход, заданный в профиле (порядок записи, не величина эффекта)
    prim = [o for o in outcomes if (o.get("type") or "").upper() == "PRIMARY"]
    o = next((o for o in prim if endpoint(o.get("title", ""))), None)
    if not prim:
        out["E1"] = factor("E1", "missing_in_record", source=src, note="нет первичного исхода")
    elif o is None:
        out["E1"] = factor("E1", "profile_missing", source=src,
                           note="первичный исход не задан в профиле: "
                                + "; ".join(x.get("title", "")[:60] for x in prim[:2]))
    else:
        ot, oc = tc_for(o.get("groups"))
        if ot and oc:
            out["E1"] = _score_effect("E1", outcome_effect(o, ot, oc),
                                      f"{src}, «{o.get('title', '')[:80]}»")
        else:
            out["E1"] = factor("E1", "missing_in_record" if ot else "ambiguous", source=src,
                               note="одна группа: сравнительная польза неизвестна" if ot
                               else "группы T и C не сопоставлены по названиям")
    # S1 — хотя бы одно серьёзное НЯ (eventGroups)
    ae = res.get("adverseEventsModule") or {}
    eg = ae.get("eventGroups") or []
    et, ec = tc_for(eg)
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
        out["S1"] = _safety_factor("S1", pt, pc, src + ", adverseEventsModule",
                                   f"T {vt}" + (f" · C {vc}" if vc else ""))
    else:
        out["S1"] = factor("S1", "ambiguous" if eg else "missing_in_record", source=src,
                           note="группы НЯ не сопоставлены с T и C" if eg else "нет модуля НЯ")

    for fid in FACTORS:                 # остальные факторы из записи не извлекаются
        out.setdefault(fid, factor(fid, "expert_only", source=src,
                                   note="ставит эксперт по формуле методики на числах публикации"))
    return {"nct": nct, "design": {"comparative": "сравнительное", "single_arm": "одногрупповое",
                                   "ambiguous": "группы не сопоставлены"}[design],
            "factors": [out[f] for f in FACTORS], "has_results": True, "version": version}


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
                      blocked: bool = False) -> dict:
    """P молекулы: реестр → эксперт → пропуск. records — полные записи (load_full/fetch_full)."""
    store = store or {}
    key = key_record(records)
    per_study = [evaluate_record(r) for r in records]
    reg = next((s for s in per_study if key and s["nct"] == key.get("nct")), None)
    factors = []
    for i, fid in enumerate(FACTORS):
        f = reg["factors"][i] if reg else factor(fid, "not_posted", note="полные записи не загружены")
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
            "from_registry": [f["id"] for f in factors if f["state"] in DIRECT | {"bounded"}],
            "from_expert": [f["id"] for f in factors if f["state"] == "expert"]}
