"""CENTINELA · datos del tablero público (/tablero) desde BigQuery.

Lee las vistas v_* de `centinela_analitica` (las mismas que iban a Looker Studio) con la API REST de
BigQuery y la identidad de Cloud Run (centinela-run ya tiene bigquery.jobUser y dataEditor SOLO en el
dataset). Todo es agregado y anónimo: conteos por día/tipo/canal/prefijo y números ENMASCARADOS.

Costo: el resultado se guarda en memoria ANALITICA_CACHE_SEG (1 h por defecto). Los datos se exportan
una vez al día, así que por mucho tráfico que tenga la página, BigQuery se consulta como mucho ~24
veces al día (10 consultas pequeñas cada vez) → muy por debajo de 1 TiB gratis al mes.
"""
import os, threading, time
from datetime import datetime, timezone

import httpx

from .config import BQ_PROYECTO, BQ_DATASET, BQ_UBICACION, log

API = "https://bigquery.googleapis.com/bigquery/v2"
CACHE_SEG = int(os.getenv("ANALITICA_CACHE_SEG", "3600"))
RECIENTE = "WHERE fecha > DATE_SUB(CURRENT_DATE('America/Bogota'), INTERVAL {d} DAY) "

# clave del JSON → (vista, cláusula extra). Solo constantes: nunca entra texto del usuario en el SQL.
CONSULTAS = {
    "kpis": ("v_kpis", ""),
    "tendencia": ("v_tendencia_diaria", RECIENTE.format(d=90) + "ORDER BY fecha"),
    "categorias": ("v_categorias_30d", "ORDER BY reportes DESC"),
    "canales": ("v_canales_30d", "ORDER BY reportes DESC"),
    "mapa": ("v_mapa", "ORDER BY reportes DESC LIMIT 60"),
    "top": ("v_top_numeros_30d", "ORDER BY reportes_30d DESC LIMIT 20"),
    "cluster": ("v_salud_cluster", RECIENTE.format(d=60) + "ORDER BY fecha, nodo"),
    "seguridad": ("v_seguridad_diaria", RECIENTE.format(d=60) + "ORDER BY fecha"),
    "ia": ("v_ia_diaria", RECIENTE.format(d=60) + "ORDER BY fecha, proveedor"),
    "costos": ("v_costos_infra", "ORDER BY usd_mes DESC"),
}

_lock = threading.Lock()
_cache: dict = {"t": 0.0, "datos": None}


class SinAnalitica(Exception):
    """El nodo no tiene BigQuery configurado (JP) o BigQuery no respondió."""


def _convertir(tipo: str, v):
    if v is None:
        return None
    if tipo in ("INTEGER", "INT64"):
        return int(v)
    if tipo in ("FLOAT", "FLOAT64", "NUMERIC", "BIGNUMERIC"):
        return float(v)
    if tipo in ("BOOLEAN", "BOOL"):
        return v in (True, "true", "TRUE")
    return v   # STRING, DATE (texto ISO), etc.


def filas_de(respuesta: dict) -> list[dict]:
    """Convierte la respuesta de jobs.query (schema + rows con {f:[{v}]}) en una lista de dicts."""
    campos = respuesta.get("schema", {}).get("fields", [])
    filas = []
    for fila in respuesta.get("rows", []) or []:
        celdas = fila.get("f", [])
        filas.append({c["name"]: _convertir(c.get("type", "STRING"), celdas[i].get("v") if i < len(celdas) else None)
                      for i, c in enumerate(campos)})
    return filas


def _consultar(h: dict, vista: str, extra: str) -> list[dict]:
    sql = f"SELECT * FROM `{BQ_PROYECTO}.{BQ_DATASET}.{vista}` {extra}".strip()
    r = httpx.post(f"{API}/projects/{BQ_PROYECTO}/queries", headers=h, timeout=30, json={
        "query": sql, "useLegacySql": False, "location": BQ_UBICACION, "timeoutMs": 20000, "maxResults": 500})
    r.raise_for_status()
    j = r.json()
    if not j.get("jobComplete", True):
        raise SinAnalitica(f"{vista}: la consulta no terminó a tiempo")
    return filas_de(j)


def datos_tablero(forzar: bool = False) -> dict:
    """Todas las vistas en un solo JSON, con caché en memoria. Lanza SinAnalitica si no hay BigQuery."""
    if not BQ_PROYECTO:
        raise SinAnalitica("BigQuery no configurado en este nodo")
    with _lock:
        if not forzar and _cache["datos"] and time.time() - _cache["t"] < CACHE_SEG:
            return _cache["datos"]
        from .gcp import token
        h = {"Authorization": f"Bearer {token()}"}
        datos, incompletas = {}, []
        for clave, (vista, extra) in CONSULTAS.items():
            try:
                datos[clave] = _consultar(h, vista, extra)
            except Exception as e:
                log.warning("Tablero: %s sin datos (%s)", vista, str(e)[:200])
                datos[clave] = []
                incompletas.append(clave)
        if len(incompletas) == len(CONSULTAS):
            raise SinAnalitica("BigQuery no respondió")
        res = {"generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "cache_seg": CACHE_SEG, "incompletas": incompletas, **datos}
        _cache.update(t=time.time(), datos=res)
        return res
