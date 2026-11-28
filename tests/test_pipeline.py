"""Проверки логики на искусственных записях (без сети). Запуск: python -m pytest -q"""
from datetime import date
from pathlib import Path

import pandas as pd

from radar import manual, revenue
from radar.events import normalize_phase
from radar.grls import MATCH_THRESHOLD, build_index
from radar.names import similar, skeleton_en, skeleton_ru
from radar.pipeline import run
from radar.scoring import compare_snapshots
from radar.sources import ctgov, fda, ictrp

START, END = date(2026, 9, 1), date(2026, 11, 24)
TODAY = date(2026, 11, 28)


# ------------------------------------------------------------ искусственные записи
def ct_study(nct, name, other=(), phases=("PHASE2",), status="RECRUITING",
             first_post="2026-10-01", results=None, countries=("United States",),
             conditions=("Prostate Cancer",), secondary=(), itype="DRUG", allocation="RANDOMIZED",
             n=120):
    sm = {"overallStatus": status, "studyFirstPostDateStruct": {"date": first_post},
          "lastUpdatePostDateStruct": {"date": "2026-11-01"}, "startDateStruct": {"date": "2025-01"}}
    if results:
        sm["resultsFirstPostDateStruct"] = {"date": results}
    return {"protocolSection": {
        "identificationModule": {"nctId": nct, "briefTitle": f"Test {nct}",
                                 "secondaryIdInfos": [{"id": s} for s in secondary]},
        "statusModule": sm,
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Test Pharma", "class": "INDUSTRY"}},
        "conditionsModule": {"conditions": list(conditions)},
        "designModule": {"phases": list(phases), "designInfo": {"allocation": allocation},
                         "enrollmentInfo": {"count": n}},
        "armsInterventionsModule": {"interventions": [
            {"type": itype, "name": name, "otherNames": list(other)},
            {"type": "DRUG", "name": "Placebo"}]},
        "contactsLocationsModule": {"locations": [{"country": c} for c in countries]},
    }}


ICTRP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Trials_downloaded_from_ICTRP>
 <Trial>
  <TrialID>jRCT2031260001</TrialID><Public_title>Test JP</Public_title>
  <Primary_sponsor>Test KK</Primary_sponsor><Date_registration>2026-10-10</Date_registration>
  <Source_Register>JRCT</Source_Register><web_address>https://jrct.mhlw.go.jp/x</web_address>
  <Recruitment_Status>Recruiting</Recruitment_Status><Phase>Phase 2</Phase>
  <Countries>Japan</Countries><Condition>metastatic castration-resistant prostate cancer</Condition>
  <Intervention>Intervention group: Testinib 100 mg tablet; Control group: Placebo</Intervention>
  <Target_size>80</Target_size><Study_design>randomized, double blind</Study_design>
  <Secondary_IDs><Secondary_ID>NCT90000001</Secondary_ID></Secondary_IDs>
 </Trial>
 <Trial>
  <TrialID>ChiCTR2600000002</TrialID><Public_title>Test CN</Public_title>
  <Date_registration>2026-10-20</Date_registration><Recruitment_Status>Withdrawn</Recruitment_Status>
  <Phase>Phase I/II</Phase><Countries>China</Countries><Condition>Type 2 diabetes</Condition>
  <Intervention>Experimental group: HRX-1234 (glutinib)</Intervention>
 </Trial>
 <Trial>
  <TrialID>ChiCTR2600000003</TrialID><Date_registration>2026-10-21</Date_registration>
  <Recruitment_Status>Recruiting</Recruitment_Status><Phase>Not Applicable</Phase>
  <Countries>China</Countries><Condition>Diffuse large B-cell lymphoma</Condition>
  <Intervention>CD19 CAR-T cells</Intervention>
 </Trial>
</Trials_downloaded_from_ICTRP>"""

FDA_RECORDS = [
    {"application_number": "NDA299999", "sponsor_name": "TEST PHARMA",
     "openfda": {"brand_name": ["TESTBRAND"], "generic_name": ["TESTINIB"]},
     "products": [{"active_ingredients": [{"name": "TESTINIB"}]}],
     "submissions": [{"submission_type": "ORIG", "submission_status": "AP",
                      "submission_status_date": "20261015"}]},
    {"application_number": "ANDA211111", "sponsor_name": "GENERIC CO",
     "products": [{"active_ingredients": [{"name": "OLDINIB"}]}],
     "submissions": [{"submission_type": "ORIG", "submission_status": "AP",
                      "submission_status_date": "20261015"}]},
    {"application_number": "NDA288888", "sponsor_name": "BIG PHARMA",
     "products": [{"active_ingredients": [{"name": "CARDIOXABAN"}]}],
     "submissions": [{"submission_type": "SUPPL", "submission_status": "AP",
                      "submission_class_code": "EFFICACY", "submission_status_date": "20261101"}]},
]


def snap(ct=(), fda_recs=None, ictrp_rows=None):
    s = {"meta": {"period": [START.isoformat(), END.isoformat()], "loaded_at": "2026-11-28T00:00:00",
                  "sources": {}}, "raw": {"ctgov": list(ct)}}
    if fda_recs is not None:
        s["raw"]["fda"] = fda_recs
    if ictrp_rows is not None:
        s["raw"]["ictrp"] = ictrp_rows
    return s


def ictrp_rows(tmp_path: Path):
    p = tmp_path / "ictrp.xml"
    p.write_text(ICTRP_XML, encoding="utf-8")
    return ictrp.read_export(p)


def by_name(result, name):
    return next(m for m in result["molecules"] if name in m["synonyms"])


# ------------------------------------------------------------ названия и фазы
def test_ru_en_skeletons_match():
    for en, ru in [("Apalutamide", "Апалутамид"), ("Abiraterone acetate", "Абиратерон"),
                   ("Cetuximab", "Цетуксимаб"), ("Olaparib tablets 300 mg", "Олапариб")]:
        assert skeleton_en(en) == skeleton_ru(ru)
    assert similar(skeleton_en("Quetiapine"), skeleton_ru("Кветиапин")) >= MATCH_THRESHOLD


def test_phase_normalization():
    assert normalize_phase(["PHASE1", "PHASE2"]) == "1/2"
    assert normalize_phase("Phase I/II") == "1/2"
    assert normalize_phase("Phase 2/3") == "2/3"
    assert normalize_phase("Not Applicable") == ""


# ------------------------------------------------------------ коннекторы
def test_ctgov_query_filters_countries():
    q = ctgov.build_query(START, END, ["PHASE1", "PHASE2"], ["США", "Япония", "Китай"])
    assert "Japan" in q["query.locn"] and "China" in q["query.locn"]


def test_ictrp_registries_countries_and_negative(tmp_path):
    evs = ictrp.to_events(ictrp_rows(tmp_path), START, END, "t")
    regs = {(e["source_registry"], tuple(e["countries"])) for e in evs}
    assert ("jRCT", ("Япония",)) in regs and ("ChiCTR", ("Китай",)) in regs
    withdrawn = [e for e in evs if e["source_id"] == "ChiCTR2600000002"]
    assert withdrawn and withdrawn[0]["event_type"] == "withdrawn" and withdrawn[0]["negative"]
    assert all("placebo" not in e["molecule_raw"].lower() for e in evs)


def test_fda_approvals_skip_anda():
    evs = fda.to_events(FDA_RECORDS, START, END, "t")
    types = {(e["molecule_raw"], e["event_type"]) for e in evs}
    assert ("TESTINIB", "approval") in types
    assert ("CARDIOXABAN", "new_indication") in types
    assert not any(e["molecule_raw"] == "OLDINIB" for e in evs)


# ------------------------------------------------------------ склейка
def test_three_countries_one_molecule_one_trial(tmp_path):
    """Код разработки в США, МНН в Японии, одобрение FDA — одна молекула; одно исследование
    в двух реестрах (NCT и jRCT связаны вторичным ID) считается один раз."""
    r = run(snap([ct_study("NCT90000001", "TST-1234", other=["testinib"])], FDA_RECORDS,
                 ictrp_rows(tmp_path)), today=TODAY)
    m = by_name(r, "testinib")
    assert "tst1234" in m["synonyms"]
    assert set(m["registries"]) >= {"ClinicalTrials.gov", "jRCT", "Drugs@FDA"}
    assert m["n_trials"] == 1
    assert "США" in m["approved_in"]
    assert m["display"] == "testinib"


# ------------------------------------------------------------ скоринг
def test_withdrawn_trial_is_penalised(tmp_path):
    r = run(snap([], None, ictrp_rows(tmp_path)), today=TODAY)
    m = by_name(r, "glutinib")
    assert any("отзыв исследования" in n and p == 15 for n, p in m["penalties"])
    assert "−15" in m["why"]


def test_area_bonus_core_vs_adjacent():
    onc = run(snap([ct_study("NCT90000011", "Oncoinib", conditions=["Breast Cancer"])]),
              today=TODAY)["molecules"][0]
    card = run(snap([ct_study("NCT90000012", "Cardinib", conditions=["Atrial Fibrillation"])]),
               today=TODAY)["molecules"][0]
    other = run(snap([ct_study("NCT90000013", "Dermanib", conditions=["Acne"])]),
                today=TODAY)["molecules"][0]
    assert onc["bonus"] == 10 and card["bonus"] == 5 and other["bonus"] == 0


def test_cell_product_goes_to_cell_track(tmp_path):
    r = run(snap([], None, ictrp_rows(tmp_path)), today=TODAY)
    m = next(x for x in r["molecules"] if x["is_cell"])
    assert m["best_track"] == "cell" and list(m["tracks"]) == ["cell"]


def test_patent_horizon_from_manual_input():
    df = pd.DataFrame([
        {"molecule": "Patentinib", "field": "patent_ru_expiry_year", "value": "2029",
         "source": "ЕАПВ 012345", "date": "2026-11-28", "kind": "наблюдение"},
        {"molecule": "Patentinib", "field": "patent_type", "value": "вещество",
         "source": "ЕАПВ 012345", "date": "2026-11-28", "kind": "наблюдение"}])
    m = run(snap([ct_study("NCT90000020", "Patentinib", phases=["PHASE3"])]), manual_df=df,
            today=TODAY)["molecules"][0]
    gen = {c["criterion"]: c for c in m["tracks"]["generic"]["criteria"]}
    assert gen["Патентный горизонт"]["points"] == 30          # вход ~2031, через 5 лет


def test_scores_are_0_to_100_and_deterministic(tmp_path):
    s = snap([ct_study(f"NCT9000010{i}", f"Drug{i}nib") for i in range(5)], FDA_RECORDS,
             ictrp_rows(tmp_path))
    a, b = run(s, today=TODAY)["molecules"], run(s, today=TODAY)["molecules"]
    assert [(m["display"], m["score"]) for m in a] == [(m["display"], m["score"]) for m in b]
    assert all(0 <= m["score"] <= 100 for m in a)


def test_grls_analogs_reduce_free_niche():
    grls = pd.DataFrame({"inn_part": ["Лапатиниб"] * 7, "trade_name": [f"T{i}" for i in range(7)],
                         "owner": [f"Компания {i}" for i in range(7)]})
    grls["skeleton"] = grls["inn_part"].map(skeleton_ru)
    m = run(snap([ct_study("NCT90000030", "Lapatinib")]), grls_index=build_index(grls),
            today=TODAY)["molecules"][0]
    gen = {c["criterion"]: c for c in m["tracks"]["generic"]["criteria"]}
    assert m["analogs"] == 7 and gen["Свободная ниша"]["points"] == 0


def test_snapshot_diff_explains_drop():
    old = run(snap([ct_study("NCT90000040", "Alphanib")]), today=TODAY)["molecules"]
    new = run(snap([ct_study("NCT90000040", "Alphanib", status="TERMINATED"),
                    ct_study("NCT90000041", "Betanib")]), today=TODAY)["molecules"]
    diff = {d["molecule"]: d for d in compare_snapshots(old, new)}
    assert diff["alphanib"]["status"] == "приоритет снизился"
    assert "Остановка" in diff["alphanib"]["reason"]
    assert diff["betanib"]["status"] == "новая молекула"


# ------------------------------------------------------------ расчёт и ручные данные
def test_revenue_patient_cycles_and_launch_month():
    a = revenue.Assumptions(new_patients_year=1200, access=1, share=1, monthly_retention=0.8,
                            launch_year=2029, launch_month=7, year=2029, price_rub=1000)
    rows = revenue.monthly(a)
    assert rows[5]["on_therapy"] == 0                 # до июля нет продаж
    assert rows[6]["new"] == 100 and rows[6]["continuing"] == 0
    assert rows[7]["continuing"] == 80                # 100 × 0,8 продолжают
    assert revenue.year_total(a)["patient_months"] < 100 * 6 * 6   # меньше плоского умножения


def test_manual_changes_are_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "STORE", tmp_path / "m.csv")
    monkeypatch.setattr(manual, "LOG", tmp_path / "log.csv")
    monkeypatch.setattr(manual, "DATA_DIR", tmp_path)
    assert manual.set_value("x", "market_rub_year", "1000000") == 1
    assert manual.set_value("x", "market_rub_year", "2000000") == 1
    assert manual.log_count() == 2
