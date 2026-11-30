/* CENTINELA · tablero (/tablero): datos de BigQuery vía GET /api/analitica (una sola petición, en caché).
   Gráficos en SVG propio, sin librerías (CSP script-src 'self'). Reglas de la skill dataviz:
   columnas ≤ 24 px con punta redondeada de 4 px, separación de 2 px entre segmentos, línea de 2 px,
   un solo eje Y, leyenda cuando hay 2+ series, tooltip al pasar el cursor y tabla de datos en cada gráfico.
   Los textos van siempre con color de texto (nunca el color de la serie). */
"use strict";

const uno = (s) => document.querySelector(s);
const todos = (s) => [...document.querySelectorAll(s)];

const NS = "http://www.w3.org/2000/svg";
const MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const num = (n) => (n == null ? "—" : Number(n).toLocaleString("es-CO"));
const pct = (x, d = 0) => (x == null ? "—" : `${(x * 100).toLocaleString("es-CO", { maximumFractionDigits: d })} %`);
const usd = (x) => (x == null ? "—" : Number(x).toLocaleString("es-CO", { style: "currency", currency: "USD", maximumFractionDigits: 2 }));
const fechaCorta = (iso) => { const [, m, d] = iso.split("-").map(Number); return `${d} ${MES[m - 1]}`; };
const fechaLarga = (iso) => { const [a, m, d] = iso.split("-").map(Number); return `${d} de ${MES[m - 1]} de ${a}`; };

function el(tag, attrs = {}, ...hijos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k === "style") Object.assign(e.style, v); else e.setAttribute(k, v);
  }
  for (const h of hijos.flat()) if (h != null) e.append(h instanceof Node ? h : String(h));
  return e;
}
function sv(tag, attrs = {}, texto) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (texto != null) e.textContent = texto;
  return e;
}
const vacio = (cont, txt = "Sin datos en este período.") => cont.replaceChildren(el("p", { class: "vacio-viz" }, txt));

/* ---------- fechas: últimos N días en hora Colombia ---------- */
function hoyBogota() { return new Date().toLocaleDateString("en-CA", { timeZone: "America/Bogota" }); }
function ultimosDias(n) {
  const [a, m, d] = hoyBogota().split("-").map(Number);
  const fin = Date.UTC(a, m - 1, d);
  return Array.from({ length: n }, (_, i) => new Date(fin - (n - 1 - i) * 86400000).toISOString().slice(0, 10));
}
/* Agrupa filas por fecha sumando los campos indicados, y rellena con 0 los días sin datos. */
function porDia(filas, campos, n, clave = null, valor = null) {
  const mapa = new Map();
  for (const f of filas || []) {
    const d = mapa.get(f.fecha) || {};
    if (clave) d[f[clave]] = (d[f[clave]] || 0) + (f[valor] || 0);
    else for (const c of campos) d[c] = (d[c] || 0) + (f[c] || 0);
    mapa.set(f.fecha, d);
  }
  return ultimosDias(n).map((fecha) => ({ fecha, ...Object.fromEntries(campos.map((c) => [c, (mapa.get(fecha) || {})[c] || 0])) }));
}

/* ---------- escala "bonita" para el eje Y ---------- */
function escala(max) {
  if (!max || max <= 0) return { tope: 4, paso: 1 };
  const bruto = max / 4, pot = 10 ** Math.floor(Math.log10(bruto)), f = bruto / pot;
  const paso = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * pot;
  return { tope: Math.ceil(max / paso) * paso, paso: Math.max(paso, max < 4 ? 1 : paso) };
}
function barraRedondeada(x, y, w, h, r) {
  r = Math.min(r, h, w / 2);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

/* ---------- leyenda y tabla de datos (accesibilidad: la identidad nunca es solo el color) ---------- */
function leyenda(series, linea) {
  const items = series.map((s) => el("li", {}, el("i", { style: { background: s.color } }), s.nombre));
  if (linea) items.push(el("li", {}, el("i", { class: "linea", style: { borderColor: linea.color } }), linea.nombre));
  return items.length >= 2 ? el("ul", { class: "leyenda-viz", "aria-label": "Leyenda" }, items) : null;
}
function tablaDatos(cabeceras, filas) {
  return el("details", { class: "ver-tabla" }, el("summary", {}, "Ver tabla de datos"),
    el("div", { class: "tabla-scroll" }, el("table", { class: "tabla-doc" },
      el("thead", {}, el("tr", {}, cabeceras.map((c, i) => el("th", { scope: "col", class: i ? "num" : "" }, c)))),
      el("tbody", {}, filas.map((f) => el("tr", {}, f.map((c, i) => el(i ? "td" : "th", i ? { class: "num" } : { scope: "row" }, c))))))));
}

/* ---------- gráfico de columnas (apiladas) con línea opcional, un solo eje ---------- */
function columnas(cont, { dias, series, linea, unidad = "" }) {
  const total = dias.reduce((s, d) => s + series.reduce((a, se) => a + (d[se.k] || 0), 0), 0);
  if (!total) { vacio(cont); return; }
  const W = Math.max(300, cont.clientWidth || 640), H = 250, m = { t: 12, r: 10, b: 28, l: 40 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b, n = dias.length, banda = pw / n;
  const bw = Math.min(24, Math.max(2, banda * 0.66));
  const maxPila = Math.max(...dias.map((d) => series.reduce((a, s) => a + (d[s.k] || 0), 0)));
  const maxLinea = linea ? Math.max(...dias.map((d) => d[linea.k] || 0)) : 0;
  const { tope, paso } = escala(Math.max(maxPila, maxLinea));
  const y = (v) => m.t + ph - (v / tope) * ph;
  const cx = (i) => m.l + banda * (i + 0.5);

  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `${series.map((s) => s.nombre).join(", ")}: ${num(total)}${unidad} en ${n} días` });
  for (let v = 0; v <= tope + 1e-9; v += paso) {
    svg.append(sv("line", { class: v ? "g-rejilla" : "g-base", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    svg.append(sv("text", { class: "g-eje", x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, num(v)));
  }
  const foco = sv("rect", { class: "g-foco", x: 0, y: m.t, width: banda, height: ph, visibility: "hidden" });
  svg.append(foco);
  dias.forEach((d, i) => {
    const visibles = series.filter((s) => (d[s.k] || 0) > 0);
    let acum = 0;
    visibles.forEach((s, j) => {
      const v = d[s.k], y0 = y(acum), y1 = y(acum + v);
      const alto = Math.max(1, y0 - y1 - (j ? 2 : 0));     // 2 px de superficie entre segmentos
      const x = cx(i) - bw / 2;
      svg.append(j === visibles.length - 1
        ? sv("path", { d: barraRedondeada(x, y1, bw, alto, 4), fill: s.color })
        : sv("rect", { x, y: y1, width: bw, height: alto, fill: s.color }));
      acum += v;
    });
  });
  if (linea) {
    const pts = dias.map((d, i) => `${cx(i)},${y(d[linea.k] || 0)}`);
    svg.append(sv("path", { class: "g-linea", d: `M${pts.join(" L")}`, stroke: linea.color }));
    const u = dias.length - 1;
    svg.append(sv("circle", { class: "g-punto", cx: cx(u), cy: y(dias[u][linea.k] || 0), r: 4, fill: linea.color }));
  }
  const cada = Math.max(1, Math.ceil(n / 6));
  dias.forEach((d, i) => {
    if (i % cada === 0 || i === n - 1) svg.append(sv("text", { class: "g-eje", x: cx(i), y: H - 8, "text-anchor": "middle" }, fechaCorta(d.fecha)));
  });

  // Tooltip: zona de contacto del ancho de cada día (más grande que la columna)
  const tip = el("div", { class: "tip", hidden: "" });
  const mostrar = (i) => {
    const d = dias[i];
    foco.setAttribute("x", m.l + banda * i); foco.setAttribute("width", banda); foco.setAttribute("visibility", "visible");
    const filas = series.map((s) => el("div", {}, el("span", {}, el("i", { style: { background: s.color } }), s.nombre), el("strong", {}, num(d[s.k]))));
    if (linea) filas.push(el("div", {}, el("span", {}, el("i", { style: { background: linea.color } }), linea.nombre), el("strong", {}, num(d[linea.k]))));
    tip.replaceChildren(el("b", {}, fechaLarga(d.fecha)), ...filas);
    tip.hidden = false;
    const escalaX = cont.querySelector("svg").getBoundingClientRect().width / W;
    let izq = (cx(i) + banda / 2) * escalaX + 8;
    if (izq + 180 > cont.clientWidth) izq = (cx(i) - banda / 2) * escalaX - 188;
    tip.style.left = `${Math.max(0, izq)}px`; tip.style.top = "6px";
  };
  dias.forEach((_, i) => {
    const hit = sv("rect", { class: "g-hit", x: m.l + banda * i, y: m.t, width: banda, height: ph });
    hit.addEventListener("pointerenter", () => mostrar(i));
    svg.append(hit);
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; foco.setAttribute("visibility", "hidden"); });

  const cab = ["Fecha", ...series.map((s) => s.nombre), ...(linea ? [linea.nombre] : [])];
  const filasTabla = [...dias].reverse().filter((d) => series.some((s) => d[s.k]))
    .map((d) => [fechaLarga(d.fecha), ...series.map((s) => num(d[s.k])), ...(linea ? [num(d[linea.k])] : [])]);
  cont.replaceChildren(svg, tip, leyenda(series, linea) || "", tablaDatos(cab, filasTabla));
}

/* Redibuja al cambiar el ancho (celular girado, ventana redimensionada) */
const dibujos = new Map();
const anchos = new Map();
let pendiente;
const ro = "ResizeObserver" in window ? new ResizeObserver((entradas) => {
  // Solo cuando cambia el ancho (no el alto, que cambia al abrir la tabla de datos)
  const cambiados = entradas.filter((e) => Math.round(e.contentRect.width) !== anchos.get(e.target));
  cambiados.forEach((e) => anchos.set(e.target, Math.round(e.contentRect.width)));
  if (!cambiados.length) return;
  clearTimeout(pendiente);
  pendiente = setTimeout(() => cambiados.forEach((e) => dibujos.get(e.target)?.()), 150);
}) : null;
function dibujar(cont, fn) {
  dibujos.set(cont, fn); fn();
  if (ro && !anchos.has(cont)) { anchos.set(cont, Math.round(cont.clientWidth)); ro.observe(cont); }
}

/* ---------- barras horizontales (magnitud por longitud, una sola serie) ---------- */
function barrasH(cont, filas, total) {
  const vivas = (filas || []).filter((f) => f.v > 0);
  if (!vivas.length) { vacio(cont); return; }
  const max = Math.max(...vivas.map((f) => f.v));
  cont.replaceChildren(el("ul", { class: "barras-h" }, vivas.map((f) => el("li", {},
    el("div", { class: "et" }, f.et, f.tag ? el("span", { class: "etiqueta-mini" }, f.tag) : null, f.sub ? el("small", {}, f.sub) : null),
    el("div", { class: "pista", "aria-hidden": "true" }, el("div", { class: "relleno", style: { width: `${(f.v / max) * 100}%` } })),
    el("div", { class: "val" }, num(f.v), total ? el("small", {}, pct(f.v / total)) : null)))));
}

/* ---------- secciones ---------- */
function pintarKpis(k) {
  const items = [
    [num(k.reportes_30d), "Reportes en 30 días",
      k.variacion_reportes == null ? "Primer mes con datos" : `${k.variacion_reportes >= 0 ? "▲" : "▼"} ${pct(Math.abs(k.variacion_reportes))} vs. 30 días anteriores`],
    [num(k.reportes_historicos), "Reportes en total"],
    [num(k.numeros_nuevos_30d), "Números nuevos"],
    [num(k.campanas_30d), "Campañas detectadas"],
    [num(k.llamadas_reales_30d), "Llamadas reales detectadas"],
    [pct(k.pct_clasificado_ia_30d), "Reportes clasificados por la IA"],
    [num(k.bloqueos_30d), "Ataques bloqueados"],
    [num(k.failovers_demo_30d), "Pruebas de failover"],
  ];
  uno("#kpis").replaceChildren(...items.map(([v, et, delta]) => el("li", {}, el("strong", {}, v), el("span", {}, et), delta ? el("small", { class: "delta" }, delta) : null)));
}

function pintarTendencia(filas, n) {
  const todos = porDia(filas, ["reportes"], 90 + 6);
  todos.forEach((d, i) => {   // promedio móvil de 7 días por calendario (los días sin reportes cuentan como 0)
    const ventana = todos.slice(Math.max(0, i - 6), i + 1);
    d.prom = Math.round((ventana.reduce((a, x) => a + x.reportes, 0) / 7) * 10) / 10;
  });
  const dias = todos.slice(-n);
  const total = dias.reduce((a, d) => a + d.reportes, 0);
  const pico = dias.reduce((a, d) => (d.reportes > a.reportes ? d : a), dias[0]);
  uno("#tend-resumen").textContent = total ? `${num(total)} reportes en ${n} días · día con más: ${fechaLarga(pico.fecha)} (${num(pico.reportes)})` : `Sin reportes en ${n} días`;
  const cont = uno("#g-tendencia");
  dibujar(cont, () => columnas(cont, { dias, series: [{ k: "reportes", nombre: "Reportes del día", color: "var(--s1)" }],
    linea: { k: "prom", nombre: "Promedio de 7 días", color: "var(--s2)" }, unidad: " reportes" }));
}

const CANAL = { web: "Web", telegram: "Telegram", android: "App Android", celular: "Celular", api: "API" };
function pintarFraude(cat, can) {
  const totalCat = (cat || []).reduce((a, f) => a + (f.reportes || 0), 0);
  barrasH(uno("#g-categorias"), (cat || []).map((f) => ({ et: f.categoria_txt || "Sin clasificar", v: f.reportes,
    sub: f.clasificados_ia ? `${num(f.clasificados_ia)} clasificados por la IA` : "" })), totalCat);
  if (cat && cat.length) uno("#cat-resumen").textContent = `Más común: ${cat[0].categoria_txt} (${pct(cat[0].participacion)})`;
  const totalCan = (can || []).reduce((a, f) => a + (f.reportes || 0), 0);
  barrasH(uno("#g-canales"), (can || []).map((f) => ({ et: CANAL[f.canal] || f.canal, v: f.reportes })), totalCan);
}

function pintarOrigen(mapa) {
  const filas = mapa || [];
  barrasH(uno("#g-fijos"), filas.filter((f) => f.tipo === "fijo").map((f) => ({
    et: (f.ciudad_geo || "").split(",")[0] || f.indicativo, v: f.reportes, sub: [f.indicativo, f.region].filter(Boolean).join(" · ") })));
  barrasH(uno("#g-celulares"), filas.filter((f) => f.tipo === "celular").map((f) => ({
    et: f.indicativo, v: f.reportes, sub: `${num(f.numeros)} números · ${num(f.numeros_alto_riesgo)} en riesgo alto` })));
  const paises = new Map();
  for (const f of filas.filter((x) => x.tipo === "internacional")) {
    const p = paises.get(f.pais) || { et: f.pais || "Desconocido", v: 0, ind: [], wangiri: false };
    p.v += f.reportes || 0; p.ind.push(f.indicativo); p.wangiri ||= f.prefijo_wangiri; paises.set(f.pais, p);
  }
  barrasH(uno("#g-internacional"), [...paises.values()].sort((a, b) => b.v - a.v)
    .map((p) => ({ et: p.et, v: p.v, sub: p.ind.join(", "), tag: p.wangiri ? "wangiri" : "" })));
}

const NIVEL = { alto: ["mal", "var(--rojo)", "Alto"], medio: ["aviso", "var(--ambar)", "Medio"], bajo: ["ok", "var(--verde)", "Bajo"] };
function pintarTop(top) {
  const tb = uno("#t-top");
  if (!top || !top.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: "6" }, "Sin números reportados en 30 días."))); return; }
  tb.replaceChildren(...top.map((f, i) => {
    const [clase, color, txt] = NIVEL[f.nivel_actual] || ["neutro", "var(--gris)", f.nivel_actual || "—"];
    return el("tr", {}, el("td", {}, String(i + 1)), el("th", { scope: "row" }, f.numero_enmascarado), el("td", {}, f.pais || "—"),
      el("td", {}, f.categoria || "Sin clasificar"), el("td", { class: "num" }, num(f.reportes_30d)),
      el("td", {}, el("div", { class: "riesgo" },
        el("span", { class: "medidor", "aria-hidden": "true" }, el("i", { style: { width: `${Math.min(100, f.riesgo_actual || 0)}%`, background: color } })),
        el("span", { class: `chip ${clase}` }, `${txt} · ${num(f.riesgo_actual)}/100`))));
  }));
}

function pintarCluster(filas) {
  const series = [
    { k: "arranques", nombre: "Arranques", color: "var(--s1)" },
    { k: "failovers_demo", nombre: "Pruebas de failover", color: "var(--s2)" },
    { k: "sincronizaciones", nombre: "Sincronizaciones", color: "var(--s3)" },
    { k: "exportaciones", nombre: "Exportaciones a BigQuery", color: "var(--s4)" },
  ];
  const dias = porDia(filas, series.map((s) => s.k), 30);
  const desde = dias[0].fecha, porNodo = {};
  for (const f of (filas || []).filter((x) => x.fecha >= desde)) porNodo[f.nodo] = (porNodo[f.nodo] || 0) + (f.eventos_totales || 0);
  const txt = Object.entries(porNodo).map(([n, v]) => `${n}: ${num(v)} eventos`).join(" · ");
  if (txt) uno("#clu-resumen").textContent = `Últimos 30 días · ${txt}`;
  const cont = uno("#g-cluster");
  dibujar(cont, () => columnas(cont, { dias, series, unidad: " eventos" }));
}

function pintarSeguridad(filas) {
  const series = [
    { k: "sin_credencial_401", nombre: "Sin credencial (401)", color: "var(--s1)" },
    { k: "fuera_del_gateway_403", nombre: "Saltarse el gateway (403)", color: "var(--s2)" },
    { k: "exceso_429", nombre: "Demasiadas peticiones (429)", color: "var(--s3)" },
  ];
  const dias = porDia(filas, series.map((s) => s.k), 30);
  const total = dias.reduce((a, d) => a + series.reduce((b, s) => b + d[s.k], 0), 0);
  uno("#seg-resumen").textContent = `Últimos 30 días · ${num(total)} peticiones bloqueadas`;
  const cont = uno("#g-seguridad");
  dibujar(cont, () => columnas(cont, { dias, series, unidad: " bloqueos" }));
}

const PROVEEDOR = { ollama: "Ollama (local)", vertex: "Gemini · Vertex AI", gemini: "Gemini · Vertex AI", reglas: "Reglas" };
const ORDEN_PROV = ["ollama", "vertex", "gemini", "reglas"];
function pintarIA(filas) {
  const desde = ultimosDias(30)[0];
  const recientes = (filas || []).filter((f) => f.fecha >= desde);
  const suma = (c) => recientes.reduce((a, f) => a + (f[c] || 0), 0);
  uno("#ia-kpis").replaceChildren(...[
    [num(suma("respuestas")), "Respuestas de IA en 30 días"],
    [num(suma("desde_cache")), "Respondidas desde caché (sin costo)"],
    [num(suma("sin_cupo")), "Veces que el tope de gasto frenó la nube"],
    [usd(suma("costo_estimado_usd")), "Costo de IA en la nube (30 días)"],
  ].map(([v, et]) => el("li", {}, el("strong", {}, v), el("span", {}, et))));
  const provs = [...new Set(recientes.map((f) => f.proveedor))]
    .sort((a, b) => (ORDEN_PROV.indexOf(a) + 99) % 99 - (ORDEN_PROV.indexOf(b) + 99) % 99);
  const colores = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)"];
  const series = provs.map((p) => ({ k: p, nombre: PROVEEDOR[p] || p,
    color: colores[ORDEN_PROV.includes(p) ? Math.min(ORDEN_PROV.indexOf(p), 3) : 3] }));   // el color sigue al proveedor
  const dias = porDia(recientes, provs, 30, "proveedor", "respuestas");
  const cont = uno("#g-ia");
  dibujar(cont, () => columnas(cont, { dias, series, unidad: " respuestas" }));
}

function pintarCostos(costos) {
  const tb = uno("#t-costos");
  if (!costos || !costos.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: "4" }, "Sin datos."))); return; }
  tb.replaceChildren(...costos.map((c) => el("tr", {}, el("th", { scope: "row" }, c.recurso), el("td", {}, c.proveedor || "—"),
    el("td", { class: "num" }, usd(c.usd_mes)), el("td", {}, c.nota || ""))));
  uno("#t-costos-total").textContent = usd(costos.reduce((a, c) => a + (c.usd_mes || 0), 0));
}

/* ---------- carga ---------- */
(async () => {
  const estado = uno("#estado-datos");
  let d;
  try {
    const r = await fetch("/api/analitica", { cache: "no-store" });
    if (!r.ok) throw new Error(String(r.status));
    d = await r.json();
  } catch {
    estado.textContent = "Los datos analíticos los sirve el nodo principal (JE) desde BigQuery y no están disponibles en este momento. El resto de Centinela funciona normal: puedes consultar y reportar números.";
    uno("#kpis").replaceChildren(el("li", {}, el("strong", {}, "—"), el("span", {}, "Sin conexión con la analítica")));
    return;
  }
  uno("#t-generado").textContent = new Date(d.generado).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" });
  if (d.incompletas && d.incompletas.length) estado.textContent = `Algunas secciones no cargaron (${d.incompletas.join(", ")}); se mostrarán en la próxima actualización.`;
  pintarKpis((d.kpis || [])[0] || {});
  let rango = 30;
  pintarTendencia(d.tendencia, rango);
  todos(".rango button").forEach((b) => b.addEventListener("click", () => {
    rango = Number(b.dataset.dias);
    todos(".rango button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    pintarTendencia(d.tendencia, rango);
  }));
  pintarFraude(d.categorias, d.canales);
  pintarOrigen(d.mapa);
  pintarTop(d.top);
  pintarCluster(d.cluster);
  pintarSeguridad(d.seguridad);
  pintarIA(d.ia);
  pintarCostos(d.costos);
})();
