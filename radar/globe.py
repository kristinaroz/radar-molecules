"""Реалистичный 3D-глобус внизу сайта: точки — города, где разработаны молекулы.

Красная точка — там разработан кандидат из топ-5, жёлтая — другие молекулы среза.
Высота столбика — сколько молекул из этого города. Клик по точке открывает карточку:
компания, молекулы с баллами, треком и фазой, откуда известен город, ссылка на исследование.

Рисуется в браузере библиотекой globe.gl (WebGL, снимок Земли NASA Blue Marble с рельефом).
Библиотека и текстуры грузятся с cdn.jsdelivr.net. Если CDN недоступен или WebGL выключен,
включается запасной глобус на canvas (assets/js: d3-geo) — те же точки и карточки."""
from __future__ import annotations

import json
from pathlib import Path

JS_DIR = Path(__file__).resolve().parent.parent / "assets" / "js"
CDN = "https://cdn.jsdelivr.net/npm"
GLOBE_JS = f"{CDN}/globe.gl@2"
TEXTURES = {"earth": f"{CDN}/three-globe/example/img/earth-blue-marble.jpg",
            "bump": f"{CDN}/three-globe/example/img/earth-topology.png",
            "sky": f"{CDN}/three-globe/example/img/night-sky.png"}
LAND_URL = f"{CDN}/world-atlas@2/land-110m.json"
RED, YELLOW = "#FF5A5A", "#F2C14E"


def points(molecules: list[dict], top_n: int = 5, limit: int = 400) -> list[dict]:
    """Точки глобуса по городам разработчиков."""
    from .places import CAPITALS, CITIES
    visible = [m for m in molecules if not m.get("hidden_reason")][:limit]
    top = {m["display"] for m in visible[:top_n]}
    by: dict[tuple, dict] = {}
    for m in visible:
        d = dict(m.get("developer") or {})
        if (d.get("lat") is None or not d.get("city")) and m["display"] in top:
            # кандидат из топ-5 должен быть на глобусе всегда: если город не известен,
            # ставим точку в столице страны разработчика и честно пишем об этом
            cap = CAPITALS.get(d.get("country") or m.get("developer_country") or "")
            if cap:
                ru, country, lat, lon = CITIES[cap]
                d.update(city=ru, country=country, lat=lat, lon=lon, kind="оценка",
                         basis=(d.get("basis") or "") + " · город не определён — точка в столице")
        if d.get("lat") is None or d.get("lon") is None or not d.get("city"):
            continue
        key = (d["city"], d["country"])
        p = by.setdefault(key, {"city": d["city"], "country": d["country"],
                                "lat": round(float(d["lat"]), 3), "lon": round(float(d["lon"]), 3),
                                "n": 0, "top": False, "companies": [], "mols": []})
        p["n"] += 1
        p["top"] |= m["display"] in top
        p["n_top"] = p.get("n_top", 0) + (m["display"] in top)
        if d.get("company") and d["company"] not in p["companies"]:
            p["companies"].append(d["company"])
        p["mols"].append({
            "name": m["display"], "score": m["score"], "track": m["best_track_name"],
            "phase": m["max_phase"] or "—", "trials": m["n_trials"],
            "areas": ", ".join(m.get("areas", [])), "top": m["display"] in top,
            "company": d.get("company", ""), "basis": d.get("basis", ""), "kind": d.get("kind", ""),
            "url": (m.get("trials") or [{}])[0].get("url", "")})
    out = []
    for p in by.values():
        p["mols"].sort(key=lambda x: (-x["score"], x["name"]))
        p["mols"] = p["mols"][:15]
        p["color"] = RED if p["top"] else YELLOW
        out.append(p)
    return sorted(out, key=lambda p: (not p["top"], -p["n"], p["city"]))


def coverage(molecules: list[dict], limit: int = 400) -> tuple[int, int]:
    """Сколько видимых молекул попало на глобус (известен город) из скольких."""
    visible = [m for m in molecules if not m.get("hidden_reason")][:limit]
    on = sum(1 for m in visible if (m.get("developer") or {}).get("lat") is not None)
    return on, len(visible)


def html(pts: list[dict], height: int = 560) -> str:
    fallback_js = "".join((JS_DIR / f).read_text(encoding="utf-8")
                          for f in ("d3-array.min.js", "d3-geo.min.js"))
    data = json.dumps(pts, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;overflow:hidden;font-family:-apple-system,'Segoe UI',Roboto,
Helvetica,Arial,sans-serif;background:transparent}}
#wrap{{position:relative;width:100%;height:{height}px;border-radius:18px;overflow:hidden;
background:radial-gradient(ellipse at 50% 40%,#16243A 0%,#0A111D 70%)}}
#g,#c{{position:absolute;inset:0}}
#legend{{position:absolute;left:16px;top:14px;color:#D6E0EA;font-size:12.5px;line-height:1.7;
background:rgba(10,17,29,.55);padding:8px 12px;border-radius:10px;backdrop-filter:blur(4px)}}
#legend i{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;
vertical-align:-1px}}
#panel{{position:absolute;right:14px;top:14px;bottom:14px;width:330px;max-width:calc(100% - 28px);
background:rgba(250,251,252,.97);border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.35);
padding:16px 16px 12px;overflow:auto;display:none;color:#26313D;font-size:13.5px}}
#panel h3{{margin:0 22px 2px 0;font-size:18px;font-weight:600}}
#panel .sub{{color:#6A7684;font-size:12.5px;margin-bottom:10px}}
#panel .x{{position:absolute;right:12px;top:10px;cursor:pointer;color:#8A94A0;font-size:20px;
line-height:1;border:none;background:none}}
.mol{{border-top:1px solid #EEF1F4;padding:8px 0}}
.mol .n{{font-weight:700;font-size:14.5px}} .mol .s{{float:right;font-weight:600;color:#2F4A66}}
.mol .d{{color:#5A6573;font-size:12.5px;margin-top:2px}}
.mol .b{{color:#8A94A0;font-size:11.5px;margin-top:2px}}
.mol a{{color:#2F6AA0;font-size:12px;text-decoration:none}}
.tag{{display:inline-block;background:#FDECEC;color:#B03A3A;border-radius:6px;padding:0 6px;
font-size:11px;margin-left:6px;vertical-align:1px}}
#note{{position:absolute;left:0;right:0;bottom:10px;text-align:center;color:#8FA3B7;font-size:12px}}
.lbl{{color:#EAF1F8;font-size:12px;font-weight:600;white-space:nowrap;transform:translate(8px,-50%);
text-shadow:0 1px 3px rgba(0,0,0,.9);cursor:pointer;transition:opacity .25s}}
.lbl.top{{color:#FFD9D9;font-size:13px}}
.tip{{background:rgba(250,251,252,.96);color:#26313D;border-radius:8px;padding:6px 9px;
font-size:12.5px;box-shadow:0 4px 14px rgba(0,0,0,.3)}}
</style></head><body><div id="wrap"><div id="g"></div><canvas id="c" style="display:none"></canvas>
<div id="legend"><div><i style="background:{RED}"></i>кандидат из топ-5</div>
<div><i style="background:{YELLOW}"></i>другие молекулы</div>
<div style="color:#8FA3B7">высота — число молекул · клик — описание</div></div>
<div id="panel"></div><div id="note"></div></div>
<script>
const PTS = {data};
const H = {height};
const panel = document.getElementById('panel'), note = document.getElementById('note');
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c]);
let onClose = () => {{}};
function showPanel(p) {{
  let h = '<button class="x" title="Закрыть">×</button><h3>' + esc(p.city) + '</h3>' +
    '<div class="sub">' + esc(p.country) + ' · молекул: ' + p.n + (p.n_top ? ' · из топ-5: ' + p.n_top : '') +
    (p.companies.length ? ' · ' + esc(p.companies.join(', ')) : '') + '</div>';
  p.mols.forEach(m => {{
    h += '<div class="mol"><span class="s">' + m.score + '</span><div class="n">' + esc(m.name) +
      (m.top ? '<span class="tag">топ-5</span>' : '') + '</div>' +
      '<div class="d">' + esc(m.track) + ' · фаза ' + esc(m.phase) + ' · исследований ' + m.trials +
      (m.areas ? ' · ' + esc(m.areas) : '') + '</div>' +
      '<div class="b">' + esc(m.company ? m.company + ' — ' : '') + esc(m.basis) +
      (m.kind === 'оценка' ? ' (оценка)' : '') + '</div>' +
      (m.url ? '<a href="' + esc(m.url) + '" target="_blank" rel="noopener">исследование →</a>' : '') +
      '</div>';
  }});
  if (p.n > p.mols.length) h += '<div class="b">… и ещё ' + (p.n - p.mols.length) + '</div>';
  panel.innerHTML = h; panel.style.display = 'block';
  panel.querySelector('.x').onclick = () => {{ panel.style.display = 'none'; onClose(); }};
}}
function tipHtml(p) {{
  return '<div class="tip"><b>' + esc(p.city) + '</b> · ' + p.n + ' мол.<br>' +
    esc(p.mols.slice(0, 3).map(m => m.name).join(', ')) + (p.n > 3 ? '…' : '') + '</div>';
}}
</script>
<script src="{GLOBE_JS}" onerror="window.__noGlobe = true"></script>
<script>
function webgl() {{ try {{ const c = document.createElement('canvas');
  return !!(c.getContext('webgl') || c.getContext('experimental-webgl')); }} catch (e) {{ return false; }} }}
function startGlobe() {{
  const el = document.getElementById('g');
  const W = el.clientWidth || 900;
  const maxN = Math.max(1, ...PTS.map(p => p.n));
  let world;
  try {{ world = new Globe(el); }} catch (e) {{ world = Globe()(el); }}  // новые и старые версии
  world.width(W).height(H).backgroundColor('rgba(0,0,0,0)')
    .globeImageUrl('{TEXTURES["earth"]}').bumpImageUrl('{TEXTURES["bump"]}')
    .backgroundImageUrl('{TEXTURES["sky"]}')
    .showAtmosphere(true).atmosphereColor('#7FB8FF').atmosphereAltitude(0.18)
    .pointsData(PTS).pointLat('lat').pointLng('lon').pointColor('color')
    .pointAltitude(p => 0.02 + 0.22 * Math.sqrt(p.n / maxN)).pointRadius(p => p.top ? 0.55 : 0.4)
    .pointsMerge(false).pointLabel(tipHtml)
    .onPointClick(p => {{ world.controls().autoRotate = false;
      world.pointOfView({{lat: p.lat, lng: p.lon, altitude: 1.5}}, 900); showPanel(p); }})
    .ringsData(PTS.filter(p => p.top)).ringLat('lat').ringLng('lon')
    .ringColor(() => t => 'rgba(255,90,90,' + (1 - t) + ')')
    .ringMaxRadius(4).ringPropagationSpeed(2).ringRepeatPeriod(1300)
    // подписи — обычным HTML: 3D-шрифт globe.gl не знает кириллицу (вместо букв «????»)
    .htmlElementsData(PTS.filter((p, i) => p.top || i < 14)).htmlLat('lat').htmlLng('lon')
    .htmlAltitude(p => 0.03 + 0.22 * Math.sqrt(p.n / maxN))
    .htmlElement(p => {{ const el = document.createElement('div'); el.className = 'lbl' + (p.top ? ' top' : '');
      el.textContent = p.city + (p.n_top ? ' · топ-5: ' + p.n_top : ''); el.style.pointerEvents = 'auto';
      el.onclick = () => {{ world.controls().autoRotate = false; showPanel(p); }};
      return el; }});
  if (typeof world.htmlElementVisibilityModifier === 'function')   // прятать подписи за горизонтом
    world.htmlElementVisibilityModifier((el, v) => {{ el.style.opacity = v ? 1 : 0;
      el.style.pointerEvents = v ? 'auto' : 'none'; }});
  const first = PTS[0] || {{lat: 30, lon: 115}};
  world.pointOfView({{lat: first.lat - 5, lng: first.lon, altitude: 2.3}}, 0);
  world.controls().autoRotate = true; world.controls().autoRotateSpeed = 0.35;
  world.controls().enableZoom = true;
  onClose = () => {{ world.controls().autoRotate = true; }};
  window.addEventListener('resize', () => world.width(el.clientWidth));
}}
function startFallback(reason) {{
  // запасной глобус: canvas + d3-geo (без внешних библиотек), те же точки и карточки
  {fallback_js}
  const cv = document.getElementById('c'); cv.style.display = 'block';
  const ctx = cv.getContext('2d'), dpr = window.devicePixelRatio || 1;
  let W = 0, R = 0;
  function size() {{ W = document.getElementById('wrap').clientWidth; R = Math.min(W * 0.4, H * 0.42);
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + 'px'; cv.style.height = H + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); }}
  size(); window.addEventListener('resize', size);
  const first = PTS[0] || {{lon: 115, lat: 30}};
  let lambda = -first.lon + 20, phi = -20, spin = true, drag = null, land = null;
  const proj = d3.geoOrthographic().clipAngle(90).precision(0.5), path = d3.geoPath(proj, ctx);
  const grat = d3.geoGraticule10();
  function decode(topo, name) {{
    const tr = topo.transform || {{scale: [1, 1], translate: [0, 0]}};
    const arcs = topo.arcs.map(a => {{ let x = 0, y = 0; return a.map(p => {{ x += p[0]; y += p[1];
      return [x * tr.scale[0] + tr.translate[0], y * tr.scale[1] + tr.translate[1]]; }}); }});
    const arc = i => i >= 0 ? arcs[i] : arcs[~i].slice().reverse();
    const ring = ids => ids.reduce((acc, i, k) => acc.concat(k ? arc(i).slice(1) : arc(i)), []);
    const o = topo.objects[name], gs = o.type === 'GeometryCollection' ? o.geometries : [o];
    const polys = [];
    gs.forEach(g => {{ if (g.type === 'Polygon') polys.push(g.arcs.map(ring));
      else if (g.type === 'MultiPolygon') g.arcs.forEach(p => polys.push(p.map(ring))); }});
    return {{type: 'MultiPolygon', coordinates: polys}};
  }}
  if (window.__LAND_TOPO) land = decode(window.__LAND_TOPO, 'land');
  else fetch('{LAND_URL}').then(r => r.json()).then(t => {{ land = decode(t, 'land'); }}).catch(() => {{}});
  note.textContent = reason;
  const maxN = Math.max(1, ...PTS.map(p => p.n)), t0 = performance.now();
  function draw(now) {{
    if (spin && !drag) lambda += 0.1;
    proj.translate([W / 2, H / 2]).scale(R).rotate([lambda, phi]);
    ctx.clearRect(0, 0, W, H);
    const g = ctx.createRadialGradient(W / 2 - R * .35, H / 2 - R * .45, R * .1, W / 2, H / 2, R * 1.05);
    g.addColorStop(0, '#2B5C8A'); g.addColorStop(1, '#0F2A47');
    ctx.beginPath(); path({{type: 'Sphere'}}); ctx.fillStyle = g; ctx.fill();
    ctx.beginPath(); path(grat); ctx.strokeStyle = 'rgba(160,190,220,.15)'; ctx.lineWidth = .6; ctx.stroke();
    if (land) {{ ctx.beginPath(); path(land); ctx.fillStyle = '#5E8C62'; ctx.fill();
      ctx.strokeStyle = 'rgba(20,40,30,.5)'; ctx.lineWidth = .5; ctx.stroke(); }}
    ctx.beginPath(); path({{type: 'Sphere'}}); ctx.strokeStyle = 'rgba(127,184,255,.6)'; ctx.lineWidth = 2; ctx.stroke();
    const pulse = (Math.sin((now - t0) / 380) + 1) / 2;
    PTS.forEach(p => {{
      if (d3.geoDistance([p.lon, p.lat], [-lambda, -phi]) > Math.PI / 2 - .02) {{ p.xy = null; return; }}
      const [x, y] = proj([p.lon, p.lat]); p.xy = [x, y];
      const r = 3.5 + 7 * Math.sqrt(p.n / maxN);
      if (p.top) {{ ctx.beginPath(); ctx.arc(x, y, r + 3 + pulse * 7, 0, 2 * Math.PI);
        ctx.fillStyle = p.color + '44'; ctx.fill(); }}
      ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fillStyle = p.color; ctx.fill();
      ctx.lineWidth = 1.2; ctx.strokeStyle = '#fff'; ctx.stroke();
      ctx.font = '600 11.5px -apple-system,Segoe UI,Roboto,Arial'; ctx.fillStyle = '#EAF1F8';
      ctx.fillText(p.city + (p.n_top ? ' · топ-5: ' + p.n_top : ''), x + r + 5, y + 4);
    }});
    requestAnimationFrame(draw);
  }}
  requestAnimationFrame(draw);
  const hitAt = e => {{ const b = cv.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top;
    return PTS.find(p => p.xy && Math.hypot(p.xy[0] - mx, p.xy[1] - my) < 14); }};
  cv.addEventListener('mousedown', e => {{ drag = [e.clientX, e.clientY, lambda, phi, false]; }});
  window.addEventListener('mouseup', e => {{ if (drag && !drag[4]) {{ const p = hitAt(e);
      if (p) {{ spin = false; showPanel(p); }} }} drag = null; }});
  cv.addEventListener('mousemove', e => {{ if (!drag) {{ cv.style.cursor = hitAt(e) ? 'pointer' : 'grab'; return; }}
    if (Math.abs(e.clientX - drag[0]) + Math.abs(e.clientY - drag[1]) > 3) drag[4] = true;
    lambda = drag[2] + (e.clientX - drag[0]) * .3;
    phi = Math.max(-60, Math.min(60, drag[3] - (e.clientY - drag[1]) * .3)); }});
  onClose = () => {{ spin = true; }};
}}
if (!PTS.length) note.textContent = 'Города разработчиков пока не определены: впишите developer_city в ручные данные.';
if (window.__noGlobe || typeof Globe === 'undefined') startFallback('Упрощённый глобус: не загрузилась библиотека globe.gl (нет доступа к cdn.jsdelivr.net).');
else if (!webgl()) startFallback('Упрощённый глобус: в браузере выключен WebGL.');
else {{ try {{ startGlobe(); }} catch (e) {{ startFallback('Упрощённый глобус: ' + e.message); }} }}
</script></body></html>"""
