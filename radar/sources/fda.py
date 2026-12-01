"""США, регистрационные события: Drugs@FDA через openFDA.

Берём одобрения NDA/BLA (не дженериковые ANDA) за период:
ORIG = одобрение нового препарата, SUPPL класса EFFICACY = новое показание.
"""
from __future__ import annotations

import os
import time
from datetime import date

import requests

from ..events import in_period, iso, make_event

API_URL = "https://api.fda.gov/drug/drugsfda.json"
REGISTRY = "Drugs@FDA"


def build_query(start: date, end: date) -> dict:
    rng = f"[{start:%Y%m%d} TO {end:%Y%m%d}]"
    return {"search": f"submissions.submission_status_date:{rng}", "limit": 100}


def _get(params: dict, timeout: int, tries: int = 3) -> requests.Response:
    """Запрос с повтором: openFDA часто отвечает 429 (лимит запросов) или 5xx на общих IP
    облаков. Ключ OPENFDA_API_KEY (бесплатный, open.fda.gov) поднимает лимит до 120 000 в сутки."""
    key = os.environ.get("OPENFDA_API_KEY", "").strip()
    if key:
        params = {**params, "api_key": key}
    for i in range(tries):
        try:
            resp = requests.get(API_URL, params=params, timeout=timeout)
        except requests.RequestException:
            if i == tries - 1:
                raise
        else:
            if resp.status_code not in (429, 500, 502, 503, 504) or i == tries - 1:
                return resp
        time.sleep(5 * (i + 1))
    return resp


def fetch(params: dict, max_records: int = 1000, timeout: int = 60) -> list[dict]:
    results: list[dict] = []
    skip = 0
    while len(results) < max_records:
        resp = _get({**params, "skip": skip}, timeout)
        if resp.status_code == 404:      # openFDA отвечает 404, когда ничего не найдено
            break
        if resp.status_code == 429:
            raise RuntimeError("openFDA: превышен лимит запросов (429) — задайте OPENFDA_API_KEY "
                               "или повторите позже")
        resp.raise_for_status()
        batch = resp.json().get("results", [])
        results.extend(batch)
        if len(batch) < params.get("limit", 100):
            break
        skip += len(batch)
    return results[:max_records]


def _ingredients(rec: dict) -> list[str]:
    names = set()
    for p in rec.get("products", []) or []:
        for ai in p.get("active_ingredients", []) or []:
            if ai.get("name"):
                names.add(ai["name"].strip())
    for n in (rec.get("openfda", {}) or {}).get("generic_name", []) or []:
        names.add(n.strip())
    return sorted(names)


def to_events(records: list[dict], start: date, end: date, loaded_at: str) -> list[dict]:
    events = []
    for rec in records:
        app_no = rec.get("application_number", "")
        if app_no.startswith("ANDA"):
            continue                      # дженерики США не интересны как сигнал
        brands = (rec.get("openfda", {}) or {}).get("brand_name", []) or []
        ingredients = _ingredients(rec)
        for sub in rec.get("submissions", []) or []:
            if sub.get("submission_status") != "AP":
                continue
            when = sub.get("submission_status_date")
            if not in_period(when, start, end):
                continue
            stype, sclass = sub.get("submission_type"), sub.get("submission_class_code", "")
            if stype == "ORIG":
                etype = "approval"
            elif stype == "SUPPL" and sclass == "EFFICACY":
                etype = "new_indication"
            else:
                continue                  # маркировка, производство и т.п. — не сигнал
            for ing in ingredients:
                events.append(make_event(
                    source_registry=REGISTRY, source_id=app_no, molecule_raw=ing,
                    synonyms=[b for b in brands if b], intervention_type="BLA" if
                    app_no.startswith("BLA") else "NDA",
                    event_type=etype, event_date=iso(when), published_date=iso(when),
                    loaded_at=loaded_at, phase="", sponsor=rec.get("sponsor_name", ""),
                    sponsor_class="INDUSTRY", countries=["США"], status="AP",
                    title=f"{', '.join(brands) or ing} ({sclass or stype})",
                    url=("https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm"
                         f"?event=overview.process&ApplNo={app_no[3:] if app_no[:3] in ('NDA', 'BLA') else app_no}"),
                ))
    return events
