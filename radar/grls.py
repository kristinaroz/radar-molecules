"""Россия: сверка с ГРЛС по выгрузке реестра (Excel/CSV с grls.rosminzdrav.ru).

Кроме факта регистрации считает «конкурентов за молекулу» — сколько разных
держателей РУ уже зарегистрировали то же МНН (спецификация, блок 6).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .names import similar, skeleton_en, skeleton_ru

MATCH_THRESHOLD = 0.88


def _find_column(df: pd.DataFrame, *variants: str) -> str | None:
    for col in df.columns:
        low = str(col).lower()
        if any(v in low for v in variants):
            return col
    return None


def load_grls(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    reader = pd.read_csv if path.suffix.lower() == ".csv" else pd.read_excel
    for header_row in range(0, 6):
        df = reader(path, header=header_row)
        inn_col = _find_column(df, "мнн", "международное")
        if inn_col is not None:
            break
    else:
        raise ValueError("В файле не найдена колонка с МНН")
    trade_col = _find_column(df, "торгов")
    owner_col = _find_column(df, "владел", "держател", "заявител")
    out = pd.DataFrame({
        "inn_ru": df[inn_col].astype(str).str.strip(),
        "trade_name": df[trade_col].astype(str).str.strip() if trade_col else "",
        "owner": df[owner_col].astype(str).str.strip() if owner_col else "",
    })
    out = out[out["inn_ru"].ne("") & out["inn_ru"].ne("nan")]
    out = out.assign(inn_part=out["inn_ru"].str.split(r"\s*\+\s*|,\s*")).explode("inn_part")
    out["skeleton"] = out["inn_part"].map(skeleton_ru)
    return out.reset_index(drop=True)


def build_index(grls: pd.DataFrame) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for sk, g in grls.groupby("skeleton", sort=True):
        owners = sorted({o for o in g["owner"] if o and o != "nan"})
        index[sk] = {
            "inn_ru": g["inn_part"].iloc[0],
            "trade_names": sorted({t for t in g["trade_name"] if t and t != "nan"}),
            "n_owners": len(owners),
            "n_registrations": len(g),
            "owners": owners[:20],
        }
    return index


def match(synonyms: list[str], index: dict[str, dict] | None) -> dict:
    """Ищет молекулу в ГРЛС по любому из её названий."""
    if index is None:
        return {"in_russia": None, "grls_note": "нет выгрузки ГРЛС", "analogs": None,
                "grls": None}
    best, best_score = None, 0.0
    for name in synonyms:
        sk = skeleton_en(name)
        if not sk:
            continue
        if sk in index:
            best, best_score = sk, 1.0
            break
        for cand in index:
            if abs(len(cand) - len(sk)) > 4:
                continue
            score = similar(sk, cand)
            if score > best_score:
                best, best_score = cand, score
    if best is not None and best_score >= MATCH_THRESHOLD:
        rec = index[best]
        note = (f"{rec['inn_ru']}: {rec['n_owners']} держ. РУ, "
                f"{', '.join(rec['trade_names'][:4])}; сходство {best_score:.2f}")
        return {"in_russia": True, "grls_note": note, "analogs": rec["n_owners"] or
                rec["n_registrations"], "grls": rec}
    return {"in_russia": False, "grls_note": "в ГРЛС не найден", "analogs": 0, "grls": None}
