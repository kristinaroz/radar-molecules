"""Оформление: спокойная светлая тема, один приглушённый синий акцент, крупный шрифт.
Цвет используется только там, где он что-то значит (статус данных, штрафы)."""
from __future__ import annotations

import html

ACCENT = "#3B6A96"
NEUTRAL_BADGE = ("#EEF2F6", "#2F4A66")
STATUS_COLORS = {"данные": ("#EAF3EC", "#2D6A3E"), "наблюдение": ("#EAF3EC", "#2D6A3E"),
                 "оценка": ("#FBF3E4", "#8A6214"), "нет данных": ("#F9ECEC", "#8E3434"),
                 "перераспределён": ("#F0F1F3", "#5C6470")}

CSS = """
<style>
html { font-size: 19px; }
.stMarkdown p, .stMarkdown li { font-size: 1rem; }
[data-testid="stExpander"] summary p { font-size: 1rem; font-weight: 600; color: #26313D; }
.block-container { padding-top: 2rem; padding-bottom: 3rem; max-width: 1240px; }
h1, h2, h3 { color: #26313D; letter-spacing: -0.01em; }
p, li, label, .stMarkdown { line-height: 1.6; }
[data-testid="stSidebar"] { background: #F4F6F8; border-right: 1px solid #E6EAEE; }
[data-testid="stSidebar"] * { font-size: 0.95rem; }
button[data-baseweb="tab"] p { font-size: 1.05rem; font-weight: 500; }

.hero { padding: 6px 0 18px 0; margin-bottom: 8px; border-bottom: 1px solid #E6EAEE; }
.hero h1 { font-size: 1.75rem; font-weight: 600; margin: 0; }
.hero p { margin: 4px 0 0 0; color: #6A7684; font-size: 1rem; }

.kpi { background: #FFFFFF; border: 1px solid #E6EAEE; border-radius: 16px;
       padding: 14px 16px; height: 100%; }
.kpi .l { font-size: 0.85rem; color: #6A7684; }
.kpi .v { font-size: 1.6rem; font-weight: 600; color: #26313D; margin-top: 2px; }

.card { background: #FFFFFF; border: 1px solid #E6EAEE; border-radius: 16px;
        padding: 18px 20px; margin-bottom: 12px; }
.card .top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.card .rank { color: #9AA4AF; font-size: 0.95rem; width: 22px; }
.card .name { font-size: 1.25rem; font-weight: 700; color: #1F2A36; }
.card .score { margin-left: auto; font-size: 1.6rem; font-weight: 600; color: #3B6A96; }
.card .why { font-size: 0.92rem; color: #5A6573; margin-top: 8px; }
.bar { height: 6px; background: #EDF1F5; border-radius: 4px; margin-top: 12px; }
.bar > div { height: 6px; background: #9DB6CE; border-radius: 4px; }

.badge { display: inline-block; padding: 3px 11px; border-radius: 999px; font-size: 0.85rem;
         font-weight: 500; margin-right: 4px; }
.chip { display: inline-block; padding: 2px 9px; border-radius: 8px; font-size: 0.85rem;
        background: #F3F5F7; color: #5A6573; margin-right: 4px; }
.chip.neg { background: #F9ECEC; color: #8E3434; }
.section-title { font-size: 1.2rem; font-weight: 600; margin: 26px 0 10px; color: #26313D; }
.intro { color: #4A5664; font-size: 1rem; margin: 4px 0 14px; max-width: 900px; }
.soft { color: #6A7684; font-size: 0.95rem; }

table.crit { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
table.crit td { padding: 10px 8px; border-bottom: 1px solid #EEF1F4; vertical-align: top; }
table.crit td.pts { white-space: nowrap; }
table.crit .src { color: #8A94A0; font-size: 0.85rem; }
table.crit .hint { color: #8A6214; font-size: 0.85rem; }
</style>
"""


def esc(s) -> str:
    return html.escape(str(s))


def badge(text: str, colors: tuple[str, str] | None = None) -> str:
    bg, fg = colors or NEUTRAL_BADGE
    return f'<span class="badge" style="background:{bg};color:{fg}">{esc(text)}</span>'


def status_badge(status: str) -> str:
    return badge(status, STATUS_COLORS.get(status))


def hero(title: str, subtitle: str) -> str:
    return f'<div class="hero"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>'


def kpi(label: str, value) -> str:
    return f'<div class="kpi"><div class="l">{esc(label)}</div><div class="v">{esc(value)}</div></div>'


def candidate_card(rank: int, m: dict) -> str:
    chips = "".join(f'<span class="chip">{esc(a)}</span>' for a in m["areas"])
    chips += "".join(f'<span class="chip">{esc(c)}</span>' for c in m["countries"]
                     if c in ("США", "Япония", "Китай"))
    if m["penalties"]:
        chips += '<span class="chip neg">отрицательные события</span>'
    if m.get("academic_only"):
        chips += '<span class="chip">академическое</span>'
    if m.get("hidden_reason"):
        chips += f'<span class="chip">{esc(m["hidden_reason"])}</span>'
    mech = f'<div class="why">{esc(m["mechanism"])}</div>' if m.get("mechanism") else ""
    return (f'<div class="card"><div class="top"><span class="rank">{rank}</span>'
            f'<span class="name">{esc(m["display"])}</span>{badge(m["best_track_name"])}{chips}'
            f'<span class="score">{m["score"]:g}</span></div>{mech}'
            f'{score_bar(m, legend=False, mini=True)}'
            f'<div class="why">{esc(m["why"])} · полнота данных {m["completeness"]}%</div></div>')


def criteria_table(criteria: list[dict]) -> str:
    rows = []
    for c in criteria:
        src = f'<div class="src">Источник: {esc(c.get("source", ""))}</div>' if c.get("source") else ""
        hint = f'<div class="hint">Как заполнить: {esc(c["hint"])}</div>' if c.get("hint") else ""
        rows.append(f"<tr><td><b>{esc(c['criterion'])}</b>{src}</td>"
                    f"<td class='pts'><b>{c['points']:g}</b> / {c['max']}</td>"
                    f"<td>{status_badge(c['status'])}</td>"
                    f"<td>{esc(c['detail'])}{hint}</td></tr>")
    return f"<table class='crit'>{''.join(rows)}</table>"


# Схема «как устроен радар» для st.graphviz_chart: нейтральные цвета, один акцент.
DIAGRAM = """
digraph radar {
  rankdir=LR; bgcolor="transparent"; nodesep=0.25; ranksep=0.5;
  node [shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#C9D3DD",
        fontname="Helvetica", fontsize=12, fontcolor="#26313D", margin="0.18,0.10"];
  edge [color="#9AA8B6", arrowsize=0.7];

  subgraph cluster_src { label="1. Источники"; fontname="Helvetica"; fontsize=12;
    fontcolor="#6A7684"; color="#E1E6EB"; style="rounded";
    us [label="США\\nClinicalTrials.gov\\nDrugs@FDA"];
    jp [label="Япония\\njRCT, JPRN\\n(через WHO ICTRP)"];
    cn [label="Китай\\nChiCTR, CDE\\n(через WHO ICTRP)"];
  }
  ev [label="2. События\\nединый формат,\\nтри даты"];
  mol [label="3. Молекулы\\nсклейка названий:\\nкод = МНН = бренд"];
  subgraph cluster_add { label="4. Дополнение"; fontname="Helvetica"; fontsize=12;
    fontcolor="#6A7684"; color="#E1E6EB"; style="rounded";
    auto [label="ChEMBL, PubChem\\nструктура, механизм,\\nпоказания"];
    ru [label="Россия\\nГРЛС, патенты,\\nзакупки"];
    man [label="Ручные данные\\nс источником\\nи датой"];
  }
  tr [label="5. Четыре трека\\nДженерик · Лицензия\\nСубстанция · Клеточный"];
  sc [label="6. Итоговый балл\\n+ бонус за область\\n− штрафы", fillcolor="#EAF0F6", color="#3B6A96"];
  out [label="7. Выпуск, досье,\\nрасчёт по РФ,\\nTelegram"];

  us -> ev; jp -> ev; cn -> ev; ev -> mol; mol -> tr;
  auto -> tr; ru -> tr; man -> tr; tr -> sc; sc -> out;
}
"""


# ---------------------------------------------------------------- полоска балла
SEGMENT_COLORS = ["#3B6A96", "#6F95BA", "#9DB6CE", "#7FA59B", "#C2B27E"]
CSS_EXTRA = """
<style>
.sbar { display: flex; height: 14px; border-radius: 7px; overflow: hidden; background: #EDF1F5;
        margin-top: 10px; }
.sbar > div { height: 14px; }
.sbar.mini { height: 8px; border-radius: 4px; margin-top: 12px; }
.sbar.mini > div { height: 8px; }
.slegend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px; font-size: 0.85rem;
           color: #5A6573; }
.slegend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px;
             margin-right: 5px; vertical-align: -1px; }
.tor { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
.tor td { padding: 5px 6px; vertical-align: middle; }
.tor .lab { width: 26%; color: #26313D; }
.tor .side { width: 37%; }
.tor .neg { display: flex; justify-content: flex-end; align-items: center; gap: 6px; }
.tor .pos { display: flex; justify-content: flex-start; align-items: center; gap: 6px; }
.tor .b { height: 14px; border-radius: 3px; }
.tor .v { font-size: 0.85rem; color: #6A7684; white-space: nowrap; }
.tor .mid { border-left: 1px solid #C9D3DD; }
.flip { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.flip td, .flip th { padding: 8px 8px; border-bottom: 1px solid #EEF1F4; text-align: left; }
.flip th { color: #6A7684; font-weight: 500; font-size: 0.85rem; }
.cmp { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.cmp td { padding: 8px 8px; border-bottom: 1px solid #EEF1F4; vertical-align: top; width: 40%; }
.cmp td.k { width: 20%; color: #6A7684; font-size: 0.85rem; }
.cmp td.win { background: #F3F7FB; }
.links a { display: inline-block; margin: 0 8px 6px 0; padding: 4px 10px; border-radius: 8px;
           background: #F3F5F7; color: #2F4A66; text-decoration: none; font-size: 0.85rem; }
.links .g { font-size: 0.85rem; color: #8A94A0; margin: 6px 0 4px; }
</style>
"""


def score_bar(m: dict, track_key: str | None = None, legend: bool = True, mini: bool = False) -> str:
    """Цветная полоска: сколько баллов дал каждый критерий трека, плюс бонус за область.
    Сумма сегментов = балл трека (с учётом перераспределения веса)."""
    tr = m["tracks"][track_key or m["best_track"]]
    active = [c for c in tr["criteria"] if c["status"] != "перераспределён"]
    active_max = sum(c["max"] for c in active) or 1
    segs, leg = [], []
    for i, c in enumerate(tr["criteria"]):
        color = SEGMENT_COLORS[i % len(SEGMENT_COLORS)]
        if c["status"] == "перераспределён":
            leg.append(f'<span><i style="background:#E3E7EB"></i>{esc(c["criterion"])}: '
                       f'вес перераспределён</span>')
            continue
        w = c["points"] * 100 / active_max
        if w > 0:
            segs.append(f'<div title="{esc(c["criterion"])}: {w:.1f}" '
                        f'style="width:{w:.2f}%;background:{color}"></div>')
        leg.append(f'<span><i style="background:{color}"></i>{esc(c["criterion"])} '
                   f'<b>{w:.0f}</b></span>')
    is_best = track_key in (None, m["best_track"])
    bonus = m.get("bonus", 0) if is_best else 0
    if bonus:
        room = max(0.0, 100 - tr["score"])
        segs.append(f'<div title="бонус {bonus}" style="width:{min(bonus, room):.2f}%;'
                    f'background:repeating-linear-gradient(45deg,#D7E2EC,#D7E2EC 4px,#EEF3F7 4px,'
                    f'#EEF3F7 8px)"></div>')
        leg.append(f'<span><i style="background:#D7E2EC"></i>бонус за область <b>+{bonus}</b></span>')
    for n, p in (m.get("penalties", []) if is_best else []):
        leg.append(f'<span style="color:#8E3434">−{p} {esc(n)}</span>')
    cls = "sbar mini" if mini else "sbar"
    out = f'<div class="{cls}">{"".join(segs)}</div>'
    if legend:
        out += f'<div class="slegend">{"".join(leg)}</div>'
    return out


def tornado(rows: list[dict]) -> str:
    """Какое допущение сильнее всего двигает выручку за окно продаж (в млн ₽)."""
    scale = max([abs(r["low"]) for r in rows] + [abs(r["high"]) for r in rows] + [1])
    trs = []
    for r in rows:
        def bar(v, color):
            w = abs(v) * 100 / scale
            return f'<div class="b" style="width:{w:.1f}%;background:{color}"></div>'
        lo, hi = r["low"], r["high"]
        left_v, right_v = (lo, hi) if lo <= hi else (hi, lo)
        left_l, right_l = (r["low_label"], r["high_label"]) if lo <= hi else (r["high_label"], r["low_label"])
        trs.append(
            f'<tr><td class="lab">{esc(r["label"])}</td>'
            f'<td class="side"><div class="neg"><span class="v">{esc(left_l)}: '
            f'{left_v / 1e6:+.0f} млн'.replace('-', '−') + f'</span>{bar(left_v, "#D9A5A5")}</div></td>'
            f'<td class="side mid"><div class="pos">{bar(right_v, "#9DB6CE")}'
            f'<span class="v">{esc(right_l)}: ' + f'{right_v / 1e6:+.0f}'.replace('-', '−') + ' млн</span></div></td></tr>')
    return f'<table class="tor">{"".join(trs)}</table>'


def links_block(links: list[dict]) -> str:
    out, group = [], None
    for ln in links:
        if ln["group"] != group:
            group = ln["group"]
            out.append(f'<div class="g">{esc(group)}</div>')
        out.append(f'<a href="{esc(ln["url"])}" target="_blank" rel="noopener">{esc(ln["label"])}</a>')
    return f'<div class="links">{"".join(out)}</div>'


# ===================================================================== шкалы P · D · M
CSS_EVIDENCE = """
<style>
.scale { background:#FFF; border:1px solid #E6EAEE; border-radius:16px; padding:16px 18px; height:100%; }
.scale .t { font-size:0.85rem; color:#6A7684; }
.scale .v { font-size:1.7rem; font-weight:700; color:#1F2A36; margin-top:2px; }
.scale .v small { font-size:0.9rem; font-weight:500; color:#6A7684; }
.scale .m { font-size:0.85rem; color:#5A6573; margin-top:6px; line-height:1.5; }
.ibar { position:relative; height:12px; background:#EDF1F5; border-radius:6px; margin-top:12px; }
.ibar .r { position:absolute; top:0; height:12px; background:#9DB6CE; border-radius:6px; }
.ibar .p { position:absolute; top:-3px; width:3px; height:18px; background:#1F2A36; border-radius:2px; }
.ibar .c { position:absolute; top:-3px; width:1px; height:18px; background:#C26A3D; opacity:.7; }
.iaxis { display:flex; justify-content:space-between; font-size:0.85rem; color:#9AA4AF; margin-top:3px; }
.rec { border-radius:16px; padding:16px 20px; margin:12px 0; }
.rec .h { font-size:1.2rem; font-weight:700; }
.rec ul { margin:6px 0 0 0; padding-left:20px; font-size:0.9rem; }
.st { display:inline-block; padding:1px 8px; border-radius:7px; font-size:0.85rem; }
</style>
"""
STATUS_STYLE = {"FACT": ("#E6F2EA", "#2E6B45"), "CALCULATED": ("#E6EEF7", "#2F4A66"),
                "PROXY": ("#FBF1E1", "#8A6214"), "FORECAST": ("#EFEAF7", "#5B3F8A"),
                "MISSING": ("#F3F5F7", "#8A94A0"), "NOT_APPLICABLE": ("#F3F5F7", "#8A94A0"),
                "CONFLICT": ("#F9ECEC", "#8E3434"), "REGISTRY": ("#E6F2EA", "#2E6B45"),
                "BOUNDED": ("#E6EEF7", "#2F4A66"), "EXPERT": ("#FBF1E1", "#8A6214"),
                "EXTERNAL": ("#EFEAF7", "#5B3F8A")}


def status_chip(status: str, label: str) -> str:
    bg, fg = STATUS_STYLE.get(status, ("#F3F5F7", "#5A6573"))
    return f'<span class="st" style="background:{bg};color:{fg}">{esc(label)}</span>'


def interval_bar(lo, hi, point=None, cuts=()) -> str:
    if lo is None or hi is None:
        return '<div class="ibar"></div><div class="iaxis"><span>0</span><span>100</span></div>'
    w = max(hi - lo, 1.2)
    out = f'<div class="ibar"><div class="r" style="left:{lo:.1f}%;width:{w:.1f}%"></div>'
    for c in cuts:
        out += f'<div class="c" style="left:{c}%"></div>'
    if point is not None:
        out += f'<div class="p" style="left:calc({point:.1f}% - 1px)"></div>'
    return out + '</div><div class="iaxis"><span>0</span><span>100</span></div>'


def fnum(v, nd=1) -> str:
    return "—" if v is None else f"{v:.{nd}f}".replace(".", ",")


def scale_card(title: str, point, lo, hi, lines: list[str], cuts=(), note: str = "",
               approx=None) -> str:
    if point is not None:
        val = f"{fnum(point)} <small>/ 100</small>"
    elif approx is not None:
        val = f"≈ {fnum(approx)} <small>/ 100 · {fnum(lo, 0)}–{fnum(hi, 0)}</small>"
    else:
        val = "нет оценки <small>— диапазон 0–100</small>"
    rng = f"диапазон {fnum(lo)}–{fnum(hi)}" if lo is not None else "диапазон 0–100: не оценено"
    body = "<br>".join([rng] + lines)
    return (f'<div class="scale"><div class="t">{esc(title)}</div><div class="v">{val}</div>'
            f'{interval_bar(lo, hi, point if point is not None else approx, cuts)}<div class="m">{body}'
            + (f'<br><span style="color:#8A6214">{esc(note)}</span>' if note else "")
            + "</div></div>")


def rec_card(rec: dict) -> str:
    blocked = rec["category"].startswith("Экспертная")
    bg, fg = ("#FBF1E1", "#6B4A0E") if blocked else ("#E6EEF7", "#1F3A57")
    items = rec["reasons"] + rec.get("market_flags", [])
    sub = []
    if rec.get("p_cat"):
        sub.append(f"перспективность: {rec['p_cat'].lower()}")
    if rec.get("d_cat"):
        sub.append(f"достоверность: {rec['d_cat'].lower()}")
    if rec.get("market"):
        sub.append(f"рынок РФ: {rec['market']}")
    pre = "предварительно, без допуска к рейтингу — " if blocked and sub else ""
    return (f'<div class="rec" style="background:{bg};color:{fg}"><div class="h">'
            f'{esc(rec["category"])}</div>'
            + (f'<div style="font-size:0.9rem;margin-top:4px">{esc(pre + " · ".join(sub))}</div>' if sub else "")
            + ("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ul>" if items else "")
            + "</div>")


DECISION_STYLE = {"take": ("#E6F2EA", "#1F5A30"), "option": ("#E6EEF7", "#1F3A57"),
                  "watch": ("#FBF1E1", "#6B4A0E"), "stop": ("#F3F5F7", "#38434F"),
                  "data": ("#FBF1E1", "#6B4A0E")}


def decision_card(dec: dict) -> str:
    """Решение по правилу radar/decision.py и путь проверок до него."""
    bg, fg = DECISION_STYLE.get(dec["kind"], DECISION_STYLE["data"])
    mark = {True: "✓", False: "✗", None: "?"}
    rows = "".join(
        f"<tr><td style='width:28px;font-weight:700'>{mark[s['passed']]}</td>"
        f"<td>{esc(s['check'])}</td><td class='soft'>{esc(s['value'])}</td></tr>"
        for s in dec["steps"])
    return (f'<div class="rec" style="background:{bg};color:{fg}"><div class="h">'
            f'{esc(dec["action"])}</div><div style="font-size:0.95rem;margin-top:4px">'
            f'{esc(dec["why"])}</div></div>'
            f"<table class='flip' style='margin-top:6px'>{rows}</table>")


def items_table(items, status_ru: dict) -> str:
    rows = []
    for it in items:
        if it.score is not None and it.lo is not None:
            v = f"{fnum(it.score, 0)} [{fnum(it.lo, 0)}; {fnum(it.hi, 0)}]"
        elif it.score is not None:
            v = fnum(it.score, 0)
        elif it.lo is not None:
            v = f"[{fnum(it.lo, 0)}; {fnum(it.hi, 0)}]"
        else:
            v = "—"
        src = esc(" · ".join(x for x in (it.source, "подставлено кодом" if it.auto else "") if x))
        rows.append(f"<tr><td><b>{esc(it.id)}</b> {esc(it.label)}</td>"
                    f"<td style='white-space:nowrap'>{fnum(it.weight, 0) if it.weight >= 1 else f'{it.weight:.2f}'}</td><td>{v}</td>"
                    f"<td>{status_chip(it.status, status_ru.get(it.status, it.status))}</td>"
                    f"<td class='soft'>{src}<br>{esc(it.note)}</td></tr>")
    return ("<table class='flip'><tr><th>Подкритерий</th><th>Вес</th><th>Балл</th>"
            "<th>Статус</th><th>Источник и комментарий</th></tr>" + "".join(rows) + "</table>")
