"""Япония и Китай: выгрузка WHO ICTRP (trialsearch.who.int).

У jRCT, JPRN, ChiCTR и CDE нет удобного API, а ICTRP собирает их записи
в одном месте и отдаёт результаты поиска файлом (XML; CSV тоже принимаем).
Пользователь выгружает файл на сайте ICTRP и загружает его в радар.
Названия колонок ищутся по нескольким вариантам, регистр и подчёркивания не важны.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pandas as pd

from ..events import in_period, iso, make_event, normalize_phase
from ..names import extract_products, is_comparator, paren_synonyms

FIELD_ALIASES = {
    "trial_id": ["trialid", "trial id", "main id", "id"],
    "secondary_ids": ["secondaryids", "secondary ids", "secondary id", "secondaryid"],
    "title": ["publictitle", "public title", "scientifictitle", "title"],
    "sponsor": ["primarysponsor", "primary sponsor", "sponsor"],
    "registered": ["dateregistration", "date registration", "date of registration",
                   "dateregistration3"],
    "enrolment": ["dateenrollement", "dateenrolment", "date enrollement",
                  "date of first enrolment", "date enrolment"],
    "registry": ["sourceregister", "source register", "source registry", "register"],
    "url": ["webaddress", "web address", "url"],
    "status": ["recruitmentstatus", "recruitment status", "status"],
    "phase": ["phase"],
    "countries": ["countries", "country"],
    "condition": ["condition", "conditions", "health condition"],
    "intervention": ["intervention", "interventions"],
    "target_size": ["targetsize", "target size", "sample size"],
    "design": ["studydesign", "study design"],
    "results_posted": ["resultsdateposted", "results date posted", "results yes no",
                       "resultsyesno"],
    "last_refreshed": ["lastrefreshedon", "last refreshed on", "last updated"],
}


def _key(s: str) -> str:
    return re.sub(r"[\s_]+", " ", str(s)).strip().lower().replace(" ", "")


def _pick(row: dict, field: str) -> str:
    keys = {_key(k): k for k in row}
    for alias in FIELD_ALIASES[field]:
        k = keys.get(alias.replace(" ", ""))
        if k is not None and row[k] not in (None, "") and str(row[k]) != "nan":
            return str(row[k]).strip()
    return ""


def read_export(path: str | Path) -> list[dict]:
    """XML (экспорт ICTRP) или CSV/XLSX -> список словарей «поле: значение»."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xml":
        root = ET.parse(path).getroot()
        rows = []
        for trial in root.iter():
            if trial.tag.lower() != "trial":
                continue
            row = {}
            for child in trial:
                if len(child):   # вложенные списки, напр. Secondary_IDs/Secondary_ID
                    row[child.tag] = "; ".join((c.text or "").strip() for c in child)
                else:
                    row[child.tag] = (child.text or "").strip()
            rows.append(row)
        return rows
    df = pd.read_excel(path) if suffix in (".xlsx", ".xls") else pd.read_csv(path)
    return df.fillna("").astype(str).to_dict("records")


def registry_of(trial_id: str, registry_field: str = "") -> tuple[str, str]:
    """Реестр и страна по номеру записи."""
    tid = trial_id.strip()
    if tid.lower().startswith("jrct"):
        return "jRCT", "Япония"
    if tid.upper().startswith("JPRN"):
        return "JPRN", "Япония"
    if tid.startswith("ChiCTR"):
        return "ChiCTR", "Китай"
    if re.match(r"^CTR\d{8}", tid):
        return "CDE", "Китай"
    if tid.upper().startswith("NCT"):
        return "ClinicalTrials.gov", ""
    return registry_field or "ICTRP", ""


INTERVENTION_PREFIX = re.compile(
    r"^(drug|biological|intervention group|experimental group|treatment group|"
    r"control group|group [a-z0-9]+|arm [a-z0-9]+|cohort [a-z0-9]+|試験群|対照群)\s*[:：]\s*",
    re.IGNORECASE)


def split_interventions(text: str) -> list[str]:
    """Свободный текст ICTRP -> список названий препаратов (грубо, без доз)."""
    parts = re.split(r"[;\n|]+", text or "")
    out = []
    for p in parts:
        p = INTERVENTION_PREFIX.sub("", p.strip())
        # скобки не режем: «HRX-1234 (glutinib)» — МНН в скобках станет синонимом
        p = re.split(r",| at |\s\d+\s?mg| tablet| injection| once| twice| daily", p,
                     maxsplit=1, flags=re.IGNORECASE)[0].strip(" .-")
        if 3 <= len(p) <= 60 and not is_comparator(p):
            out.append(p)
    return list(dict.fromkeys(out))


def _status_event(status: str) -> str | None:
    s = status.lower()
    if "withdrawn" in s:
        return "withdrawn"
    if "suspend" in s:
        return "suspended"
    if "terminat" in s or "stopped" in s:
        return "stopped"
    return None


def to_events(rows: list[dict], start: date, end: date, loaded_at: str,
              only_registries: set[str] | None = None) -> list[dict]:
    events = []
    for row in rows:
        tid = _pick(row, "trial_id")
        if not tid:
            continue
        registry, reg_country = registry_of(tid, _pick(row, "registry"))
        if only_registries and registry not in only_registries:
            continue
        status = _pick(row, "status")
        registered, enrol = _pick(row, "registered"), _pick(row, "enrolment")
        results = _pick(row, "results_posted")
        etype = _status_event(status)
        edate = _pick(row, "last_refreshed") or registered
        if etype is None:
            if in_period(results, start, end):
                etype, edate = "results", results
            elif in_period(registered, start, end):
                etype, edate = "new_trial", registered
            elif in_period(enrol, start, end):
                etype, edate = "start", enrol
            else:
                etype = "update"
        countries = [c.strip() for c in re.split(r"[;,]", _pick(row, "countries")) if c.strip()]
        if reg_country:
            countries.append(reg_country)
        size = re.findall(r"\d+", _pick(row, "target_size"))
        design = _pick(row, "design").lower()
        secondary = [s.strip() for s in re.split(r"[;,\s]+", _pick(row, "secondary_ids"))
                     if len(s.strip()) > 5]
        for text in split_interventions(_pick(row, "intervention")):
            products = extract_products(text)
            syns = paren_synonyms(text) if len(products) == 1 else []
            for name, descriptive in products:
                events.append(make_event(
                    source_registry=registry, source_id=tid, secondary_ids=secondary,
                    molecule_raw=name, intervention_text=text, descriptive=descriptive,
                    synonyms=syns, intervention_type="", event_type=etype,
                    event_date=iso(edate), published_date=iso(registered), loaded_at=loaded_at,
                    phase=normalize_phase(_pick(row, "phase")),
                    condition=[c.strip() for c in re.split(r"[;\n]", _pick(row, "condition"))
                               if c.strip()][:5],
                    sponsor=_pick(row, "sponsor"), countries=countries, status=status,
                    randomized=("random" in design) if design else None,
                    enrollment=int(size[0]) if size else None,
                    has_results=bool(results) and results.lower() not in ("no", "false"),
                    title=_pick(row, "title")[:200], url=_pick(row, "url"),
                ))
    return events
