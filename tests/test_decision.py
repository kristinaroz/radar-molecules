"""Правило решения: три кандидата из досье и граничные случаи."""
import csv

import pytest

from radar import evidence
from radar.decision import decide


def _rows(path, key):
    return {r[key]: {"value": r["value"], "source": r.get("source", ""), "kind": r.get("kind", ""),
                     "note": r.get("note", "")} for r in csv.DictReader(open(path, encoding="utf-8"))}


def _eval(name, tracks, **mol_extra):
    st = _rows(f"data_import/{name}_evidence.csv", "key")
    man = _rows(f"data_import/{name}_manual.csv", "field")
    mol = {"trials": [], "manual": man, "track_scores": tracks, "in_russia": False,
           "approved_in": [], "max_phase": 3, "conditions": [], "display": name, **mol_extra}
    return evidence.evaluate(mol, st, []), mol, man, st


@pytest.mark.parametrize("name,tracks,action", [
    ("hmpl306", {"Лицензия": 87, "Субстанция": 40}, "Опцион на права до рандомизированных данных"),
    ("9mw2821", {"Лицензия": 80, "Дженерик": 30}, "Наблюдать до рандомизированных данных"),
    ("dalpiciclib", {"Лицензия": 60, "Субстанция": 55}, "Лицензию не брать; проверить трек «Субстанция»"),
])
def test_dossier_decisions(name, tracks, action):
    R, *_ = _eval(name, tracks)
    assert R["decision"]["action"] == action


def test_ratios_match_dossiers():
    for name, ratio in (("hmpl306", "3,9×"), ("9mw2821", "7,3×")):
        R, *_ = _eval(name, {"Лицензия": 80})
        assert any(s["value"].startswith(ratio) for s in R["decision"]["steps"])


def test_edge_cases():
    R, mol, man, st = _eval("hmpl306", {"Лицензия": 87, "Дженерик": 38}, in_russia=True)
    assert R["decision"]["action"].startswith("Лицензия невозможна") and R["decision"]["kind"] == "stop"
    st2 = {k: v for k, v in st.items() if not k.startswith("R.")}
    d = decide(mol | {"in_russia": False}, man, st2, R["P"], R["D"])
    assert d["action"] == "Посчитать выручку в РФ" and d["kind"] == "data"
    st3 = dict(st, **{"R.cost": {"value": "100000000000"}})
    d = decide(mol | {"in_russia": False}, man, st3, R["P"], R["D"])
    assert d["action"] == "Не брать"


def test_methodology_table_matches_rule():
    from radar import faq
    t = faq.decision_md()
    for x in ("3,9×", "7,3×", "61,4", "57,2", "опцион на права до рандомизированных данных"):
        assert x in t
