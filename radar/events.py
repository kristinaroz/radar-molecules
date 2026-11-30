"""Единая запись события. Любой источник приводится к этой структуре,
поэтому склейка и скоринг не знают, откуда пришла запись (спецификация, блок 1)."""
from __future__ import annotations

import re
from datetime import date

# Поля записи события. Значения по умолчанию подставляются в make_event.
EVENT_FIELDS = {
    "source_registry": "",   # ClinicalTrials.gov / jRCT / JPRN / ChiCTR / CDE / Drugs@FDA
    "source_id": "",         # NCT..., jRCT..., ChiCTR..., NDA...
    "secondary_ids": [],     # номера того же исследования в других реестрах
    "molecule_raw": "",      # название продукта (извлечено из текста вмешательства)
    "intervention_text": "", # исходный текст вмешательства, как в источнике
    "descriptive": False,    # описательное название («CD19 CAR-T»), а не конкретный продукт
    "synonyms": [],          # другие названия из той же записи
    "intervention_type": "", # DRUG / BIOLOGICAL / GENETIC / CELL / ...
    "design_model": "",      # SINGLE_GROUP / PARALLEL / CROSSOVER … — для выбора RoB 2 / ROBINS-I
    "masking": "",           # NONE / SINGLE / DOUBLE / TRIPLE / QUADRUPLE — ослепление
    "primary_outcome": "",   # первичная конечная точка из реестра (O в PICO)
    "sponsor_site": None,    # место исследования = сам спонсор: {city, country, lat, lon, facility}
    "event_type": "",        # код события, см. EVENT_TYPES
    "event_label": "",       # подпись для людей
    "negative": False,       # отрицательное событие (понижает приоритет, запись не удаляется)
    "event_date": None,      # когда произошло
    "published_date": None,  # когда появилось в реестре
    "loaded_at": "",         # когда мы скачали
    "phase": "",             # 1, 2, 3, 1/2, 2/3 — совмещённые фазы сохраняются как есть
    "condition": [],
    "sponsor": "",
    "sponsor_class": "",
    "countries": [],
    "status": "",
    "why_stopped": "",
    "randomized": None,
    "enrollment": None,
    "has_results": False,
    "title": "",
    "url": "",
}

EVENT_TYPES = {
    "new_trial": "Новый протокол / новое исследование",
    "start": "Начало набора",
    "results": "Результаты",
    "update": "Обновление записи",
    "submission": "Регистрация: подача или принятие заявки",
    "approval": "Регистрация: одобрение",
    "new_indication": "Регистрация: новое показание",
    "refusal": "Регистрация: отказ или отзыв",
    "stopped": "Остановка исследования",
    "suspended": "Приостановка исследования",
    "withdrawn": "Отзыв исследования",
}
NEGATIVE_TYPES = {"stopped", "suspended", "withdrawn", "refusal"}

COUNTRY_ALIASES = {
    "united states": "США", "usa": "США", "us": "США", "united states of america": "США",
    "japan": "Япония", "china": "Китай", "people's republic of china": "Китай",
    "chinese": "Китай", "russia": "Россия", "russian federation": "Россия",
}
TARGET_COUNTRIES = ("США", "Япония", "Китай")


def make_event(**kw) -> dict:
    ev = {k: (list(v) if isinstance(v, list) else v) for k, v in EVENT_FIELDS.items()}
    unknown = set(kw) - set(EVENT_FIELDS)
    if unknown:
        raise KeyError(f"Неизвестные поля события: {sorted(unknown)}")
    ev.update(kw)
    # 'Pembrolizumab (MK-3475)': содержимое скобок — тоже название той же молекулы
    inner = [x.strip() for x in re.findall(r"\(([^()]{3,40})\)", ev["molecule_raw"])]
    ev["synonyms"] = list(dict.fromkeys(list(ev["synonyms"]) + inner))
    ev["event_label"] = ev["event_label"] or EVENT_TYPES.get(ev["event_type"], ev["event_type"])
    ev["negative"] = ev["negative"] or ev["event_type"] in NEGATIVE_TYPES
    ev["countries"] = sorted({normalize_country(c) for c in ev["countries"] if c})
    return ev


def normalize_country(name: str) -> str:
    return COUNTRY_ALIASES.get(name.strip().lower(), name.strip())


def normalize_phase(raw) -> str:
    """'PHASE1, PHASE2' / 'Phase 2/3' / 'II' / 'Phase I/II' -> '1/2', '2/3', '2'."""
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple)):
        raw = "/".join(str(p) for p in raw)
    s = str(raw).upper()
    if "APPLIC" in s or "N/A" in s:
        return ""
    s = s.replace("_", " ").replace("PHASE", " ")
    roman = {"I": 1, "II": 2, "III": 3, "IV": 4}
    tokens = re.findall(r"\b(IV|III|II|I|[1-4])\b", s)
    nums = sorted({roman.get(t) or int(t) for t in tokens})
    return "/".join(str(n) for n in nums)


def max_phase(phase: str) -> int:
    nums = [int(n) for n in re.findall(r"\d", phase or "")]
    return max(nums) if nums else 0


def parse_date(value) -> date | None:
    """Понимает YYYY-MM-DD, YYYY-MM, YYYYMMDD, YYYY/MM/DD, DD/MM/YYYY."""
    if not value:
        return None
    s = str(value).strip()[:10]
    for fmt in (r"(\d{4})-(\d{2})-(\d{2})", r"(\d{4})/(\d{2})/(\d{2})", r"(\d{4})(\d{2})(\d{2})"):
        m = re.fullmatch(fmt, s)
        if m:
            y, mo, d = map(int, m.groups())
            return date(y, mo, d)
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        d, mo, y = map(int, m.groups())
        return date(y, mo, d)
    m = re.fullmatch(r"(\d{4})-(\d{2})", s[:7])
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    return None


def in_period(value, start: date, end: date) -> bool:
    d = parse_date(value)
    return d is not None and start <= d <= end


def iso(value) -> str | None:
    d = parse_date(value)
    return d.isoformat() if d else None
