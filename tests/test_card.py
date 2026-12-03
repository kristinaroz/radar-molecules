"""Карточка препарата: числа воронки сходятся с моделью выручки и досье, пробелы не выдумываются."""
import io

import pytest
from openpyxl import load_workbook

from radar import card


def rows(c):
    return {r["key"]: r for s in c["sections"] for r in s["rows"]}


def test_hmpl_funnel_matches_revenue_model_and_dossier():
    f = card.funnel(card.rows_for({"display": "HMPL-306"}))
    assert f["pool"] == 456 and f["share"] == 0.3 and f["access"] == 0.4
    assert f["started"] == pytest.approx(54.72)                  # досье: «начинают около 55 в год»
    assert f["revenue_peak"] / 1e6 == pytest.approx(160.8, abs=0.1)   # досье: выручка 2031 — 161 млн
    assert f["peak_year"] == 2031 and f["plateau_year"] == 2031
    assert f["on_therapy"] * f["packs_per_patient"] == pytest.approx(f["packs_peak"])
    assert round(f["scenarios"]["Базовый"] / 1e6) == 161
    assert round(f["scenarios"]["Высокий"] / 1e6) == 265         # досье: высокий 265 млн
    assert round(f["scenarios"]["Низкий"] / 1e6) == 64           # пик низкого сценария (2032)


def test_card_has_17_points_and_conclusion_from_decision():
    dec = {"decision": {"action": "Опцион на права до рандомизированных данных", "kind": "option",
                        "why": "D низкая"}}
    c = card.build({"display": "HMPL-306"}, evaluation=dec)
    nums = [r["n"] for s in c["sections"] for r in s["rows"]]
    assert nums == ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13",
                    "14а", "14б", "14в", "15", "16"]
    assert c["start"] == "2029" and c["name"].startswith("Ранозидениб")
    r = rows(c)
    assert r["price"]["value"] == "450 000 RUB"
    assert r["packs_peak"]["value"] == "357 уп."
    assert r["peak_sales"]["value"].startswith("64 – 161 – 265")
    assert c["conclusion"]["recommendation"] == dec["decision"]["action"]
    assert "Рекомендация" in card.to_text(c)


def test_unknown_molecule_gets_gaps_not_guesses():
    c = card.build({"display": "XYZ-1"})
    r = rows(c)
    assert all(r[k]["kind"] == "GAP" for k in ("moa", "efficacy", "substance", "orphan"))
    assert r["pool"]["value"] == "нет расчёта" and c["start"] == "данных нет"


def test_saved_store_value_overrides_default():
    store = {"C.moa": {"value": "новый текст", "source": "эксперт", "kind": "EXPERT"}}
    c = card.build({"display": "HMPL-306"}, store)
    assert rows(c)["moa"]["value"] == "новый текст"


def test_xlsx_layout_like_company_example():
    c = card.build({"display": "dalpiciclib", "synonyms": ["dalpiciclib"]})
    wb = load_workbook(io.BytesIO(card.to_xlsx(c)))
    ws = wb.active
    texts = [str(c.value or "") for row in ws.iter_rows() for c in row]
    assert texts[0] == "КАРТОЧКА ПРЕПАРАТА"
    assert any(t.startswith("7–12. Воронка пациентов") for t in texts)
    assert any(t.startswith("14в) Каналы закупок") for t in texts)
    assert any("17. Итоговое заключение" == t for t in texts)
    assert "Далпициклиб" in ws["A2"].value
    assert card.filename(c) == "Карточка_dalpiciclib.xlsx"


def test_word_dossier_includes_card_and_pipeline_molecule_gets_gaps():
    from docx import Document

    from radar import dossier_doc
    from radar import evidence as ev
    from radar.pipeline import run
    from tests.test_pipeline import TODAY, ct_study, snap
    r = run(snap([ct_study("NCT90000302", "Cardinib", conditions=["Breast Cancer"])]),
            today=TODAY, cache={})
    m = r["molecules"][0]
    res = ev.evaluate(m, {}, r["molecules"])
    c = card.build(m, {}, res)
    assert c["conclusion"]["recommendation"] == res["decision"]["action"]
    doc = Document(io.BytesIO(dossier_doc.build(m, snapshot_label="тест", pdm=res, drug_card=c)))
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = " ".join(cell.text for t in doc.tables for row in t.rows for cell in row.cells)
    assert "Карточка препарата" in text and "Преимущество МоД" in cells and "нет данных" in cells
