"""США (и мировые записи): ClinicalTrials.gov API v2.

Фильтр стран применяется прямо в запросе (query.locn), а не только при скоринге.
"""
from __future__ import annotations

import time
from datetime import date

import requests

from .. import places
from ..events import in_period, iso, make_event, normalize_phase
from ..names import extract_products, is_comparator, paren_synonyms

API_URL = "https://clinicaltrials.gov/api/v2/studies"
REGISTRY = "ClinicalTrials.gov"
DRUG_TYPES = {"DRUG", "BIOLOGICAL", "GENETIC", "COMBINATION_PRODUCT"}
CT_COUNTRY = {"США": "United States", "Япония": "Japan", "Китай": "China"}
STATUS_EVENT = {"TERMINATED": "stopped", "SUSPENDED": "suspended", "WITHDRAWN": "withdrawn"}


def build_query(start: date, end: date, phases: list[str], countries: list[str] | None = None,
                condition: str = "", intervention: str = "",
                date_field: str = "LastUpdatePostDate") -> dict:
    """Записи нужных фаз, обновлённые в период, с местом проведения в выбранных странах.
    date_field="StudyFirstPostDate" — записи, впервые опубликованные в период (ретроспектива)."""
    advanced = (f"AREA[Phase]({' OR '.join(phases)}) "
                f"AND AREA[{date_field}]RANGE[{start.isoformat()},{end.isoformat()}]")
    params = {"filter.advanced": advanced, "pageSize": 100}
    if countries:
        params["query.locn"] = " OR ".join(f'"{CT_COUNTRY.get(c, c)}"' for c in countries)
    if condition.strip():
        params["query.cond"] = condition.strip()
    if intervention.strip():
        params["query.intr"] = intervention.strip()
    return params


def _get_page(params: dict, timeout: int, attempts: int = 4) -> dict:
    """Запрос одной страницы с повторами: сайт иногда отвечает медленно."""
    for i in range(attempts):
        try:
            resp = requests.get(API_URL, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except (requests.Timeout, requests.ConnectionError) as e:
            if i == attempts - 1:
                raise
            wait = 5 * (i + 1)
            print(f"  ClinicalTrials.gov не ответил ({type(e).__name__}), повтор через {wait} с…",
                  flush=True)
            time.sleep(wait)
    return {}


def fetch(params: dict, max_studies: int = 2000, timeout: int = 90) -> list[dict]:
    studies: list[dict] = []
    page = dict(params)
    while True:
        payload = _get_page(page, timeout)
        print(f"  ClinicalTrials.gov: получено {len(studies) + len(payload.get('studies', []))}",
              flush=True)
        studies.extend(prune(st) for st in payload.get("studies", []))
        token = payload.get("nextPageToken")
        if not token or len(studies) >= max_studies:
            break
        page["pageToken"] = token
    return studies[:max_studies]


KEEP_MODULES = ("identificationModule", "statusModule", "sponsorCollaboratorsModule",
                "conditionsModule", "designModule", "armsInterventionsModule", "outcomesModule")


def prune(study: dict) -> dict:
    """Оставляет в записи только нужные поля: срез меньше в десятки раз."""
    ps = study.get("protocolSection", {})
    out = {k: ps[k] for k in KEEP_MODULES if k in ps}
    locs = (ps.get("contactsLocationsModule") or {}).get("locations") or []
    lead = _get(ps, "sponsorCollaboratorsModule", "leadSponsor", "name", default="")
    out["contactsLocationsModule"] = {
        "locations": [{"country": c} for c in sorted({x.get("country", "") for x in locs})],
        # места, где исследование ведёт сам спонсор: город и координаты разработчика
        "sponsorSites": places.sponsor_sites(lead, locs)}
    return {"protocolSection": out, "hasResults": study.get("hasResults", False)}


def _get(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


def classify(study: dict, start: date, end: date) -> tuple[str, str | None]:
    """Тип события за период. Правила по порядку, срабатывает первое."""
    sm = _get(study, "protocolSection", "statusModule", default={}) or {}
    status = sm.get("overallStatus", "")
    last_update = _get(sm, "lastUpdatePostDateStruct", "date")
    if status in STATUS_EVENT:
        return STATUS_EVENT[status], last_update
    results = _get(sm, "resultsFirstPostDateStruct", "date")
    if in_period(results, start, end):
        return "results", results
    first_post = _get(sm, "studyFirstPostDateStruct", "date")
    if in_period(first_post, start, end):
        return "new_trial", first_post
    start_date = _get(sm, "startDateStruct", "date")
    if in_period(start_date, start, end):
        return "start", start_date
    return "update", last_update


def to_events(studies: list[dict], start: date, end: date, loaded_at: str) -> list[dict]:
    """Одно событие = одно исследование × один исследуемый препарат."""
    events = []
    for s in studies:
        ps = s.get("protocolSection", {})
        nct = _get(ps, "identificationModule", "nctId", default="")
        secondary = [x.get("id", "") for x in
                     _get(ps, "identificationModule", "secondaryIdInfos", default=[]) or []]
        etype, edate = classify(s, start, end)
        design = _get(ps, "designModule", default={}) or {}
        allocation = _get(design, "designInfo", "allocation")
        countries = [loc.get("country", "") for loc in
                     _get(ps, "contactsLocationsModule", "locations", default=[]) or []]
        po = (_get(ps, "outcomesModule", "primaryOutcomes", default=[]) or [{}])[0] or {}
        primary = " · ".join(x for x in (po.get("measure", ""), po.get("timeFrame", "")) if x)[:200]
        lead = _get(ps, "sponsorCollaboratorsModule", "leadSponsor", "name", default="")
        clm = _get(ps, "contactsLocationsModule", default={}) or {}
        sites = clm.get("sponsorSites")
        if sites is None:          # срез старой версии или запись без сжатия
            sites = places.sponsor_sites(lead, clm.get("locations") or [])
        site = {**sites[0], "sponsor": lead} if sites else None
        for itv in _get(ps, "armsInterventionsModule", "interventions", default=[]) or []:
            text = itv.get("name", "")
            if itv.get("type") not in DRUG_TYPES or is_comparator(text):
                continue
            products = extract_products(text)
            for product, descriptive in products:
                events.append(make_event(
                    source_registry=REGISTRY, source_id=nct,
                    secondary_ids=[x for x in secondary if x],
                    molecule_raw=product, intervention_text=text, descriptive=descriptive,
                    # синонимы из записи относятся ко всему вмешательству — только если продукт один
                    synonyms=((itv.get("otherNames", []) or []) + paren_synonyms(text))
                    if len(products) == 1 else [],
                    intervention_type=itv.get("type", ""), sponsor_site=site,
                    event_type=etype, event_date=iso(edate),
                    published_date=iso(_get(ps, "statusModule", "lastUpdatePostDateStruct", "date")),
                    loaded_at=loaded_at,
                    phase=normalize_phase(design.get("phases", [])),
                    condition=_get(ps, "conditionsModule", "conditions", default=[]) or [],
                    sponsor=_get(ps, "sponsorCollaboratorsModule", "leadSponsor", "name", default=""),
                    sponsor_class=_get(ps, "sponsorCollaboratorsModule", "leadSponsor", "class",
                                       default=""),
                    countries=countries,
                    status=_get(ps, "statusModule", "overallStatus", default=""),
                    why_stopped=_get(ps, "statusModule", "whyStopped", default=""),
                    randomized=(allocation == "RANDOMIZED") if allocation else None,
                    design_model=_get(design, "designInfo", "interventionModel", default="") or "",
                    masking=_get(design, "designInfo", "maskingInfo", "masking", default="") or "",
                    primary_outcome=primary,
                    enrollment=_get(design, "enrollmentInfo", "count"),
                    has_results=bool(s.get("hasResults")),
                    title=_get(ps, "identificationModule", "briefTitle", default=""),
                    url=f"https://clinicaltrials.gov/study/{nct}",
                ))
    return events
