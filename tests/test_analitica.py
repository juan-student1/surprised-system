"""Tablero público: /api/analitica lee las vistas de BigQuery (simulado) con caché."""
import pytest

from centinela import analitica, gcp, rutas


def _respuesta(campos, filas):
    return {"jobComplete": True,
            "schema": {"fields": [{"name": n, "type": t} for n, t in campos]},
            "rows": [{"f": [{"v": v} for v in fila]} for fila in filas]}


class _Resp:
    def __init__(self, datos, estado=200):
        self._d, self.status_code = datos, estado

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def bq(monkeypatch):
    """BigQuery simulado: cuenta las consultas y devuelve una fila por vista."""
    llamadas = []

    def post(url, headers=None, json=None, timeout=None):
        llamadas.append(json["query"])
        assert headers["Authorization"] == "Bearer token-prueba"
        if "v_kpis" in json["query"]:
            return _Resp(_respuesta([("reportes_30d", "INTEGER"), ("pct_clasificado_ia_30d", "FLOAT")], [["6", "0.4"]]))
        if "v_top_numeros_30d" in json["query"]:
            return _Resp(_respuesta([("numero_enmascarado", "STRING"), ("reportes_30d", "INTEGER")], [["+57 300 ••• 4567", "3"]]))
        return _Resp(_respuesta([("fecha", "DATE"), ("reportes", "INTEGER")], [["2026-11-27", "2"]]))

    monkeypatch.setattr(analitica, "BQ_PROYECTO", "proyecto-prueba")
    monkeypatch.setattr(rutas, "BQ_PROYECTO", "proyecto-prueba")
    monkeypatch.setattr(gcp, "token", lambda: "token-prueba")
    monkeypatch.setattr(analitica.httpx, "post", post)
    analitica._cache.update(t=0.0, datos=None)
    yield llamadas
    analitica._cache.update(t=0.0, datos=None)


def test_filas_de_convierte_tipos():
    filas = analitica.filas_de(_respuesta(
        [("n", "INTEGER"), ("x", "FLOAT"), ("b", "BOOLEAN"), ("f", "DATE"), ("s", "STRING")],
        [["7", "0.25", "true", "2026-11-27", "hola"], [None, None, "false", None, None]]))
    assert filas[0] == {"n": 7, "x": 0.25, "b": True, "f": "2026-11-27", "s": "hola"}
    assert filas[1] == {"n": None, "x": None, "b": False, "f": None, "s": None}


def test_sin_bigquery_responde_404(cliente, gw):
    r = cliente.get("/api/analitica", headers=gw)
    assert r.status_code == 404


def test_directo_sin_gateway_403(cliente):
    assert cliente.get("/api/analitica").status_code == 403


def test_tablero_un_json_con_todas_las_vistas(cliente, gw, bq):
    r = cliente.get("/api/analitica", headers=gw)
    assert r.status_code == 200
    d = r.json()
    assert set(analitica.CONSULTAS) <= set(d)
    assert d["kpis"][0] == {"reportes_30d": 6, "pct_clasificado_ia_30d": 0.4}
    assert d["top"][0]["numero_enmascarado"] == "+57 300 ••• 4567"
    assert d["incompletas"] == [] and d["nodo"] == "JE"
    assert "max-age" in r.headers["cache-control"]
    assert len(bq) == len(analitica.CONSULTAS)


def test_cache_no_vuelve_a_consultar(cliente, gw, bq):
    cliente.get("/api/analitica", headers=gw)
    cliente.get("/api/analitica", headers=gw)
    assert len(bq) == len(analitica.CONSULTAS)     # la segunda vez sale de memoria


def test_sql_solo_con_constantes(bq):
    analitica.datos_tablero(forzar=True)
    for sql in bq:
        assert sql.startswith("SELECT * FROM `proyecto-prueba.centinela_analitica.v_")


def test_una_vista_caida_no_tumba_el_tablero(cliente, gw, bq, monkeypatch):
    original = analitica.httpx.post

    def post(url, headers=None, json=None, timeout=None):
        if "v_mapa" in json["query"]:
            return _Resp({}, 500)
        return original(url, headers=headers, json=json, timeout=timeout)

    monkeypatch.setattr(analitica.httpx, "post", post)
    d = cliente.get("/api/analitica", headers=gw).json()
    assert d["incompletas"] == ["mapa"] and d["mapa"] == [] and d["kpis"]


def test_bigquery_caido_responde_503(cliente, gw, bq, monkeypatch):
    monkeypatch.setattr(analitica.httpx, "post", lambda *a, **k: _Resp({}, 500))
    assert cliente.get("/api/analitica", headers=gw).status_code == 503
