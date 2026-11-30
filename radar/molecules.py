"""Блок 2. Разрешение идентичности молекулы: одна молекула = одна строка.

Правила склейки по убыванию надёжности (каждое сработавшее пишется в merge_reason):
  1. совпал InChIKey (первый блок)        — из ручных данных или RDKit
  2. совпал вторичный ID реестра          — одно и то же исследование в двух реестрах
  3. синоним внутри одной записи          — код разработки и МНН в одной записи
  4. схожесть названий >= порога          — средняя надёжность, показывается эксперту
"""
from __future__ import annotations

from collections import defaultdict, Counter

from .events import max_phase
from .names import clean_name, is_biologic, is_cell_product, is_code_name, similar

FUZZY_THRESHOLD = 0.90


class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}
        self.reasons: dict[str, set[str]] = defaultdict(set)

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str, reason: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        lo, hi = sorted((ra, rb))      # детерминированный корень
        self.parent[hi] = lo
        self.reasons[lo] |= self.reasons.pop(hi, set()) | {reason}


def _trial_clusters(events: list[dict]) -> dict[str, str]:
    """Одно исследование в нескольких реестрах -> один кластер (повторы не считаются)."""
    uf = UnionFind()
    ids = {e["source_id"] for e in events if e["source_id"]}
    for e in events:
        if not e["source_id"]:
            continue
        uf.find(e["source_id"])
        for sid in e["secondary_ids"]:
            if sid in ids:
                uf.union(e["source_id"], sid, "вторичный ID")
    return {i: uf.find(i) for i in ids}


def resolve(events: list[dict], inchikeys: dict[str, str] | None = None,
            fuzzy: bool = True, synonym_links: dict[str, list[str]] | None = None) -> list[dict]:
    """Склеивает события в молекулы. Возвращает список молекул (словари)."""
    uf = UnionFind()
    inchikeys = {clean_name(k): v for k, v in (inchikeys or {}).items()}

    for e in events:
        if e.get("descriptive"):
            # «CD19 CAR-T» в разных исследованиях — разные продукты: не склеиваем по названию
            base = clean_name(e["molecule_raw"]) or e["molecule_raw"].lower()
            e["_key"] = f"{base} · {e['source_id']}"
            uf.find(e["_key"])
            continue
        names = [clean_name(e["molecule_raw"])] + [clean_name(s) for s in e["synonyms"]]
        names = [n for n in names if n]
        e["_key"] = names[0] if names else e["molecule_raw"].lower()
        uf.find(e["_key"])
        for n in names[1:]:
            uf.union(e["_key"], n, "синоним в записи")

    # вторичные ID: если в обеих записях одного исследования по одному препарату — склеиваем
    clusters = _trial_clusters(events)
    by_cluster: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for e in events:
        if e["source_id"]:
            by_cluster[clusters[e["source_id"]]][e["source_id"]].add(e["_key"])
    for trials in by_cluster.values():
        singles = [next(iter(keys)) for keys in trials.values() if len(keys) == 1]
        for k in singles[1:]:
            uf.union(singles[0], k, "вторичный ID")

    # InChIKey (первый блок = одно основание у разных солей)
    by_ik = defaultdict(list)
    for name, ik in inchikeys.items():
        if ik:
            by_ik[ik.split("-")[0]].append(name)
    for names in by_ik.values():
        for n in names[1:]:
            uf.union(names[0], n, "InChIKey")

    # синонимы из ChEMBL: код разработки и МНН из карточки базы
    present = set(uf.parent)
    for name, syns in sorted((synonym_links or {}).items()):
        if name not in present:
            continue
        for syn in syns:
            cs = clean_name(syn)
            if cs in present and cs != name:
                uf.union(name, cs, "синоним ChEMBL")

    # нечёткое сходство названий: только МНН-подобные названия, корзины по первым 3 буквам
    if fuzzy:
        roots = sorted({uf.find(e["_key"]) for e in events})
        buckets = defaultdict(list)
        for r in roots:
            if len(r) >= 6 and not is_code_name(r) and " " not in r:
                buckets[r[:3]].append(r)
        for group in buckets.values():
            for i, a in enumerate(group):
                for b in group[i + 1:]:
                    score = similar(a, b)
                    if score >= FUZZY_THRESHOLD:
                        uf.union(a, b, f"схожесть названий {score:.2f} — проверить")

    groups: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        groups[uf.find(e["_key"])].append(e)

    molecules = []
    for root in sorted(groups):             # явный цикл: не зависит от версии pandas
        evs = groups[root]
        clusters_here = {clusters.get(e["source_id"], e["source_id"]) for e in evs
                         if e["source_registry"] not in ("Drugs@FDA",)}
        names = sorted({clean_name(e["molecule_raw"]) for e in evs}
                       | {clean_name(s) for e in evs for s in e["synonyms"]} - {""})
        phases = sorted({e["phase"] for e in evs if e["phase"]})
        approvals = sorted({c for e in evs if e["event_type"] in ("approval", "new_indication")
                            for c in e["countries"]})
        negatives = [e for e in evs if e["negative"]]
        enrollments = [e["enrollment"] for e in evs if isinstance(e["enrollment"], int)]
        itypes = {e["intervention_type"] for e in evs if e["intervention_type"]}
        raw_counts: dict[str, int] = defaultdict(int)
        for e in evs:
            raw_counts[clean_name(e["molecule_raw"])] += 1
            for s in e["synonyms"]:
                if e["source_registry"] != "Drugs@FDA":   # у FDA синонимы — торговые марки
                    raw_counts[clean_name(s)] += 1
        classes = {e["sponsor_class"] for e in evs if e["sponsor_class"]}
        descriptive = all(e.get("descriptive") for e in evs)
        molecules.append({
            "molecule": root,
            "display": root if descriptive else _display_name(names, root, raw_counts),
            "descriptive": descriptive,
            # за продуктом только клиники и университеты — передавать по лицензии нечего
            "academic_only": bool(classes) and "INDUSTRY" not in classes,
            "intervention_texts": sorted({e.get("intervention_text", "") for e in evs} - {""})[:5],
            "synonyms": names,
            "merge_reason": sorted(uf.reasons.get(root, set())) or ["одно название"],
            "n_trials": len(clusters_here),
            "n_events": len(evs),
            "registries": sorted({e["source_registry"] for e in evs}),
            "source_ids": sorted({e["source_id"] for e in evs if e["source_id"]}),
            "countries": sorted({c for e in evs for c in e["countries"]}),
            "phases": phases,
            "max_phase": max((max_phase(p) for p in phases), default=0),
            "conditions": sorted({c for e in evs for c in e["condition"]}),
            "sponsors": sorted({e["sponsor"] for e in evs if e["sponsor"]}),
            "sponsor_counts": dict(Counter(e["sponsor"] for e in evs if e["sponsor"])),
            "industry_sponsors": sorted({e["sponsor"] for e in evs
                                        if e["sponsor"] and e.get("sponsor_class") == "INDUSTRY"}),
            "sponsor_sites": list({(x := e["sponsor_site"])["city"]: x
                                   for e in evs if e.get("sponsor_site")}.values()),
            "industry": any(e["sponsor_class"] == "INDUSTRY" for e in evs),
            "event_types": sorted({e["event_type"] for e in evs}),
            "events": sorted({e["event_label"] for e in evs}),
            "has_results": any(e["event_type"] == "results" or e["has_results"] for e in evs),
            "has_new": any(e["event_type"] in ("new_trial", "start") for e in evs),
            "approved_in": approvals,
            "new_indication": any(e["event_type"] == "new_indication" for e in evs),
            "negatives": sorted({(e["event_type"], e["source_id"], e["why_stopped"] or "")
                                 for e in negatives}),
            "randomized": any(e["randomized"] for e in evs),
            "max_enrollment": max(enrollments, default=None),
            "intervention_types": sorted(itypes),
            "is_cell": any(is_cell_product(e["molecule_raw"], e["intervention_type"]) for e in evs),
            "is_biologic": any(is_biologic(e["molecule_raw"], e["intervention_type"])
                               for e in evs),
            "last_event_date": max((e["event_date"] for e in evs if e["event_date"]),
                                   default=None),
            "trials": sorted(({"id": e["source_id"], "registry": e["source_registry"],
                               "phase": e["phase"], "event": e["event_label"],
                               "date": e["event_date"], "status": e["status"],
                               "enrollment": e["enrollment"], "randomized": e["randomized"],
                               "design_model": e.get("design_model", ""),
                               "masking": e.get("masking", ""),
                               "primary_outcome": e.get("primary_outcome", ""),
                               "has_results": e.get("has_results", False),
                               "title": e["title"], "url": e["url"]} for e in evs),
                             key=lambda t: (t["date"] or "", t["id"]), reverse=True),
        })
    return molecules


def _display_name(names: list[str], root: str, counts: dict[str, int]) -> str:
    """Показываем МНН, а не код разработки и не торговую марку: из названий-не-кодов
    берём то, что чаще всего стоит в записях как название препарата."""
    inn = [n for n in names if not is_code_name(n) and " " not in n and counts.get(n, 0) > 0]
    if not inn:
        return names[0] if names else root
    return sorted(inn, key=lambda n: (-counts[n], n))[0]
