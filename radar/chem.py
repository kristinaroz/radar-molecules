"""Блок 4. Химико-технологический модуль: «можем ли мы это произвести и на какой линии».

Правила Липински и Веббера — классификатор типа молекулы (кандидат в таблетку или нет),
а не оценка качества. Два пути получить дескрипторы:
  1. RDKit по SMILES (точнее, считает кольца и стереоцентры сам);
  2. без RDKit — готовые свойства PubChem или ChEMBL (масса, logP, доноры/акцепторы,
     TPSA, вращаемые связи, стереоцентры), их подтягивает автозаполнение.
"""
from __future__ import annotations

import re

try:
    from rdkit import Chem
    from rdkit.Chem import Crippen, Descriptors, Lipinski, rdMolDescriptors
    HAS_RDKIT = True
except ImportError:
    HAS_RDKIT = False

EXOTIC = {"B", "Pt", "Se", "Tc", "Lu", "Ra", "Ac", "Ga", "Y", "Gd"}


def _flags(d: dict) -> dict:
    lip = sum([d["mw"] > 500, (d["logp"] or 0) > 5, (d["hbd"] or 0) > 5, (d["hba"] or 0) > 10])
    veb = sum([(d["tpsa"] or 0) > 140, (d["rot_bonds"] or 0) > 10])
    exotic = sorted(set(d["elements"]) & EXOTIC)
    d.update({"lipinski_violations": lip, "veber_violations": veb, "exotic_elements": exotic,
              "oral_small_molecule": d["mw"] <= 1000 and lip <= 1 and veb == 0 and not exotic,
              "not_chemical_synthesis": d["mw"] > 1000})
    return d


def describe(smiles: str | None) -> dict | None:
    """Дескрипторы через RDKit. None — нет SMILES или RDKit."""
    if not smiles or not HAS_RDKIT:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return _flags({
        "mw": round(Descriptors.MolWt(mol), 1), "logp": round(Crippen.MolLogP(mol), 2),
        "hbd": Lipinski.NumHDonors(mol), "hba": Lipinski.NumHAcceptors(mol),
        "tpsa": round(rdMolDescriptors.CalcTPSA(mol), 1),
        "rot_bonds": Lipinski.NumRotatableBonds(mol),
        "stereocentres": len(Chem.FindMolChiralCenters(mol, includeUnassigned=True)),
        "rings": rdMolDescriptors.CalcNumRings(mol),
        "elements": sorted({a.GetSymbol() for a in mol.GetAtoms()}),
        "inchikey": Chem.MolToInchiKey(mol), "method": "RDKit по SMILES",
    })


def describe_from_record(rec: dict | None) -> dict | None:
    """Дескрипторы из готовых свойств PubChem (приоритет) или ChEMBL — без RDKit."""
    if not rec:
        return None
    pc, ch = rec.get("pubchem_props") or {}, rec.get("chembl_props") or {}
    mw = pc.get("MolecularWeight") or ch.get("full_mwt")
    if not mw:
        return None
    formula = pc.get("MolecularFormula") or ch.get("full_molformula") or ""
    num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
    return _flags({
        "mw": round(float(mw), 1), "logp": num(pc.get("XLogP", ch.get("alogp"))),
        "hbd": num(pc.get("HBondDonorCount", ch.get("hbd"))),
        "hba": num(pc.get("HBondAcceptorCount", ch.get("hba"))),
        "tpsa": num(pc.get("TPSA", ch.get("psa"))),
        "rot_bonds": num(pc.get("RotatableBondCount", ch.get("rtb"))),
        "stereocentres": int(pc["AtomStereoCount"]) if pc.get("AtomStereoCount") is not None
        else None,
        "rings": None,
        "elements": sorted(set(re.findall(r"[A-Z][a-z]?", formula))),
        "inchikey": rec.get("inchikey"),
        "method": "свойства " + ("PubChem" if pc else "ChEMBL") + " (без RDKit)",
    })


def synthesis_points(desc: dict, max_points: int) -> tuple[float, str]:
    """Грубая оценка синтезируемости по стереоцентрам, кольцам и элементам."""
    if desc["exotic_elements"] or desc["not_chemical_synthesis"]:
        return 0, f"вне текущих возможностей ({', '.join(desc['exotic_elements']) or 'MW>1000'})"
    s, r = desc["stereocentres"], desc["rings"]
    if s is None:
        return round(max_points * 0.5, 1), "число стереоцентров неизвестно — средняя оценка"
    share = 1.0 if s <= 1 else 0.67 if s <= 3 else 0.33 if s <= 5 else 0.1
    if r is not None and r > 5:
        share *= 0.7
    rings = f", колец {r}" if r is not None else ""
    return round(max_points * share, 1), f"стереоцентров {s}{rings}"
