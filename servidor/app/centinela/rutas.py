"""CENTINELA · rutas HTTP (API pública + bot + llamadas reales)."""
import hmac, json, os, re, unicodedata
from datetime import datetime, timezone
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .config import NODO, ROL, VERSION, INICIO, CAT_TXT, EMOJI, LLAMADAS_TOKEN, CONTROL_TOKEN, BOT_SECRET, MANTENIMIENTO, CONSEJOS, TAREAS_SA, TAREAS_AUDIENCIA, BQ_PROYECTO, log
from .db import q, local, db_ok, ficha, stats_completas, top_numeros, recientes_reportes, cluster_data, evento
from .utilidades import normalizar, ip_cliente, metricas, formato, enmascarar, texto_ficha, hash_reportero
from .ia import ollama_disponible, ia_disponible, ia_generar, vertex_cupo, SinIA, VERTEX_ACTIVO
from .analisis import analisis_profundo, TIPOS as TIPOS_ANALISIS
from .exportar import exportar as exportar_bq, resumen_por_tabla
from .analitica import datos_tablero, SinAnalitica
from .servicios import registrar_reporte, telegram_enviar, tareas_programadas, _exceso
from . import auth as authmod

RE_NUM = re.compile(r"(?:\+|00)?\d[\d\s\-().]{5,17}\d")

class Reporte(BaseModel):
    numero: str = Field(..., max_length=25)
    categoria: str | None = None
    descripcion: str | None = Field(None, max_length=500)
    canal: str = Field("web", max_length=20)
    # Sin reportero_id: quién reporta lo decide el servidor (IP real vía gateway), nunca el cliente.

class Chat(BaseModel):
    mensaje: str = Field(..., max_length=600)

class Llamada(BaseModel):
    numero: str = Field("", max_length=40)
    dispositivo: str = Field("celular", max_length=40)

class MensajeBot(BaseModel):
    chat_id: int | str
    texto: str | None = Field(None, max_length=1000)
    contacto: str | None = Field(None, max_length=40)
    nombre: str | None = Field(None, max_length=80)

SEGMENTOS = ("persona", "call_center", "cooperativa", "banco", "operador", "otro")
PLANES = ("gratis", "pro", "empresa")
RE_CORREO = re.compile(r"^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,24}$")

class Lead(BaseModel):
    """Formulario "Para empresas" de la web (JM · ventas)."""
    nombre: str = Field(..., min_length=2, max_length=80)
    empresa: str | None = Field(None, max_length=120)
    correo: str = Field(..., max_length=160)
    telefono: str | None = Field(None, max_length=25)
    segmento: str = Field("otro", max_length=20)
    plan: str = Field("empresa", max_length=10)
    mensaje: str | None = Field(None, max_length=800)
    acepta_datos: bool = False
    sitio_web: str | None = Field(None, max_length=200)   # trampa para bots: un humano nunca la ve ni la llena

AYUDA = ("🛡️ Soy Centinela, tu escudo contra llamadas spam y estafas.\n\n"
         "• Envíame un número (ej. 3001234567) y te digo si es peligroso.\n"
         "• También puedes compartirme un contacto.\n"
         "• /reportar 3001234567 lo que te dijeron → reporta una llamada\n"
         "• /top → los números más reportados\n"
         "• /stats → cifras de la comunidad\n"
         "• /estado → qué servidor te está atendiendo\n"
         "• /miid → tu chat_id (para recibir alertas)\n"
         "• O pregúntame lo que quieras sobre estafas telefónicas 💬")

def respuesta_reglas(fichas: list, st: dict | None) -> str:
    if fichas:
        partes = []
        for f in fichas:
            emoji = {"alto": "🔴", "medio": "🟠", "bajo": "🟢"}.get(f.get("nivel"), "⚪")
            linea = f"{emoji} {f['numero']} ({f.get('pais')}): riesgo {f.get('nivel')} ({f.get('score')}/100)"
            if f.get("total_reportes"):
                linea += f", {f['total_reportes']} reportes"
                if f.get("categoria_principal"):
                    linea += f", mayormente {f['categoria_principal']}"
            elif f.get("conocido") is False:
                linea += ", sin reportes en la comunidad"
            partes.append(linea + ".")
        consejo = " Te recomiendo no contestar." if any(f.get("nivel") == "alto" for f in fichas) else ""
        return "\n".join(partes) + consejo
    base = ("Soy Centinela 🛡️. Envíame un número (ej. 3001234567 o +57 300 123 4567) y te digo si "
            "la comunidad lo ha reportado como spam o estafa.")
    if st:
        base += f" Hoy llevo {st['numeros']} números vigilados y {st['reportes_24h']} reportes en 24 h."
    return base

# Palabras que indican que la pregunta SÍ es del tema (sin tildes, en minúscula).
# Si no hay ninguna ni un número, se responde al instante sin gastar la IA.
TEMA = ("llam", "telef", "celular", "movil", "numero", "estaf", "fraud", "spam", "banco", "bancolombia",
        "davivienda", "nequi", "daviplata", "bbva", "clave", "contrasen", "codigo", "sms", "mensaje", "whatsapp",
        "wangiri", "extors", "amenaz", "cobr", "deuda", "encuesta", "telemarket", "venta", "oferta", "premio",
        "sorteo", "gan", "secuestr", "familiar", "hijo", "plata", "dinero", "transfer", "consign", "cuenta",
        "tarjeta", "dato", "robo", "rob", "hacke", "suplant", "policia", "fiscal", "dian", "sospech", "peligr",
        "seguro", "bloque", "report", "centinela", "riesgo", "contest", "colg", "oculto", "privado",
        "internacional", "prefijo", "marc", "devolv", "timbr", "scam", "phishing", "smishing", "vishing", "enga",
        "operador", "claro", "movistar", "tigo", "wom", "servidor", "nodo", "estado", "chantaj", "pagar", "pago",
        "verific", "confi", "identific", "victima", "denunci", "caer", "cai", "ayud", "proteg", "cuid", "estafador")
SALUDOS = ("hola", "buenas", "buenos dias", "buenas tardes", "buenas noches", "hey", "gracias", "que eres",
           "quien eres", "que haces", "como funciona", "como te uso", "menu", "ayuda")
FUERA_DE_TEMA = "Solo puedo ayudarte con Centinela y la identificación de llamadas."

def _plano(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(ch for ch in t if unicodedata.category(ch) != "Mn")

def chat_logic(c: Chat):
    nums = []
    for m in RE_NUM.findall(c.mensaje)[:3]:
        try: nums.append(normalizar(m))
        except HTTPException: pass
    fichas = [ficha(n) for n in nums]
    plano = _plano(c.mensaje).strip()
    sin_numeros = RE_NUM.sub(" ", plano)
    palabras = re.findall(r"[a-z]+", sin_numeros)
    # 1) Solo números → ficha al instante (no hace falta la IA)
    if fichas and len(palabras) <= 2:
        return {"respuesta": respuesta_reglas(fichas, None), "fuente": "reglas", "nodo": NODO, "numeros": fichas}
    # 2) Fuera de tema → negativa al instante (la IA pequeña a veces responde igual; aquí no se le pregunta)
    if not fichas and not any(k in sin_numeros for k in TEMA):
        if any(plano.startswith(s) or plano == s for s in SALUDOS):
            return {"respuesta": AYUDA, "fuente": "reglas", "nodo": NODO, "numeros": []}
        return {"respuesta": FUERA_DE_TEMA, "fuente": "reglas", "nodo": NODO, "numeros": []}
    try: st = q("""select (select count(*) from numeros) numeros, (select count(*) from reportes where creado > now() - interval '24 hours') reportes_24h""", uno=True)
    except Exception: st = None
    if ia_disponible():
        try:
            import json as _json
            contexto = _json.dumps({"numeros_consultados": fichas, "estadisticas": st}, default=str, ensure_ascii=False)
            system = ("Eres Centinela, asistente de un sistema comunitario anti-spam telefónico en Colombia. "
                      "Tu ÚNICO tema son las llamadas, el spam, las estafas telefónicas y este sistema. "
                      "Responde en español, cálido y breve (máximo 4 líneas). Usa SOLO los datos del CONTEXTO "
                      "para hablar de números; nunca inventes reportes ni cifras. Si el riesgo es alto, "
                      "aconseja no contestar y bloquear. La pregunta del usuario SÍ es de tu tema: respóndela "
                      "directamente, sin decir que no puedes ayudar. Nunca pidas datos personales.")
            txt, fuente = ia_generar(system, f"CONTEXTO: {contexto}\n\nUSUARIO: {c.mensaje}", tipo="chat", temperatura=0.3, num_predict=160)
            if txt.startswith(FUERA_DE_TEMA) and len(txt) > len(FUERA_DE_TEMA) + 5:
                txt = txt[len(FUERA_DE_TEMA):].strip()   # el modelo pequeño a veces antepone la negativa
            modelo = os.getenv("OLLAMA_MODEL", "qwen2.5:7b") if fuente == "ollama" else vertex_cupo()["modelo"]
            return {"respuesta": txt, "fuente": fuente, "modelo": modelo, "nodo": NODO, "numeros": fichas}
        except SinIA: pass
        except Exception as e: log.warning("IA falló, respondo con reglas: %s", e)
    return {"respuesta": respuesta_reglas(fichas, st), "fuente": "reglas", "nodo": NODO, "numeros": fichas}

_google = {"req": None}
def _peticion_google():
    """Transporte de google-auth que guarda 1 h las llaves públicas de Google: un atacante que mande tokens
    falsos a /tareas/latido no obliga al nodo a descargarlas en cada petición."""
    if _google["req"] is None:
        import time as _t
        from google.auth.transport import requests as greq
        base = greq.Request(); cache = {}
        def pedir(url, method="GET", **kw):
            if method == "GET" and url in cache and _t.time() - cache[url][0] < 3600: return cache[url][1]
            r = base(url, method=method, **kw)
            if method == "GET" and r.status == 200: cache[url] = (_t.time(), r)
            return r
        _google["req"] = pedir
    return _google["req"]

def limpio(t: str | None) -> str | None:
    """Quita caracteres de control (saltos de línea incluidos) de un texto libre del formulario."""
    return (re.sub(r"[\x00-\x1f\x7f]", " ", t).strip() or None) if t else None

def _solo_gateway_con_token(request: Request):
    """Rutas internas (/api/interno/*): solo el panel del gateway, con el CONTROL_TOKEN."""
    token = request.headers.get("x-centinela-control") or ""
    if not CONTROL_TOKEN or not hmac.compare_digest(token, CONTROL_TOKEN): raise HTTPException(401, "No autorizado")

def registrar(app: FastAPI):
    @app.get("/")
    def raiz(): return {"servicio": "Centinela", "nodo": NODO, "rol": ROL, "version": VERSION}

    @app.get("/ping")
    def ping(): return {"ok": True, "nodo": NODO}

    @app.get("/health")
    def health():
        with local() as c: pend = c.execute("select count(*) n from pendientes").fetchone()["n"]
        return {"ok": True, "nodo": NODO, "rol": ROL, "version": VERSION, "db": db_ok(), "ollama": ollama_disponible(), "vertex": VERTEX_ACTIVO, "pendientes": pend, "uptime_seg": int((datetime.now(timezone.utc) - INICIO).total_seconds()), **metricas()}

    def _verificar_oidc(request: Request):
        """Solo Cloud Scheduler: token OIDC firmado por Google para la cuenta centinela-tareas.
        Se verifica la firma, la audiencia y el correo (IAM, no una clave compartida)."""
        token = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
        if token.count(".") != 2 or len(token) > 4096: raise HTTPException(401, "No autorizado")  # ni siquiera parece un JWT
        try:
            from google.oauth2 import id_token
            info = id_token.verify_oauth2_token(token, _peticion_google(), audience=TAREAS_AUDIENCIA)
        except Exception:
            raise HTTPException(401, "No autorizado")
        if info.get("email") != TAREAS_SA or not info.get("email_verified"):
            raise HTTPException(403, "Cuenta no permitida")

    @app.post("/tareas/latido")
    def tareas(request: Request):
        if not TAREAS_SA: raise HTTPException(404, "No encontrado")
        _verificar_oidc(request)
        return {"ok": True, "nodo": NODO, **tareas_programadas()}

    @app.get("/api/analitica")
    def analitica_publica():
        # Tablero público (/tablero): vistas de BigQuery, agregadas y anónimas, con caché de 1 h en el nodo.
        # JP no tiene BigQuery → 404; si BigQuery falla en JE → 503 (el gateway prueba el otro nodo).
        try: datos = datos_tablero()
        except SinAnalitica as e:
            if not BQ_PROYECTO: raise HTTPException(404, "Analítica no disponible en este nodo")
            log.warning("Tablero sin datos: %s", e); raise HTTPException(503, "Analítica no disponible")
        return JSONResponse({"nodo": NODO, **datos}, headers={"Cache-Control": "public, max-age=300"})

    @app.post("/tareas/exportar")
    def tarea_exportar(request: Request):
        # Exportación diaria AGREGADA y ANONIMIZADA a BigQuery (Fase 4). Mismo OIDC que el latido.
        if not TAREAS_SA or not BQ_PROYECTO: raise HTTPException(404, "No encontrado")
        _verificar_oidc(request)
        try: res = exportar_bq()
        except Exception as e:
            log.warning("Exportación a BigQuery falló: %s", str(e)[:300]); raise HTTPException(500, "Exportación fallida")
        try: evento("exportacion", f"BigQuery: {resumen_por_tabla(res)}"[:500])
        except Exception: pass
        if not res["ok"]: raise HTTPException(500, "Exportación incompleta")   # Scheduler lo marca y reintenta
        return {"nodo": NODO, **res}

    @app.post("/api/control")
    def control(request: Request, accion: str = ""):
        # Lo llama SOLO el gateway (profesor autenticado). Detener = simular caida -> failover al otro nodo.
        token = request.headers.get("x-centinela-control")
        if not CONTROL_TOKEN or not hmac.compare_digest(token or "", CONTROL_TOKEN): raise HTTPException(401, "No autorizado")
        MANTENIMIENTO["on"] = (accion == "pausar")
        try: evento("mantenimiento" if MANTENIMIENTO["on"] else "reactivado", f"Nodo {NODO} " + ("detenido desde el panel (simulacion de caida)" if MANTENIMIENTO["on"] else "reactivado desde el panel"))
        except Exception: pass
        return {"ok": True, "nodo": NODO, "pausado": MANTENIMIENTO["on"]}

    @app.get("/api/numero/{numero}")
    def consultar(numero: str): return ficha(normalizar(numero))

    @app.post("/api/reportar")
    def reportar(r: Reporte, request: Request, bg: BackgroundTasks):
        return registrar_reporte(r.numero, r.categoria, r.descripcion, r.canal, ip_cliente(request), bg)

    @app.get("/api/top")
    def top(limite: int = 10): return top_numeros(limite)

    @app.get("/api/recientes")
    def recientes(limite: int = 15): return recientes_reportes(limite)

    @app.get("/api/stats")
    def stats(): return stats_completas()

    @app.get("/api/cluster")
    def cluster():
        d = cluster_data()
        return {"atendido_por": NODO, "nodos": d["nodos"], "eventos": d["eventos"], "ollama": ollama_disponible()}

    @app.post("/api/chat")
    def chat(c: Chat): return chat_logic(c)

    @app.post("/api/llamada")
    def llamada_entrante(l: Llamada, request: Request, bg: BackgroundTasks):
        # Preferido: encabezado x-centinela-token (app Android). ?token= se mantiene por compatibilidad con MacroDroid/Atajos.
        token = request.headers.get("x-centinela-token") or request.query_params.get("token") or ""
        if not LLAMADAS_TOKEN or not hmac.compare_digest(token, LLAMADAS_TOKEN): raise HTTPException(401, "Token de llamadas inválido")
        if len(re.sub(r"\D", "", l.numero)) < 3:
            f = {"numero": None, "nivel": "medio", "score": 40, "pais": "Oculto", "total_reportes": 0}
            aviso = "📞 Llamada de número oculto o privado.\n🟠 No se puede verificar: si contestas, no des datos."
        else:
            f = ficha(normalizar(l.numero)); aviso = "📞 Te está llamando:\n" + texto_ficha(f)
        try: q("""insert into llamadas (numero, dispositivo, score, nivel, nodo) values (%s,%s,%s,%s,%s)""", (f["numero"], l.dispositivo, f.get("score"), f.get("nivel"), NODO))
        except Exception as e:
            # Sin Supabase la llamada igual debe verse en la web: se guarda en este nodo
            log.warning("No se pudo guardar la llamada en la BD, la guardo local: %s", e)
            try:
                fila = {"numero": f["numero"], "dispositivo": l.dispositivo, "score": f.get("score"), "nivel": f.get("nivel"), "nodo": NODO,
                        "pais": f.get("pais"), "total_reportes": f.get("total_reportes"), "categoria_principal": f.get("categoria_principal"), "resumen_ia": f.get("resumen_ia")}
                with local() as c: c.execute("insert into llamadas_local (data, creado) values (?,?)", (json.dumps(fila, default=str), datetime.now(timezone.utc).isoformat()))
            except Exception as e2: log.warning("Tampoco se pudo guardar local: %s", e2)
        bg.add_task(telegram_enviar, aviso)
        corto = {"alto": "🔴 NO CONTESTES · riesgo alto", "medio": "🟠 Cuidado · riesgo medio"}.get(f.get("nivel"), "🟢 Riesgo bajo")
        if request.query_params.get("formato") == "texto":
            extra = f" · {CAT_TXT.get(f.get('categoria_principal'), '')}" if f.get("categoria_principal") else ""
            return PlainTextResponse(f"{corto} ({f.get('score')}/100){extra}")
        return {"ok": True, "nodo": NODO, "numero": f["numero"], "nivel": f.get("nivel"), "score": f.get("score"), "notificacion": f"{corto} ({f.get('score')}/100)"}

    @app.get("/api/llamadas")
    def llamadas(request: Request, limite: int = 5):
        limite = max(1, min(limite, 20))
        try: filas = q("""select l.id, l.numero, l.dispositivo, l.score, l.nivel, l.nodo, l.creado, n.pais, n.total_reportes, n.categoria_principal, n.resumen_ia from llamadas l left join numeros n using (numero) order by l.creado desc limit %s""", (limite,), todos=True)
        except Exception as e: log.warning("Llamadas sin BD, uso las locales: %s", e); filas = []
        # + las que este nodo guardó local (últimos 10 min) cuando Supabase no respondía
        try:
            with local() as c:
                for r in c.execute("select id, data, creado from llamadas_local where creado > ? order by id desc limit ?", (datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - 600, timezone.utc).isoformat(), limite)).fetchall():
                    filas.append({**json.loads(r["data"]), "id": f"{NODO}-{r['id']}", "creado": datetime.fromisoformat(r["creado"])})
        except Exception as e: log.warning("No pude leer llamadas locales: %s", e)
        filas = sorted(filas, key=lambda f: f["creado"], reverse=True)[:limite]
        # Privacidad: al público el número SIEMPRE enmascarado y sin el dispositivo; completo solo con el token del celular
        completo = bool(LLAMADAS_TOKEN) and hmac.compare_digest(request.headers.get("x-centinela-token") or "", LLAMADAS_TOKEN)
        for f in filas:
            if not f["numero"]: f["numero"] = "Número oculto"
            elif not completo: f["numero"] = enmascarar(f["numero"])
            if not completo: f.pop("dispositivo", None)
            f["segundos"] = int((datetime.now(timezone.utc) - f["creado"]).total_seconds())
        return filas

    @app.post("/api/leads")
    def nuevo_lead(lead: Lead, request: Request, bg: BackgroundTasks):
        ip = ip_cliente(request)
        if _exceso("leads", ip, 3, 3600): raise HTTPException(429, "Ya recibimos tus mensajes. Te contactamos pronto.")
        if lead.sitio_web: return {"ok": True}   # bot: se le responde igual, pero no se guarda nada
        if not lead.acepta_datos: raise HTTPException(422, "Debes autorizar el tratamiento de tus datos para que te contactemos.")
        correo = lead.correo.strip().lower()
        if not RE_CORREO.match(correo): raise HTTPException(422, "Correo inválido")
        if lead.segmento not in SEGMENTOS or lead.plan not in PLANES: raise HTTPException(422, "Segmento o plan inválido")
        try:
            fila = q("""insert into leads (nombre, empresa, correo, telefono, segmento, plan, mensaje, acepta_datos, origen_hash, nodo)
                        values (%s,%s,%s,%s,%s,%s,%s,true,%s,%s) returning id""",
                     (limpio(lead.nombre), limpio(lead.empresa), correo, limpio(lead.telefono), lead.segmento, lead.plan,
                      limpio(lead.mensaje), hash_reportero(ip), NODO), uno=True)
        except Exception as e:
            log.warning("No se pudo guardar el lead: %s", e)
            raise HTTPException(503, "No pudimos guardar tu mensaje. Intenta de nuevo en unos minutos.")
        # Aviso al equipo SIN datos personales (el correo y el teléfono solo se ven en el panel)
        bg.add_task(telegram_enviar, f"💼 Nuevo lead #{fila['id']}: {limpio(lead.empresa) or 'persona'} · {lead.segmento} · plan {lead.plan}")
        return {"ok": True, "id": fila["id"]}

    @app.get("/api/interno/leads")
    def leads_internos(request: Request, limite: int = 50):
        _solo_gateway_con_token(request)
        return q("""select id, nombre, empresa, correo, telefono, segmento, plan, mensaje, estado, nodo, creado
                    from leads order by creado desc limit %s""", (max(1, min(limite, 200)),), todos=True)

    @app.get("/api/interno/seguridad")
    def seguridad_interna(request: Request, horas: int = 24):
        _solo_gateway_con_token(request)
        horas = max(1, min(horas, 168))
        por_hora = q("""select hora, sum(total) filter (where codigo=401) c401, sum(total) filter (where codigo=403) c403,
                               sum(total) filter (where codigo=429) c429
                        from seguridad_hora where hora > now() - make_interval(hours => %s) group by hora order by hora desc""",
                     (horas,), todos=True)
        por_ruta = q("""select ruta, codigo, sum(total) total from seguridad_hora where hora > now() - make_interval(hours => %s)
                        group by 1, 2 order by 3 desc limit 15""", (horas,), todos=True)
        eventos = q("""select nodo, tipo, detalle, creado from eventos where tipo in ('login_fallido','mantenimiento','reactivado','campana')
                       order by creado desc limit 15""", todos=True)
        return {"horas": horas, "por_hora": por_hora, "por_ruta": por_ruta, "eventos": eventos}

    @app.get("/api/interno/ia")
    def ia_interna(request: Request, horas: int = 24):
        _solo_gateway_con_token(request)
        horas = max(1, min(horas, 168))
        try:
            uso = q("""select proveedor, tipo, resultado, sum(llamadas) llamadas, sum(tokens_entrada) tokens_entrada,
                              sum(tokens_salida) tokens_salida from ia_uso_hora where hora > now() - make_interval(hours => %s)
                       group by 1, 2, 3 order by 4 desc""", (horas,), todos=True)
        except Exception as e:
            log.warning("Uso de IA sin BD: %s", e); uso = []
        return {"horas": horas, "ollama": ollama_disponible(), "vertex": vertex_cupo(), "uso": uso}

    @app.post("/api/interno/analisis")
    def analisis_interno(request: Request, tipo: str = ""):
        _solo_gateway_con_token(request)
        if tipo not in TIPOS_ANALISIS: raise HTTPException(422, "Tipo de análisis inválido")
        try: return analisis_profundo(tipo)
        except SinIA: raise HTTPException(503, "No hay IA disponible o se agotó el cupo diario de análisis")

    @app.post("/api/bot")
    def bot(m: MensajeBot, request: Request, bg: BackgroundTasks):
        # El chat_id solo es confiable si la petición viene de n8n (que lo recibe de Telegram)
        if BOT_SECRET and not hmac.compare_digest(request.headers.get("x-centinela-bot") or "", BOT_SECRET):
            raise HTTPException(401, "No autorizado")
        t = (m.contacto or m.texto or "").strip()
        cmd, _, resto = t.partition(" "); cmd = cmd.lower().split("@")[0]
        try:
            if not t or cmd in ("/start", "/ayuda", "/help"):
                saludo = f"Hola {m.nombre} 👋\n" if m.nombre and cmd == "/start" else ""; r = saludo + AYUDA
            elif cmd == "/miid": r = f"Tu chat_id es: {m.chat_id}\nPonlo como TELEGRAM_CHAT_ID en los servidores para recibir las alertas de llamadas."
            elif cmd == "/top":
                filas = top_numeros(5)
                r = "🔝 Más reportados:\n\n" + "\n".join(f"{i}. {EMOJI.get(x['nivel'], '⚪')} {formato(x['numero'])} · {x['score']}/100 · {CAT_TXT.get(x['categoria_principal'], 'sin clasificar')}" for i, x in enumerate(filas, 1)) if filas else "Todavía no hay reportes."
            elif cmd == "/stats":
                st = stats_completas(); cats = ", ".join(f"{CAT_TXT.get(c['categoria'], c['categoria'])} {c['total']}" for c in st["por_categoria"][:4])
                r = (f"📊 Centinela hoy\n• {st['numeros']} números vigilados\n• {st['reportes']} reportes en total\n• {st['reportes_24h']} en las últimas 24 h\n• {st['alto_riesgo']} de riesgo alto\n• Tipos: {cats}")
            elif cmd == "/estado":
                d = cluster_data(); lineas = [f"{'🟢' if n['online'] else '🔴'} {n['nombre']} ({n['rol']}) · CPU {round(n['cpu'] or 0)}% · RAM {round(n['ram'] or 0)}%" for n in d["nodos"]]
                r = (f"🖥️ Te atendió: {NODO}\n" + "\n".join(lineas) + f"\n🧠 IA local: {'activa' if ollama_disponible() else 'en pausa'}")
            elif cmd == "/reportar":
                nums = RE_NUM.findall(resto)
                if not nums: r = "Escribe así: /reportar 3001234567 me dijeron que eran del banco"
                else:
                    desc = resto.replace(nums[0], "", 1).strip() or None
                    res = registrar_reporte(nums[0], None, desc, "telegram", f"tg:{m.chat_id}", bg)
                    r = "✅ Reporte recibido. Se sincroniza apenas vuelva la conexión con la base de datos." if res["modo"] == "degradado" else "✅ Gracias, reporte guardado.\n\n" + texto_ficha(res["numero"]) + ("\n\n🧠 La IA está clasificando tu reporte." if desc else "")
            elif RE_NUM.fullmatch(t) or (m.contacto and RE_NUM.search(t)): r = texto_ficha(ficha(normalizar(RE_NUM.search(t).group())))
            else: r = chat_logic(Chat(mensaje=t[:600]))["respuesta"]
        except HTTPException as e:
            r = "Ese número no parece válido. Revísalo e intenta de nuevo." if e.status_code == 422 else "Vas muy rápido 😅 Espera unos minutos para reportar otra vez." if e.status_code == 429 else "No pude procesar eso. Intenta de nuevo."
        except Exception as e: log.warning("Bot: %s", e); r = "⚠️ Tuve un problema consultando la base de datos. Intenta en un momento."
        return {"respuesta": r, "nodo": NODO}

    @app.get("/api/bot/resumen")
    def resumen_diario():
        st = stats_completas(); filas = top_numeros(3)
        tope = "\n".join(f"{EMOJI.get(f['nivel'], '⚪')} {formato(f['numero'])} ({f['score']}/100)" for f in filas)
        consejo = CONSEJOS[datetime.now().timetuple().tm_yday % len(CONSEJOS)]
        return {"respuesta": (f"☀️ Buenos días. Así va Centinela:\n• {st['reportes_24h']} reportes en las últimas 24 h\n• {st['numeros']} números vigilados, {st['alto_riesgo']} de riesgo alto\n\n🔝 Más peligrosos:\n{tope or 'Sin datos'}\n\n💡 {consejo}")}

    # --- Panel admin autenticado (lo que pide el profesor) ---
    # Por seguridad el panel vive en el gateway (Cloudflare). En el nodo queda APAGADO salvo ADMIN_EN_NODO=1,
    # así nadie puede atacar el login entrando directo por el Funnel de JE/JP.
    @app.middleware("http")
    async def _sin_admin_en_nodo(request: Request, call_next):
        if request.url.path.startswith("/admin") and os.getenv("ADMIN_EN_NODO", "0") != "1":
            return PlainTextResponse("No encontrado", status_code=404, headers={"X-Centinela-Nodo": NODO})
        return await call_next(request)

    @app.get("/admin", response_class=authmod.HTMLResponse)
    def admin_panel(request: Request): return authmod.admin_panel(request, stats_completas, formato, CAT_TXT)

    @app.get("/admin/login", response_class=authmod.HTMLResponse)
    def admin_login_form(request: Request): return authmod.admin_login_form(request)

    @app.post("/admin/login", response_class=authmod.HTMLResponse)
    def admin_login(request: Request, usuario: str = authmod.Form(""), clave: str = authmod.Form(""), codigo: str = authmod.Form("")):
        return authmod.admin_login(request, usuario, clave, codigo)

    @app.get("/admin/salir")
    def admin_salir(): return authmod.admin_salir()
