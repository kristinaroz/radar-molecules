"""Методика IZVARIONO: приёмочные примеры раздела 12 и разбор записи ClinicalTrials.gov."""
import math

import pytest

from radar import izvarino as iz


def _f(vals: dict, unknown=()):
    out = []
    for fid in iz.FACTORS:
        if fid in unknown or fid not in vals:
            out.append(iz.factor(fid, "missing_in_record"))
        else:
            out.append(iz.factor(fid, "observed", vals[fid]))
    return out


BASE = {"E1": 75, "E2": 50, "E3": 75, "E4": 50, "S1": 75, "S2": 100, "S3": 75, "S4": 50,
        "A1": 75, "A2": 50, "A3": 50, "A4": 75}


def test_weights_sum_66():
    assert iz.TOTAL_WEIGHT == 66


def test_example_1_and_2():
    r = iz.aggregate(_f(BASE))
    assert r["P"] == pytest.approx(4625 / 66) and round(r["P"], 2) == 70.08
    assert r["status"] == "ranked" and r["category"] == "высокая"
    assert round(iz.aggregate(_f({**BASE, "E1": 100}))["P"], 2) == 77.65
    assert round(iz.aggregate(_f({**BASE, "S1": 37.5}))["P"], 2) == 64.39
    assert round(iz.aggregate(_f({**BASE, "A4": 25}))["P"], 2) == 69.32
    r = iz.aggregate(_f(BASE, unknown=("A4",)))
    assert round(r["pre"], 2) == 70.00 and round(r["coverage"], 2) == 98.48
    assert (round(r["lower"], 2), round(r["upper"], 2)) == (68.94, 70.45)
    assert round(r["rank"], 2) == 69.47


def test_example_3_monitoring_only():
    r = iz.aggregate(_f({"E1": 75, "S1": 75}))
    assert round(r["pre"], 2) == 75.00 and round(r["coverage"], 2) == 45.45
    assert (round(r["lower"], 2), round(r["upper"], 2)) == (34.09, 88.64)
    assert r["status"] == "monitoring_only" and r["rank"] is None


def test_example_4_bounds_identify_zero():
    lo, hi = iz.safety_bounds((0.45, 0.45), (0.0, 1.0), 0.40, 0.10)
    assert (lo, hi) == (0.0, 0.0)
    f = iz.factor("S1", "bounded", lo=lo, hi=hi)
    assert f["state"] == "identified_from_bounds" and f["score"] == 0.0


def test_formulas():
    assert [iz.benefit(b, 0.10) for b in (0, 0.05, 0.10, 0.15, 0.20)] == pytest.approx([0, 25, 50, 75, 100])
    assert iz.benefit(0.55 - 0.40, 0.10) == pytest.approx(75)                                   # 55/100 против 40/100
    d = -math.log(0.80)
    assert round(iz.benefit(-math.log(0.80), d)) == 50 and iz.benefit(-math.log(1.0), d) == 0
    assert round(iz.benefit(-math.log(0.64), d)) == 100
    assert [iz.safety(p, 0.20, 0.40, 0.10) for p in (0.10, 0.20, 0.25, 0.30)] == \
        pytest.approx([75, 50, 37.5, 0])
    assert iz.convenience(1, 2, 2) == 75


def _hero():
    """Запись по числам контрольного примера HERO (NCT03085095) из методики."""
    return {"nct": "NCT03085095", "study": {
        "hasResults": True,
        "protocolSection": {
            "identificationModule": {"nctId": "NCT03085095"},
            "statusModule": {"lastUpdatePostDateStruct": {"date": "2021-06-01"}},
            "designModule": {"phases": ["PHASE3"], "designInfo": {"allocation": "RANDOMIZED"},
                             "enrollmentInfo": {"count": 934}},
            "armsInterventionsModule": {
                "armGroups": [{"label": "Relugolix", "type": "EXPERIMENTAL",
                               "interventionNames": ["Drug: Relugolix"]},
                              {"label": "Leuprolide", "type": "ACTIVE_COMPARATOR",
                               "interventionNames": ["Drug: Leuprolide"]}],
                "interventions": [{"name": "Relugolix", "type": "DRUG",
                                   "description": "120 mg tablet orally once daily"},
                                  {"name": "Leuprolide", "type": "DRUG",
                                   "description": "subcutaneous injection every 3 months"}]},
            "outcomesModule": {"primaryOutcomes": [{"measure": "Sustained Castration Rate"}]}},
        "resultsSection": {
            "outcomeMeasuresModule": {"outcomeMeasures": [{
                "type": "PRIMARY", "title": "Sustained Castration Rate",
                "unitOfMeasure": "percentage of participants", "paramType": "NUMBER",
                "groups": [{"id": "OG000", "title": "Relugolix"}, {"id": "OG001", "title": "Leuprolide"}],
                "classes": [{"categories": [{"measurements": [
                    {"groupId": "OG000", "value": "96.7"}, {"groupId": "OG001", "value": "88.8"}]}]}],
                "analyses": [{"groupIds": ["OG000", "OG001"], "paramType": "Risk Difference (RD)",
                              "paramValue": "7.9", "ciLowerLimit": "4.1", "ciUpperLimit": "11.8"}]}]},
            "adverseEventsModule": {"eventGroups": [
                {"id": "EG000", "title": "Relugolix", "seriousNumAffected": 76, "seriousNumAtRisk": 622},
                {"id": "EG001", "title": "Leuprolide", "seriousNumAffected": 47, "seriousNumAtRisk": 308}]}}}}


def test_example_5_hero_record():
    r = iz.evaluate_record(_hero())
    f = {x["id"]: x for x in r["factors"]}
    assert r["design"] == "сравнительное"
    assert round(f["S1"]["score"], 2) == 69.45 and f["S1"]["state"] == "observed"
    assert round(10 * f["S1"]["score"] / 66, 2) == 10.52
    assert round(f["E1"]["score"], 1) == 39.5 and f["E1"]["state"] == "derived"
    assert all(f[x]["state"] == "expert_only" for x in ("E2", "S2", "A1", "A4"))


def test_single_arm_and_not_posted():
    rec = _hero()
    st = rec["study"]
    st["protocolSection"]["armsInterventionsModule"]["armGroups"] = \
        st["protocolSection"]["armsInterventionsModule"]["armGroups"][:1]
    st["resultsSection"]["adverseEventsModule"]["eventGroups"] = [
        {"id": "EG000", "title": "Relugolix", "seriousNumAffected": 45, "seriousNumAtRisk": 100}]
    f = {x["id"]: x for x in iz.evaluate_record(rec)["factors"]}
    assert f["S1"]["state"] == "identified_from_bounds" and f["S1"]["score"] == 0
    assert f["E1"]["score"] is None                       # одна группа: сравнительная польза неизвестна
    del st["resultsSection"]
    f = {x["id"]: x for x in iz.evaluate_record(rec)["factors"]}
    assert f["S1"]["state"] == "not_posted"


def test_expert_fallback_only_when_registry_has_no_value():
    rec = _hero()
    store = {"P.E1": {"value": "60-75"}, "P.S1": {"value": "20"}, "P.S2": {"value": "100"}}
    r = iz.evaluate_molecule([rec], store)
    f = {x["id"]: x for x in r["factors"]}
    assert round(f["S1"]["score"], 2) == 69.45            # реестр важнее эксперта
    assert f["S2"]["state"] == "expert" and f["S2"]["score"] == 100
    r = iz.evaluate_molecule([], store)
    f = {x["id"]: x for x in r["factors"]}
    assert (f["E1"]["lo"], f["E1"]["hi"]) == (60, 75) and f["E1"]["state"] == "expert"
    assert r["status"] == "monitoring_only"


def test_gap_influence():
    g = dict(iz.gap_influence(_f({}, unknown=iz.FACTORS)))
    assert round(g["E1 Основной терапевтический исход"], 2) == 30.30
    assert round(g["A4 Неполучение первой дозы"], 2) == 1.52


def _hr_outcome(comment: str, hr: str = "0.70"):
    return {"type": "PRIMARY", "title": "Overall Survival",
            "groups": [{"id": "OG000", "title": "Drug X"}, {"id": "OG001", "title": "Placebo"}],
            "analyses": [{"groupIds": ["OG000", "OG001"], "paramType": "Hazard Ratio (HR)",
                          "paramValue": hr, "estimateComment": comment}]}


def test_hr_used_only_with_explicit_direction():
    e = iz.outcome_effect(_hr_outcome("Hazard ratio Drug X vs Placebo"), "OG000", "OG001")
    assert e["state"] == "observed" and e["b"] == pytest.approx(-math.log(0.70))
    e = iz.outcome_effect(_hr_outcome("Placebo over Drug X", "1.25"), "OG000", "OG001")
    assert e["b"] == pytest.approx(-math.log(0.80))            # C/T → берётся обратное
    e = iz.outcome_effect(_hr_outcome(""), "OG000", "OG001")
    assert e["state"] == "missing_in_record"                    # направление не указано


def test_outcome_outside_profile_and_inexact_groups():
    o = _hr_outcome("Drug X vs Placebo")
    o["title"] = "Change in HbA1c"
    assert iz.outcome_effect(o, "OG000", "OG001")["state"] == "profile_missing"
    roles = {"drug x": "T", "placebo": "C"}
    assert iz.map_groups([{"id": "EG000", "title": "Drug X 10 mg"}], roles) == {}
