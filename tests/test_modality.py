"""Класс терапии в P и D: антитела, ADC, CAR-T и другие клеточные продукты (v1.2)."""
import pytest

from radar import evidence
from radar import izvarino as iz


def _cart(conditions=("Diffuse Large B-cell Lymphoma, Refractory",), primary="Objective Response Rate",
          title="Anti-CD19 CAR-T in Relapsed/Refractory LBCL"):
    """Одногрупповое КИ CAR-T: две когорты по дозе, исход — доля ответов."""
    return {"nct": "NCT09999991", "study": {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT09999991",
                                     "briefTitle": title},
            "statusModule": {"lastUpdatePostDateStruct": {"date": "2026-05-01"}},
            "conditionsModule": {"conditions": list(conditions)},
            "designModule": {"phases": ["PHASE1", "PHASE2"], "designInfo": {"allocation": "NA"},
                             "enrollmentInfo": {"count": 120}},
            "armsInterventionsModule": {"armGroups": [
                {"label": "Cohort 1: Dose Level 1", "type": "EXPERIMENTAL"},
                {"label": "Cohort 2: Dose Level 2", "type": "EXPERIMENTAL"}]}},
        "resultsSection": {
            "outcomeMeasuresModule": {"outcomeMeasures": [
                {"type": "PRIMARY", "title": "Number of Participants With Dose-Limiting Toxicities",
                 "groups": [{"id": "OG000", "title": "Cohort 1: Dose Level 1"},
                            {"id": "OG001", "title": "Cohort 2: Dose Level 2"}]},
                {"type": "SECONDARY" if primary is None else "PRIMARY",
                 "title": primary or "Objective Response Rate",
                 "unitOfMeasure": "Participants", "paramType": "COUNT_OF_PARTICIPANTS",
                 "groups": [{"id": "OG000", "title": "Cohort 1: Dose Level 1"},
                            {"id": "OG001", "title": "Cohort 2: Dose Level 2"}],
                 "denoms": [{"units": "Participants", "counts": [
                     {"groupId": "OG000", "value": "20"}, {"groupId": "OG001", "value": "100"}]}],
                 "classes": [{"categories": [{"measurements": [
                     {"groupId": "OG000", "value": "8"}, {"groupId": "OG001", "value": "60"}]}]}]}]},
            "adverseEventsModule": {"eventGroups": [
                {"id": "EG000", "title": "Cohort 1: Dose Level 1", "seriousNumAffected": 10,
                 "seriousNumAtRisk": 20},
                {"id": "EG001", "title": "Cohort 2: Dose Level 2", "seriousNumAffected": 50,
                 "seriousNumAtRisk": 100}]}}}}


def _f(r):
    return {x["id"]: x for x in r["factors"]}


def test_modality_detection():
    assert iz.modality_of({"display": "axicabtagene ciloleucel"}) == "cell"
    assert iz.modality_of({"display": "X", "is_cell": True}) == "cell"
    assert iz.modality_of({"display": "pembrolizumab"}) == "biologic"
    assert iz.modality_of({"display": "X", "molecule_type": "Antibody"}) == "biologic"
    assert iz.modality_of({"display": "dalpiciclib"}) == "small"
    assert iz.modality_of({"display": "dalpiciclib"},
                          {"P.modality": {"value": "клеточная терапия"}}) == "cell"


def test_cell_profile_thresholds_and_s3_not_applicable():
    p = iz.profile_for("cell")
    assert (p["factors"]["S1"]["L_abs"], p["factors"]["S1"]["L_excess"]) == (0.70, 0.25)
    assert "S3" in p["na"]
    assert iz.profile_for("small")["factors"]["S1"]["L_abs"] == 0.40        # базовый профиль не тронут
    assert iz.PROFILE["factors"]["S1"]["L_abs"] == 0.40


def test_cart_single_arm_largest_cohort_and_historical_control():
    r = iz.evaluate_record(_cart(), "cell")
    f = _f(r)
    assert r["design"] == "одногрупповое"
    e1 = f["E1"]
    # крупнейшая когорта 60/100 против SCHOLAR-1 (ORR 26 %): b = 0.60 − 0.26 = 0.34; delta 0.15
    assert e1["state"] == "external_control"
    assert e1["score"] == pytest.approx(100.0)
    assert "SCHOLAR-1" in e1["note"] and "крупнейшая" in e1["note"]
    assert "первичный исход — безопасность" not in e1["note"]                  # ORR тоже первичный
    assert f["S3"]["state"] == "not_applicable"
    # S1: 50/100 без контроля, порог L_abs 0.70 → верхняя граница 100·(1 − 0.5/0.7)
    assert f["S1"]["state"] == "bounded"
    assert f["S1"]["hi"] == pytest.approx(100 * (1 - 0.5 / 0.7))


def test_small_molecule_profile_same_record_is_stricter():
    f = _f(iz.evaluate_record(_cart(), "small"))
    assert f["S1"]["hi"] == 0.0 and f["S3"]["state"] == "expert_only"


def test_phase1_safety_primary_uses_secondary_efficacy():
    f = _f(iz.evaluate_record(_cart(primary=None), "cell"))
    assert f["E1"]["state"] == "external_control"
    assert "вторичному" in f["E1"]["note"]


def test_no_benchmark_gives_upper_bound_then_expert_benchmark_gives_point():
    rec = _cart(conditions=("Solid Tumor",), title="CAR-T in advanced solid tumors")
    f = _f(iz.evaluate_record(rec, "cell"))
    assert f["E1"]["state"] == "bounded" and f["E1"]["lo"] == 0
    store = {"P.E1.benchmark": {"value": "40 %", "source": "Иванов и др., 2025"},
             "P.S1.benchmark": {"value": "0.45"}}
    f = _f(iz.evaluate_record(rec, "cell", store))
    assert f["E1"]["state"] == "external_control"
    assert f["E1"]["score"] == pytest.approx(iz.benefit(0.60 - 0.40, 0.15))
    assert f["S1"]["state"] == "external_control"
    assert f["S1"]["score"] == pytest.approx(iz.safety(0.5, 0.45, 0.70, 0.25))


def test_molecule_ranked_with_external_control_and_expert_rest():
    store = {f"P.{k}": {"value": "60"} for k in ("E2", "E3", "E4", "S2", "S4", "A1", "A2", "A3", "A4")}
    store["P.S1.benchmark"] = {"value": "0.45"}
    r = iz.evaluate_molecule([_cart()], store, modality="cell")
    assert r["modality"] == "cell" and r["status"] == "ranked"
    assert r["from_external"] == ["E1", "S1"]
    assert next(f for f in r["factors"] if f["id"] == "S3")["state"] == "not_applicable"


def test_dose_ranging_rct_takes_largest_dose_vs_control():
    groups = [{"id": "A", "title": "Mab 1 mg/kg"}, {"id": "B", "title": "Mab 3 mg/kg"},
              {"id": "C", "title": "Placebo"}]
    roles = {"mab 1 mg kg": "T", "mab 3 mg kg": "T", "placebo": "C"}
    t, c, design, why = iz.resolve_tc(groups, roles, {"A": 50, "B": 150, "C": 100})
    assert (t, c, design) == ("B", "C", "comparative") and "крупнейшая" in why


def test_pooled_group_for_single_arm():
    groups = [{"id": "A", "title": "Dose 1"}, {"id": "B", "title": "Dose 2"},
              {"id": "T", "title": "Overall Study"}]
    t, c, design, _ = iz.resolve_tc(groups, {"dose 1": "T", "dose 2": "T"})
    assert (t, c, design) == ("T", None, "single_arm")


def test_endpoints_cover_biologic_and_cell_outcomes():
    assert iz.endpoint("Best Overall Response")[0] == "объективный ответ"
    assert iz.endpoint("ORR per IRC")[0] == "объективный ответ"
    assert iz.endpoint("Objective Response Rate (Complete or Partial Response)")[0] == "объективный ответ"
    assert iz.endpoint("Stringent Complete Response Rate")[0] == "полная ремиссия или полный ответ"
    assert iz.endpoint("MRD Negativity Rate")[0] == "МОБ-негативность"
    assert iz.endpoint("PSA50 Response")[0] == "ответ ПСА ≥50 %"
    assert iz.endpoint("Duration of Response") is None


def _single_arm_mol():
    return {"trials": [{"id": "NCT09999991", "phase": "1/2", "randomized": False, "enrollment": 60,
                        "design_model": "SINGLE_GROUP", "has_results": True,
                        "registry": "ClinicalTrials.gov"}]}


def test_grade_upgrade_large_effect():
    base = evidence.outcome_credibility("primary", {}, _single_arm_mol())
    assert base["grade"] == "Low" and base["upgrade"]["applied"] is False
    up = evidence.outcome_credibility("primary", {"D.primary.U": {"value": "очень большой эффект"}},
                                      _single_arm_mol())
    assert up["grade"] == "High" and up["upgrade"]["applied"]
    assert up["lower"] > base["upper"]
    one = evidence.outcome_credibility("primary", {"D.primary.U": {"value": "большой эффект"}},
                                       _single_arm_mol())
    assert one["grade"] == "Moderate"


def test_grade_upgrade_blocked_by_very_serious_domain():
    st = {"D.primary.U": {"value": "большой эффект"}, "D.primary.D": {"value": "очень серьёзные"}}
    o = evidence.outcome_credibility("primary", st, _single_arm_mol())
    assert o["grade"] == "Low" and "не применено" in o["upgrade"]["why"]
