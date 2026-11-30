"""Переносит данные досье в ручные данные и оценки P·D·M сайта (с записью в журнал).

    python data_import/apply.py HMPL-306 data_import/hmpl306_manual.csv data_import/hmpl306_evidence.csv
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from radar import evidence_store, manual  # noqa: E402

name, man_csv, ev_csv = sys.argv[1], sys.argv[2], sys.argv[3]
m = pd.read_csv(man_csv, dtype=str).fillna("")
n1 = sum(manual.set_value(name, r.field, r.value, source=r.source, kind=r.kind) for r in m.itertuples())
e = pd.read_csv(ev_csv, dtype=str).fillna("")
n2 = evidence_store.set_values(name, {r.key: {"value": r.value, "source": r.source, "kind": r.kind,
                                             "note": r.note} for r in e.itertuples()})
print(f"{name}: ручных правок {n1}, оценок P·D·M {n2}")
