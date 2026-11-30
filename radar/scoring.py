"""Блок 8. Скоринг по стобалльной шкале, четыре трека.

Каждая молекула получает балл по каждому применимому треку; в выпуск идёт максимальный
вместе с названием трека. Баллы треков не смешиваются: для дженерика истекающий патент —
достоинство, для лицензии — недостаток.

После трека: + бонус за область заказчика (основная / смежная), − штрафы
(отзыв, остановка, приостановка исследования; отказ регулятора; провал первичной точки).

У каждого критерия хранится: баллы, максимум, пояснение, статус —
«данные» (из источника), «оценка» (допущение), «нет данных» (явный пробел, 0 баллов),
«перераспределён» (нет структуры: вес критерия делится между остальными).
"""
from __future__ import annotations

from datetime import date

from . import chem as chem_mod
from .manual import yes
from .patents import entry_year
from . import places
from .profile import (DEFAULT_PENALTIES, DEVELOPER_GEO_POINTS, HIGH_ACTIVITY_AREAS,
                      area_bonus, detect_areas)

TRACKS = {
    "generic": "Дженерик",
    "license": "Лицензия",
    "substance": "Субстанция",
    "cell": "Клеточный",
}


def C(name, points, max_points, detail, status="данные"):
    return {"criterion": name, "points": round(float(points), 1), "max": max_points,
            "detail": detail, "status": status}


def _m(manual: dict, field: str) -> str:
    return str(manual.get(field, {}).get("value", "")).strip()


def _kind(manual: dict, field: str) -> str:
    return manual.get(field, {}).get("kind") or "данные"


# ---------------------------------------------------------------- общие критерии
def clinical_points(mol: dict, max_points: int = 25) -> dict:
    parts, pts = [], 0
    if mol["approved_in"]:
        pts += 14; parts.append(f"одобрен ({', '.join(mol['approved_in'])})")
    elif mol["max_phase"] >= 3:
        pts += 12; parts.append("фаза III")
    elif mol["max_phase"] == 2:
        pts += 8; parts.append("фаза II")
    elif mol["max_phase"] == 1:
        pts += 3; parts.append("фаза I")
    if mol["randomized"]:
        pts += 5; parts.append("рандомизированное")
    n = mol["max_enrollment"]
    if n:
        add = 5 if n >= 300 else 3 if n >= 100 else 1
        pts += add; parts.append(f"n={n}")
    if mol["has_results"]:
        pts += 3; parts.append("есть результаты")
    status = "данные" if parts else "нет данных"
    return C("Клинические данные", min(pts, max_points), max_points,
             ", ".join(parts) or "нет сведений о фазе", status)


def _approved(mol: dict, manual: dict) -> list[str]:
    extra = [c.strip() for c in _m(manual, "approved_in").split(",") if c.strip()]
    return sorted(set(mol["approved_in"]) | set(extra))


def _developer_country(mol: dict, manual: dict) -> tuple[str, str]:
    """Страна разработчика: ручные данные → спонсор-компания → место исследования спонсора
    → реестры (подробно — radar/places.py)."""
    d = places.resolve_developer(mol, manual)
    return d["country"], d["kind"]


# ---------------------------------------------------------------- треки
def track_generic(mol, ctx) -> list[dict]:
    manual, grls, desc, areas = ctx["manual"], ctx["grls"], ctx["chem"], ctx["areas"]
    out = []
    ey = ctx["entry"]
    if ey["year"] is None:
        out.append(C("Патентный горизонт", 0, 30, ey["basis"], "нет данных"))
    else:
        yrs = ey["year"] - ctx["today"].year
        pts = 30 if yrs <= 5 else 20 if yrs <= 8 else 8 if yrs <= 12 else 0
        out.append(C("Патентный горизонт", pts, 30, f"вход ~{ey['year']} ({yrs} лет): "
                     f"{ey['basis']}", "оценка" if ey["kind"] == "оценка" else "данные"))
    market = _m(manual, "market_rub_year")
    if market:
        rub = float(market)
        pts = 25 if rub >= 1e9 else 18 if rub >= 3e8 else 12 if rub >= 1e8 else 6 if rub >= 3e7 else 2
        out.append(C("Объём рынка РФ", pts, 25, f"{rub / 1e6:,.0f} млн ₽/год".replace(",", " "),
                     _kind(manual, "market_rub_year")))
    else:
        out.append(C("Объём рынка РФ", 0, 25, "нет данных закупок (Курсор/ЕИС)", "нет данных"))
    if desc is None:
        out.append(C("Технологичность", 0, 20, "структура не найдена — вес отдан остальным критериям",
                     "перераспределён"))
    else:
        pts, parts = 0, []
        if desc["oral_small_molecule"]:
            pts += 10; parts.append("кандидат в таблетку")
        sp, sd = chem_mod.synthesis_points(desc, 6)
        pts += sp; parts.append(sd)
        if set(areas) & HIGH_ACTIVITY_AREAS:
            pts += 4; parts.append("высокоактивная (лицензия есть)")
        out.append(C("Технологичность", pts, 20, "; ".join(parts)))
    approved = _approved(mol, manual)
    if approved:
        out.append(C("Клиническая зрелость", 15, 15, f"одобрен: {', '.join(approved)}"))
    else:
        pts = {3: 10, 2: 5, 1: 2}.get(mol["max_phase"], 0)
        out.append(C("Клиническая зрелость", pts, 15, f"макс. фаза {mol['max_phase'] or '—'}",
                     "данные" if mol["max_phase"] else "нет данных"))
    if grls["in_russia"] is None:
        out.append(C("Свободная ниша", 0, 10, "нет выгрузки ГРЛС", "нет данных"))
    else:
        a = grls["analogs"] or 0
        pts = 10 if a == 0 else 6 if a <= 2 else 3 if a <= 5 else 0
        out.append(C("Свободная ниша", pts, 10, f"аналогов в ГРЛС: {a}"))
    return out


def track_license(mol, ctx) -> list[dict]:
    manual, grls = ctx["manual"], ctx["grls"]
    out = []
    partner = yes(_m(manual, "ru_partner"))
    if grls["in_russia"]:
        out.append(C("Доступность прав РФ/ЕАЭС", 0, 30, "уже зарегистрирован в РФ"))
    elif partner:
        out.append(C("Доступность прав РФ/ЕАЭС", 0, 30, "права отданы партнёру",
                     _kind(manual, "ru_partner")))
    elif partner is False:
        out.append(C("Доступность прав РФ/ЕАЭС", 30, 30, "нет регистрации и партнёра в РФ",
                     _kind(manual, "ru_partner")))
    elif grls["in_russia"] is False:
        out.append(C("Доступность прав РФ/ЕАЭС", 20, 30,
                     "нет регистрации в РФ; партнёр не проверен", "оценка"))
    else:
        out.append(C("Доступность прав РФ/ЕАЭС", 0, 30, "нет выгрузки ГРЛС", "нет данных"))
    if mol.get("academic_only") and out[0]["points"] > 10:
        out[0].update(points=10, status="оценка",
                      detail=out[0]["detail"] + "; разработчик — клиника или университет: "
                                                "готового продукта для лицензии может не быть")
    out.append(clinical_points(mol, 25))
    alt = _m(manual, "rf_alternatives")
    if alt:
        a = int(float(alt))
        out.append(C("Незанятая ниша в РФ", 20 if a == 0 else 10 if a <= 2 else 0, 20,
                     f"альтернатив для когорты: {a}", _kind(manual, "rf_alternatives")))
    elif grls["in_russia"] is False:
        out.append(C("Незанятая ниша в РФ", 10, 20, "МНН нет в ГРЛС; когорта не проверена",
                     "оценка"))
    else:
        out.append(C("Незанятая ниша в РФ", 0, 20, "альтернативы не проверены", "нет данных"))
    dev = places.resolve_developer(mol, manual)
    country, kind = dev["country"], dev["kind"]
    where = ", ".join(x for x in (dev["company"], dev["city"]) if x)
    out.append(C("География разработчика", DEVELOPER_GEO_POINTS.get(country, 3 if country else 0),
                 15, (f"{country}: {where} ({dev['basis']})" if where else
                      f"{country} ({dev['basis']})") if country else "страна не определена", kind))
    if mol["is_biologic"]:
        out.append(C("Технологичность трансфера", 3, 10, "биопрепарат — нужна другая площадка",
                     "оценка"))
    elif ctx["chem"] is not None:
        ok = ctx["chem"]["oral_small_molecule"]
        out.append(C("Технологичность трансфера", 10 if ok else 4, 10,
                     "таблетка на существующей линии" if ok else "не таблетка"))
    else:
        out.append(C("Технологичность трансфера", 7, 10, "малая молекула (по типу записи)",
                     "оценка"))
    return out


def track_substance(mol, ctx) -> list[dict]:
    manual, grls, desc, areas = ctx["manual"], ctx["grls"], ctx["chem"], ctx["areas"]
    out = []
    if desc is None:
        out.append(C("Синтезируемость", 0, 30, "структура не найдена — вес отдан остальным критериям",
                     "перераспределён"))
    else:
        pts, d = chem_mod.synthesis_points(desc, 30)
        out.append(C("Синтезируемость", pts, 30, d))
    n = _m(manual, "api_manufacturers_rf")
    n = int(float(n)) if n else (grls["analogs"] if grls["in_russia"] is not None else None)
    if n is None:
        out.append(C("Спрос на субстанцию", 0, 25, "нет выгрузки ГРЛС", "нет данных"))
    else:
        pts = 25 if n >= 5 else 18 if n >= 3 else 10 if n >= 1 else 0
        out.append(C("Спрос на субстанцию", pts, 25, f"производителей готовой формы в РФ: {n}"))
    hi = set(areas) & HIGH_ACTIVITY_AREAS
    out.append(C("Высокая активность", 20 if hi else 0, 20,
                 f"{', '.join(sorted(hi))}: лицензия на высокоактивные АФС есть" if hi
                 else "не высокоактивная", "оценка"))
    imp = yes(_m(manual, "import_single_country"))
    out.append(C("Зависимость от импорта", 15 if imp else 0, 15,
                 "ввоз из одной страны" if imp else "не проверено" if imp is None else "нет",
                 "нет данных" if imp is None else _kind(manual, "import_single_country")))
    ptype = _m(manual, "patent_type").lower()
    out.append(C("Патент на способ", 10 if ptype == "способ" else 0, 10,
                 f"тип патента: {ptype}" if ptype else "тип патента не указан",
                 "нет данных" if not ptype else _kind(manual, "patent_type")))
    return out


def track_cell(mol, ctx) -> list[dict]:
    manual, grls = ctx["manual"], ctx["grls"]
    names = " ".join(mol["synonyms"]).lower()
    car_t = any(k in names for k in ("car-t", "car t", "cart", "chimeric antigen"))
    out = [C("Близость к CAR-T", 30 if car_t else 15, 30,
             "CAR-T, та же платформа" if car_t else "другая клеточная технология")]
    out.append(clinical_points(mol, 25))
    alt = _m(manual, "rf_alternatives")
    if alt:
        a = int(float(alt))
        out.append(C("Потребность в РФ", 20 if a == 0 else 8 if a <= 2 else 0, 20,
                     f"альтернатив: {a}", _kind(manual, "rf_alternatives")))
    else:
        out.append(C("Потребность в РФ", 10 if grls["in_russia"] is False else 0, 20,
                     "альтернативы не проверены", "оценка" if grls["in_russia"] is False
                     else "нет данных"))
    t = yes(_m(manual, "transfer_open"))
    country, _ = _developer_country(mol, manual)
    if t is None and mol.get("academic_only"):
        out.append(C("Доступность трансфера", 3, 15,
                     "академическое исследование больницы: продукта для передачи нет", "оценка"))
    elif t is not None:
        out.append(C("Доступность трансфера", 15 if t else 0, 15,
                     "открыт к трансферу" if t else "закрыт", _kind(manual, "transfer_open")))
    else:
        out.append(C("Доступность трансфера", 12 if country == "Китай" else 5, 15,
                     "Китай — действующий канал (Cygenta)" if country == "Китай"
                     else "не проверено", "оценка"))
    r = yes(_m(manual, "reg_path_clear"))
    out.append(C("Регуляторная выполнимость", 10 if r else 0 if r is False else 5, 10,
                 "путь понятен" if r else "неясен" if r is False else "не проверено",
                 "оценка" if r is None else _kind(manual, "reg_path_clear")))
    return out


# Откуда берётся значение критерия и чем заполнить пробел.
CRITERION_INFO = {
    "Патентный горизонт": ("Роспатент/ЕАПВ (ручные данные) или FDA Orange Book",
                           "Впишите год окончания патента РФ/ЕАЭС и его тип "
                           "(patent_ru_expiry_year, patent_type) или загрузите Orange Book"),
    "Объём рынка РФ": ("госзакупки ЕИС или «Курсор» (ручные данные)",
                       "Сложите контракты по МНН в ЕИС за 12 месяцев (market_rub_year)"),
    "Технологичность": ("структура из ChEMBL/PubChem или ручной SMILES",
                        "Нажмите «Дополнить из ChEMBL и PubChem» или впишите smiles"),
    "Клиническая зрелость": ("ClinicalTrials.gov, ICTRP, Drugs@FDA",
                             "Одобрения в Японии и Китае впишите в approved_in"),
    "Свободная ниша": ("ГРЛС", "Загрузите выгрузку ГРЛС слева"),
    "Доступность прав РФ/ЕАЭС": ("ГРЛС + сведения о партнёрах",
                                 "Загрузите ГРЛС; партнёра в РФ впишите в ru_partner"),
    "Клинические данные": ("ClinicalTrials.gov, ICTRP, Drugs@FDA",
                           "Загрузите выгрузку ICTRP или расширьте период"),
    "Незанятая ниша в РФ": ("клинические рекомендации Минздрава + ГРЛС",
                            "Посчитайте альтернативы для когорты (rf_alternatives)"),
    "География разработчика": ("спонсор исследования (справочник компаний), место "
                               "исследования спонсора, реестры или ручные данные",
                               "Впишите developer_company и developer_city (или developer_country)"),
    "Технологичность трансфера": ("тип молекулы (ChEMBL) и структура", ""),
    "Синтезируемость": ("структура из ChEMBL/PubChem или ручной SMILES",
                        "Нажмите «Дополнить из ChEMBL и PubChem» или впишите smiles"),
    "Спрос на субстанцию": ("ГРЛС: держатели РУ на готовую форму",
                            "Загрузите ГРЛС или впишите api_manufacturers_rf"),
    "Высокая активность": ("область по показаниям (реестры, ChEMBL)", ""),
    "Зависимость от импорта": ("ГРЛС (производитель АФС), таможенная статистика",
                               "Впишите import_single_country: да / нет"),
    "Патент на способ": ("Роспатент (ручные данные)", "Впишите тип патента (patent_type)"),
    "Близость к CAR-T": ("название и тип продукта", ""),
    "Потребность в РФ": ("клинические рекомендации + ГРЛС", "Впишите rf_alternatives"),
    "Доступность трансфера": ("переговоры, пресс-релизы разработчика",
                              "Впишите transfer_open: да / нет"),
    "Регуляторная выполнимость": ("требования Минздрава к клеточным продуктам",
                                  "Впишите reg_path_clear: да / нет"),
}


def annotate(c: dict) -> dict:
    source, hint = CRITERION_INFO.get(c["criterion"], ("", ""))
    c["source"] = source
    c["hint"] = hint if c["status"] in ("нет данных", "перераспределён", "оценка") else ""
    return c


TRACK_FUNCS = {"generic": track_generic, "license": track_license,
               "substance": track_substance, "cell": track_cell}


def applicable_tracks(mol: dict) -> list[str]:
    if mol["is_cell"]:
        return ["cell"]
    if mol["is_biologic"]:
        return ["generic", "license"]       # биоаналог или лицензия; синтез АФС неприменим
    return ["generic", "license", "substance"]


def track_score(criteria: list[dict]) -> tuple[float, float]:
    """Балл трека 0–100 с перераспределением весов «перераспределённых» критериев.
    Возвращает (балл, полнота данных в %)."""
    active = [c for c in criteria if c["status"] != "перераспределён"]
    active_max = sum(c["max"] for c in active) or 1
    score = sum(c["points"] for c in active) * 100 / active_max
    with_data = sum(c["max"] for c in criteria if c["status"] in ("данные", "наблюдение"))
    estimated = sum(c["max"] for c in criteria if c["status"] == "оценка")
    completeness = (with_data + 0.5 * estimated) * 100 / sum(c["max"] for c in criteria)
    return round(score, 1), round(completeness)


def penalties(mol: dict, manual: dict, p: dict) -> list[tuple[str, int]]:
    out = []
    kinds = {n[0] for n in mol["negatives"]}
    labels = {"withdrawn": "отзыв исследования", "stopped": "остановка исследования",
              "suspended": "приостановка исследования"}
    for k in ("withdrawn", "stopped", "suspended"):    # каждый вид — один раз
        if k in kinds:
            ids = sorted({n[1] for n in mol["negatives"] if n[0] == k})
            out.append((f"{labels[k]} ({', '.join(ids[:3])})", p[k]))
    if "refusal" in kinds or yes(_m(manual, "regulator_refusal")):
        out.append(("отказ регулятора / отзыв заявки", p["refusal"]))
    if yes(_m(manual, "primary_endpoint_failed")):
        out.append(("провал первичной конечной точки", p["primary_failed"]))
    return out


def score_molecule(mol: dict, *, grls: dict, manual: dict, orange: dict | None = None,
                   bonus: dict | None = None, penalty: dict | None = None,
                   today: date | None = None, auto: dict | None = None) -> dict:
    today = today or date.today()
    auto = auto or {}
    areas = detect_areas(mol["conditions"] + auto.get("indications", []))
    # структура: ручной SMILES -> SMILES из базы через RDKit -> готовые свойства PubChem/ChEMBL
    desc = (chem_mod.describe(_m(manual, "smiles")) or chem_mod.describe(auto.get("smiles"))
            or chem_mod.describe_from_record(auto))
    ctx = {"manual": manual, "grls": grls, "chem": desc, "areas": areas, "today": today,
           "entry": entry_year(manual, orange, mol["synonyms"], today)}
    tracks = {}
    for t in applicable_tracks(mol):
        crit = [annotate(c) for c in TRACK_FUNCS[t](mol, ctx)]
        s, compl = track_score(crit)
        tracks[t] = {"score": s, "completeness": compl, "criteria": crit}
    best = max(tracks, key=lambda t: (tracks[t]["score"], -list(TRACKS).index(t)))
    b_pts, b_note = area_bonus(areas, bonus)
    pens = penalties(mol, manual, {**DEFAULT_PENALTIES, **(penalty or {})})
    final = max(0.0, min(100.0, tracks[best]["score"] + b_pts - sum(p for _, p in pens)))
    why = [f"{TRACKS[best]} {tracks[best]['score']:g}"]
    if b_pts:
        why.append(f"+{b_pts} {b_note}")
    why += [f"−{p} {n}" for n, p in pens]
    return {
        "score": round(final, 1), "best_track": best, "best_track_name": TRACKS[best],
        "track_scores": {TRACKS[t]: v["score"] for t, v in tracks.items()},
        "tracks": tracks, "areas": areas, "bonus": b_pts, "bonus_note": b_note,
        "penalties": pens, "why": " · ".join(why), "chem": desc, "entry": ctx["entry"],
        "developer": places.resolve_developer(mol, manual),
        "developer_country": _developer_country(mol, manual)[0],
        "developer_kind": _developer_country(mol, manual)[1],
        "completeness": tracks[best]["completeness"],
    }


def compare_snapshots(old: list[dict], new: list[dict]) -> list[dict]:
    """Что изменилось между срезами: новые молекулы, рост и падение приоритета с причиной."""
    o = {m["display"]: m for m in old}
    n = {m["display"]: m for m in new}
    out = []
    for name in sorted(set(o) | set(n)):
        a, b = o.get(name), n.get(name)
        if a is None:
            out.append({"molecule": name, "status": "новая молекула", "old": None,
                        "new": b["score"], "change": b["score"], "reason": b["why"]})
        elif b is None:
            out.append({"molecule": name, "status": "выпала из среза", "old": a["score"],
                        "new": None, "change": -a["score"], "reason": ""})
        elif b["score"] != a["score"]:
            new_events = sorted(set(b["events"]) - set(a["events"]))
            out.append({"molecule": name,
                        "status": "приоритет вырос" if b["score"] > a["score"]
                        else "приоритет снизился", "old": a["score"], "new": b["score"],
                        "change": round(b["score"] - a["score"], 1),
                        "reason": "; ".join(new_events) or b["why"]})
    return sorted(out, key=lambda r: (-abs(r["change"]), r["molecule"]))
