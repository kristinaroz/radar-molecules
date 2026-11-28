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
html { font-size: 18px; }
.block-container { padding-top: 2rem; padding-bottom: 3rem; max-width: 1180px; }
h1, h2, h3 { color: #26313D; letter-spacing: -0.01em; }
p, li, label, .stMarkdown { line-height: 1.6; }
[data-testid="stSidebar"] { background: #F4F6F8; border-right: 1px solid #E6EAEE; }
[data-testid="stSidebar"] * { font-size: 0.95rem; }
button[data-baseweb="tab"] p { font-size: 1rem; }

.hero { padding: 6px 0 18px 0; margin-bottom: 8px; border-bottom: 1px solid #E6EAEE; }
.hero h1 { font-size: 1.75rem; font-weight: 600; margin: 0; }
.hero p { margin: 4px 0 0 0; color: #6A7684; font-size: 1rem; }

.kpi { background: #FFFFFF; border: 1px solid #E6EAEE; border-radius: 16px;
       padding: 14px 16px; height: 100%; }
.kpi .l { font-size: 0.82rem; color: #6A7684; }
.kpi .v { font-size: 1.6rem; font-weight: 600; color: #26313D; margin-top: 2px; }

.card { background: #FFFFFF; border: 1px solid #E6EAEE; border-radius: 18px;
        padding: 18px 20px; margin-bottom: 12px; }
.card .top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.card .rank { color: #9AA4AF; font-size: 0.95rem; width: 22px; }
.card .name { font-size: 1.2rem; font-weight: 600; color: #26313D; }
.card .score { margin-left: auto; font-size: 1.6rem; font-weight: 600; color: #3B6A96; }
.card .why { font-size: 0.92rem; color: #5A6573; margin-top: 8px; }
.bar { height: 6px; background: #EDF1F5; border-radius: 4px; margin-top: 12px; }
.bar > div { height: 6px; background: #9DB6CE; border-radius: 4px; }

.badge { display: inline-block; padding: 3px 11px; border-radius: 999px; font-size: 0.82rem;
         font-weight: 500; margin-right: 4px; }
.chip { display: inline-block; padding: 2px 9px; border-radius: 8px; font-size: 0.8rem;
        background: #F3F5F7; color: #5A6573; margin-right: 4px; }
.chip.neg { background: #F9ECEC; color: #8E3434; }
.section-title { font-size: 1.15rem; font-weight: 600; margin: 18px 0 8px; color: #26313D; }
.soft { color: #6A7684; font-size: 0.92rem; }

table.crit { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
table.crit td { padding: 10px 8px; border-bottom: 1px solid #EEF1F4; vertical-align: top; }
table.crit td.pts { white-space: nowrap; }
table.crit .src { color: #8A94A0; font-size: 0.82rem; }
table.crit .hint { color: #8A6214; font-size: 0.82rem; }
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
            f'<div class="bar"><div style="width:{max(2, m["score"])}%"></div></div>'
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
