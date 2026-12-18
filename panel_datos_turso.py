"""
Panel local de observabilidad y auditoría de datos en Turso (SOLO LECTURA).

Ejecutar localmente desde .venv:
    .venv/bin/streamlit run panel_datos_turso.py

Nunca ejecuta escrituras (INSERT/UPDATE/DELETE/DDL) ni modifica api_promos.py.
"""

from __future__ import annotations

import base64
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import altair as alt
import pandas as pd
import requests
import streamlit as st

TZ_ART = timezone(timedelta(hours=-3))
TURSO_TIMEOUT_SECONDS = 20.0

DIAS_SEMANA = [
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
]
DIAS_NORM_MAP = {
    "lunes": "Lunes",
    "martes": "Martes",
    "miercoles": "Miércoles",
    "jueves": "Jueves",
    "viernes": "Viernes",
    "sabado": "Sábado",
    "domingo": "Domingo",
}

RUBROS_ESPERADOS = [
    "Supermercados",
    "Combustibles",
    "Gastronomía",
    "Farmacias y Perfumerías",
    "Carnicerías y Granjas",
    "Indumentaria y Shoppings",
    "Deportes y Calzado",
    "Cines, Librerías y Ocio",
    "Electro y Tecnología",
    "Hogar y Construcción",
    "Comercios de Barrio",
    "Ferias y Mercados",
    "Turismo",
    "Mascotas",
    "Educación",
    "Transporte y Movilidad",
    "Otros",
]

_SQL_MUTACION_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK)\b",
    flags=re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Carga de credenciales (.env) y cliente Turso estrictamente SOLO LECTURA
# ---------------------------------------------------------------------------

def cargar_credenciales_turso(env_path: Optional[Path] = None) -> Tuple[str, str]:
    """Lee TURSO_DATABASE_URL y TURSO_AUTH_TOKEN desde entorno o archivo .env local."""
    valores: Dict[str, str] = {}
    ruta = env_path or (Path(__file__).resolve().parent / ".env")
    if ruta.is_file():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            limpia = linea.strip()
            if not limpia or limpia.startswith("#") or "=" not in limpia:
                continue
            clave, valor = limpia.split("=", 1)
            clave = clave.strip()
            valor = valor.strip().strip('"').strip("'")
            if clave:
                valores[clave] = valor

    turso_url = (os.getenv("TURSO_DATABASE_URL") or valores.get("TURSO_DATABASE_URL") or "").strip()
    turso_token = (os.getenv("TURSO_AUTH_TOKEN") or valores.get("TURSO_AUTH_TOKEN") or "").strip()
    return turso_url, turso_token


def _turso_pipeline_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    elif url.startswith("wss://"):
        url = "https://" + url[len("wss://"):]
    elif url.startswith("ws://"):
        url = "http://" + url[len("ws://"):]
    if not url.endswith("/v2/pipeline"):
        url = f"{url}/v2/pipeline"
    return url


def _turso_encode_arg(value: Any) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    return {"type": "text", "value": str(value)}


def _turso_decode_value(cell: dict) -> Any:
    tipo = cell.get("type")
    if tipo == "null":
        return None
    if tipo == "integer":
        return int(cell["value"])
    if tipo == "float":
        return float(cell["value"])
    if tipo == "text":
        return str(cell["value"])
    if tipo == "blob":
        return base64.b64decode(cell.get("base64", ""))
    return cell.get("value")


def validar_sql_solo_lectura(sql: str) -> None:
    """Garantiza que únicamente se ejecuten consultas SELECT o PRAGMA."""
    sin_comentarios = re.sub(r"--[^\n]*", " ", sql)
    sin_comentarios = re.sub(r"/\*.*?\*/", " ", sin_comentarios, flags=re.S)
    limpia = sin_comentarios.strip()
    if not limpia:
        raise ValueError("Consulta SQL vacía.")
    if ";" in limpia.rstrip(";"):
        raise ValueError("No se permiten múltiples sentencias SQL.")
    primera = limpia.split(None, 1)[0].upper()
    if primera not in {"SELECT", "PRAGMA", "WITH"}:
        raise ValueError(f"Operación bloqueada (solo lectura): '{primera}' no permitido.")
    if _SQL_MUTACION_RE.search(limpia):
        raise ValueError("Operación bloqueada (solo lectura): sentencia contiene verbo de escritura.")


def turso_query_readonly(
    turso_url: str,
    turso_token: str,
    sql: str,
    params: Sequence[Any] = (),
    timeout: float = TURSO_TIMEOUT_SECONDS,
) -> List[dict]:
    """Ejecuta una única consulta de solo lectura contra Turso (/v2/pipeline)."""
    validar_sql_solo_lectura(sql)
    pipeline_url = _turso_pipeline_url(turso_url)
    stmt: dict = {"sql": sql}
    if params:
        stmt["args"] = [_turso_encode_arg(v) for v in params]

    resp = requests.post(
        pipeline_url,
        headers={
            "Authorization": f"Bearer {turso_token}",
            "Content-Type": "application/json",
        },
        json={"requests": [{"type": "execute", "stmt": stmt}, {"type": "close"}]},
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()
    results = body.get("results", [])
    if not results:
        return []
    entry = results[0]
    if entry.get("type") == "error":
        err = entry.get("error") or {}
        raise RuntimeError(f"{err.get('code', 'TURSO_ERROR')}: {err.get('message', 'Error en Turso')}")
    res = (entry.get("response") or {}).get("result") or {}
    cols = [c["name"] for c in res.get("cols", [])]
    return [
        {col: _turso_decode_value(cell) for col, cell in zip(cols, row)}
        for row in res.get("rows", [])
    ]


# ---------------------------------------------------------------------------
# Normalización y lógica analítica pura (cobertura, auditoría y métricas)
# ---------------------------------------------------------------------------

def normalizar_texto(texto: Any) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower()).strip()


def es_promo_vigente(row: dict) -> bool:
    activa = int(row.get("activa") or 0) == 1
    estado = str(row.get("estado_auditoria") or "Verificada").strip()
    return activa and estado != "Vencida"


def extraer_dias_promo(dias_semana: Any) -> Tuple[List[str], bool]:
    """Devuelve (lista_de_dias_cubiertos, es_todos_los_dias)."""
    norm = normalizar_texto(dias_semana)
    if not norm or "todos los dias" in norm or norm == "todos":
        return list(DIAS_SEMANA), True
    encontrados = [
        nombre
        for clave, nombre in DIAS_NORM_MAP.items()
        if re.search(rf"\b{re.escape(clave)}\b", norm)
    ]
    if len(encontrados) == 7:
        return list(DIAS_SEMANA), True
    return encontrados, False


def construir_matriz_entidad_dia(
    promos_vigentes: List[dict],
    incluir_todos_los_dias: bool = True,
) -> pd.DataFrame:
    """Construye la matriz de cantidad de promos vigentes por Entidad × Día de la semana."""
    if not promos_vigentes:
        cols = ["Entidad"] + DIAS_SEMANA + ["Todos los días", "Total vigentes"]
        return pd.DataFrame(columns=cols)

    conteo: Dict[str, Dict[str, int]] = {}
    for p in promos_vigentes:
        entidad = str(p.get("entidad") or "Sin entidad").strip() or "Sin entidad"
        fila = conteo.setdefault(
            entidad,
            {d: 0 for d in DIAS_SEMANA} | {"Todos los días": 0, "Total vigentes": 0},
        )
        fila["Total vigentes"] += 1
        dias, es_todos = extraer_dias_promo(p.get("dias_semana"))
        if es_todos:
            fila["Todos los días"] += 1
            if incluir_todos_los_dias:
                for d in DIAS_SEMANA:
                    fila[d] += 1
        else:
            for d in dias:
                fila[d] += 1

    df = pd.DataFrame.from_dict(conteo, orient="index").reset_index().rename(columns={"index": "Entidad"})
    df = df.sort_values(by=["Total vigentes", "Entidad"], ascending=[False, True]).reset_index(drop=True)
    return df


def calcular_distribucion_rubros(promos_vigentes: List[dict]) -> pd.DataFrame:
    """Agrupa promos vigentes por rubro con métricas de cobertura y descuento promedio."""
    if not promos_vigentes:
        return pd.DataFrame(
            columns=["Rubro", "Promos vigentes", "% del total", "Entidades", "% OFF promedio", "Con tope > 0"]
        )

    total = len(promos_vigentes)
    grupos: Dict[str, List[dict]] = {}
    for p in promos_vigentes:
        rubro = str(p.get("rubro") or "Sin rubro").strip() or "Sin rubro"
        grupos.setdefault(rubro, []).append(p)

    filas = []
    for rubro, items in grupos.items():
        pcts = [float(x.get("porcentaje") or 0) for x in items if float(x.get("porcentaje") or 0) > 0]
        con_tope = sum(1 for x in items if float(x.get("tope_reintegro") or 0) > 0)
        entidades = len({str(x.get("entidad") or "").strip() for x in items if x.get("entidad")})
        filas.append({
            "Rubro": rubro,
            "Promos vigentes": len(items),
            "% del total": round((len(items) / total) * 100.0, 1),
            "Entidades": entidades,
            "% OFF promedio": round(sum(pcts) / len(pcts), 1) if pcts else 0.0,
            "Con tope > 0": con_tope,
        })

    df = pd.DataFrame(filas).sort_values(by=["Promos vigentes", "Rubro"], ascending=[False, True]).reset_index(drop=True)
    return df


def _clave_comercio_limpia(nombre: Any) -> str:
    txt = normalizar_texto(re.sub(r"\([^)]*\)", " ", str(nombre or "")))
    txt = re.sub(r"[^a-z0-9 ]+", " ", txt)
    tokens_ruido = {"supermercado", "supermercados", "hipermercado", "farmacia", "farmacias", "tienda", "online"}
    tokens = [t for t in txt.split() if t and t not in tokens_ruido]
    return " ".join(tokens) if tokens else txt.strip()


def detectar_duplicados_sospechosos(
    promos_vigentes: List[dict],
    umbral_similitud: float = 0.82,
) -> pd.DataFrame:
    """Detecta posibles duplicados dentro de la misma entidad (comercio igual o muy parecido)."""
    por_entidad: Dict[str, List[dict]] = {}
    for p in promos_vigentes:
        ent_key = normalizar_texto(p.get("entidad"))
        por_entidad.setdefault(ent_key, []).append(p)

    hallazgos: List[dict] = []
    for items in por_entidad.values():
        n = len(items)
        for i in range(n):
            a = items[i]
            com_a_raw = str(a.get("comercio") or "").strip()
            com_a = normalizar_texto(com_a_raw)
            clave_a = _clave_comercio_limpia(com_a_raw)
            if not com_a:
                continue
            for j in range(i + 1, n):
                b = items[j]
                com_b_raw = str(b.get("comercio") or "").strip()
                com_b = normalizar_texto(com_b_raw)
                clave_b = _clave_comercio_limpia(com_b_raw)
                if not com_b:
                    continue

                motivo = ""
                ratio = SequenceMatcher(None, clave_a or com_a, clave_b or com_b).ratio()

                if com_a == com_b:
                    motivo = "Nombre exacto repetido"
                    ratio = 1.0
                elif clave_a and clave_a == clave_b:
                    motivo = "Mismo comercio normalizado"
                    ratio = max(ratio, 0.96)
                elif (
                    clave_a
                    and clave_b
                    and min(len(clave_a), len(clave_b)) >= 4
                    and (
                        re.search(rf"\b{re.escape(clave_a)}\b", clave_b)
                        or re.search(rf"\b{re.escape(clave_b)}\b", clave_a)
                    )
                ):
                    motivo = "Un nombre contiene al otro"
                    ratio = max(ratio, 0.85)
                elif ratio >= umbral_similitud:
                    motivo = f"Alta similitud ({ratio:.0%})"

                if motivo:
                    hallazgos.append({
                        "Entidad": a.get("entidad"),
                        "ID 1": a.get("id"),
                        "Comercio 1": com_a_raw,
                        "Días 1": a.get("dias_semana"),
                        "% 1": a.get("porcentaje"),
                        "Tope 1": a.get("tope_reintegro"),
                        "ID 2": b.get("id"),
                        "Comercio 2": com_b_raw,
                        "Días 2": b.get("dias_semana"),
                        "% 2": b.get("porcentaje"),
                        "Tope 2": b.get("tope_reintegro"),
                        "Similitud": round(ratio, 2),
                        "Motivo": motivo,
                        "Fuente 1": a.get("fuente"),
                        "Fuente 2": b.get("fuente"),
                    })

    if not hallazgos:
        return pd.DataFrame(
            columns=[
                "Entidad", "ID 1", "Comercio 1", "Días 1", "% 1", "Tope 1",
                "ID 2", "Comercio 2", "Días 2", "% 2", "Tope 2",
                "Similitud", "Motivo", "Fuente 1", "Fuente 2",
            ]
        )

    return pd.DataFrame(hallazgos).sort_values(
        by=["Similitud", "Entidad", "ID 1"], ascending=[False, True, True]
    ).reset_index(drop=True)


def detectar_topes_cero_o_nulos(promos_vigentes: List[dict]) -> pd.DataFrame:
    """Devuelve promos vigentes cuyo tope_reintegro es 0, negativo o nulo."""
    filas = []
    for p in promos_vigentes:
        tope_raw = p.get("tope_reintegro")
        try:
            tope_num = float(tope_raw) if tope_raw is not None and str(tope_raw).strip() != "" else None
        except (TypeError, ValueError):
            tope_num = None
        if tope_num is None or tope_num <= 0:
            filas.append({
                "ID": p.get("id"),
                "Entidad": p.get("entidad"),
                "Rubro": p.get("rubro"),
                "Comercio": p.get("comercio"),
                "% OFF": p.get("porcentaje"),
                "Tope": "NULL" if tope_num is None else int(tope_num),
                "Frecuencia tope": p.get("frecuencia_tope"),
                "Días": p.get("dias_semana"),
                "Fuente": p.get("fuente"),
                "Fecha fin": p.get("fecha_fin"),
            })
    if not filas:
        return pd.DataFrame(
            columns=["ID", "Entidad", "Rubro", "Comercio", "% OFF", "Tope", "Frecuencia tope", "Días", "Fuente", "Fecha fin"]
        )
    return pd.DataFrame(filas).sort_values(by=["Entidad", "Comercio"]).reset_index(drop=True)


def detectar_nombres_sospechosos(promos_vigentes: List[dict]) -> pd.DataFrame:
    """Detecta comercios con paréntesis, slugs raros, URLs, guiones bajos o texto anómalo."""
    filas = []
    for p in promos_vigentes:
        comercio = str(p.get("comercio") or "").strip()
        motivos: List[str] = []

        if not comercio or len(comercio) < 2:
            motivos.append("Nombre vacío o demasiado corto")
        if "(" in comercio or ")" in comercio:
            motivos.append("Contiene paréntesis")
        if "[" in comercio or "]" in comercio:
            motivos.append("Contiene corchetes")
        if re.search(r"[a-z0-9]+-[a-z0-9]+-[a-z0-9]+", comercio, flags=re.I) or re.search(r"[a-z]+-[a-z0-9]+", comercio):
            motivos.append("Posible slug con guiones")
        if "_" in comercio:
            motivos.append("Contiene guión bajo (_)")
        if re.search(r"https?://|www\.|\.com\b|\.ar\b", comercio, flags=re.I):
            motivos.append("Parece URL o dominio")
        if len(comercio) > 55:
            motivos.append(f"Nombre muy largo ({len(comercio)} chars)")
        if comercio and comercio.isdigit():
            motivos.append("Solo dígitos")

        if motivos:
            filas.append({
                "ID": p.get("id"),
                "Entidad": p.get("entidad"),
                "Comercio": comercio,
                "Rubro": p.get("rubro"),
                "% OFF": p.get("porcentaje"),
                "Motivo": " · ".join(motivos),
                "Fuente": p.get("fuente"),
            })

    if not filas:
        return pd.DataFrame(columns=["ID", "Entidad", "Comercio", "Rubro", "% OFF", "Motivo", "Fuente"])
    return pd.DataFrame(filas).sort_values(by=["Entidad", "Comercio"]).reset_index(drop=True)


def detectar_vencidas_aun_vigentes(
    promos_vigentes: List[dict],
    hoy_art: Optional[datetime] = None,
) -> pd.DataFrame:
    """Detecta promos activas/no vencidas cuya fecha_fin ya pasó (o tiene formato inválido)."""
    ref = hoy_art or datetime.now(TZ_ART)
    hoy_iso = ref.strftime("%Y-%m-%d")
    hoy_date = ref.date()

    filas = []
    for p in promos_vigentes:
        fecha_fin = str(p.get("fecha_fin") or "").strip()
        if not fecha_fin:
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha_fin):
            if fecha_fin < hoy_iso:
                try:
                    dt_fin = datetime.strptime(fecha_fin, "%Y-%m-%d").date()
                    dias_vencida: Any = (hoy_date - dt_fin).days
                except ValueError:
                    dias_vencida = "?"
                filas.append({
                    "ID": p.get("id"),
                    "Entidad": p.get("entidad"),
                    "Comercio": p.get("comercio"),
                    "Rubro": p.get("rubro"),
                    "% OFF": p.get("porcentaje"),
                    "Fecha fin": fecha_fin,
                    "Días vencida": dias_vencida,
                    "Estado auditoría": p.get("estado_auditoria") or "Verificada",
                    "Fuente": p.get("fuente"),
                    "Última verificación": p.get("ultima_verificacion") or "",
                })
        else:
            filas.append({
                "ID": p.get("id"),
                "Entidad": p.get("entidad"),
                "Comercio": p.get("comercio"),
                "Rubro": p.get("rubro"),
                "% OFF": p.get("porcentaje"),
                "Fecha fin": fecha_fin,
                "Días vencida": "Formato inválido",
                "Estado auditoría": p.get("estado_auditoria") or "Verificada",
                "Fuente": p.get("fuente"),
                "Última verificación": p.get("ultima_verificacion") or "",
            })

    if not filas:
        return pd.DataFrame(
            columns=[
                "ID", "Entidad", "Comercio", "Rubro", "% OFF",
                "Fecha fin", "Días vencida", "Estado auditoría", "Fuente", "Última verificación",
            ]
        )
    return pd.DataFrame(filas).sort_values(by=["Fecha fin", "Entidad"]).reset_index(drop=True)


def _normalizar_lista_valores(valor: Any) -> List[str]:
    if valor is None:
        return []
    if isinstance(valor, list):
        return [str(v).strip() for v in valor if str(v or "").strip()]
    if isinstance(valor, str):
        return [p.strip() for p in valor.split(",") if p.strip()]
    return [str(valor).strip()] if str(valor).strip() else []


def analizar_metricas_asistente(metricas_rows: List[dict]) -> dict:
    """Resume eventos de metricas_uso enfocados en /asistente (bancos, rubros, cached vs fallback)."""
    eventos_cnt: Counter = Counter()
    bancos_cnt: Counter = Counter()
    bancos_lbl: Dict[str, str] = {}
    rubros_cnt: Counter = Counter()
    rubros_lbl: Dict[str, str] = {}
    consultas_cnt: Counter = Counter()
    consultas_lbl: Dict[str, str] = {}

    total_asistente = 0
    cached_n = 0
    fallback_n = 0
    ia_viva_n = 0
    con_monto_n = 0
    detalle_asistente: List[dict] = []

    def _sumar(cnt: Counter, lbls: Dict[str, str], val: str) -> None:
        limpio = re.sub(r"\s+", " ", str(val or "")).strip()
        clave = normalizar_texto(limpio)
        if not clave:
            return
        cnt[clave] += 1
        lbls.setdefault(clave, limpio)

    for row in metricas_rows:
        evento = str(row.get("evento") or "").strip()
        detalle_raw = str(row.get("detalle") or "").strip()
        if evento:
            eventos_cnt[evento] += 1

        parsed: Optional[dict] = None
        if detalle_raw.startswith("{"):
            try:
                obj = json.loads(detalle_raw)
                if isinstance(obj, dict):
                    parsed = obj
            except ValueError:
                parsed = None

        es_asistente = normalizar_texto(evento) == "consulta_asistente"
        if es_asistente:
            total_asistente += 1
            es_cached = bool(parsed.get("cached")) if parsed else False
            es_fallback = bool(parsed.get("fallback")) if parsed else False
            es_monto = bool(parsed.get("con_monto")) if parsed else False

            if es_cached:
                cached_n += 1
            elif es_fallback:
                fallback_n += 1
            else:
                ia_viva_n += 1
            if es_monto:
                con_monto_n += 1

            if parsed:
                for b in _normalizar_lista_valores(parsed.get("bancos")):
                    _sumar(bancos_cnt, bancos_lbl, b)
                for r in _normalizar_lista_valores(parsed.get("rubros")):
                    _sumar(rubros_cnt, rubros_lbl, r)
                consulta_txt = str(parsed.get("consulta") or parsed.get("pregunta") or "").strip()
                if consulta_txt:
                    _sumar(consultas_cnt, consultas_lbl, consulta_txt)
                detalle_asistente.append({
                    "ID": row.get("id"),
                    "Fecha (ART)": row.get("fecha_hora"),
                    "Consulta": consulta_txt,
                    "Bancos": ", ".join(_normalizar_lista_valores(parsed.get("bancos"))) or "Todos",
                    "Rubros": ", ".join(_normalizar_lista_valores(parsed.get("rubros"))) or "—",
                    "Día": parsed.get("dia") or "—",
                    "Con monto": "Sí" if es_monto else "No",
                    "Modo": "Cached" if es_cached else ("Fallback" if es_fallback else "IA en vivo"),
                })

    return {
        "total_eventos": len(metricas_rows),
        "eventos_por_tipo": dict(eventos_cnt.most_common()),
        "total_asistente": total_asistente,
        "cached": cached_n,
        "fallback": fallback_n,
        "ia_viva": ia_viva_n,
        "con_monto": con_monto_n,
        "tasa_cached_pct": round((cached_n / total_asistente) * 100.0, 1) if total_asistente else 0.0,
        "tasa_fallback_pct": round((fallback_n / total_asistente) * 100.0, 1) if total_asistente else 0.0,
        "tasa_ia_viva_pct": round((ia_viva_n / total_asistente) * 100.0, 1) if total_asistente else 0.0,
        "top_bancos": pd.DataFrame(
            [{"Banco": bancos_lbl[k], "Consultas": v} for k, v in bancos_cnt.most_common(15)]
        ),
        "top_rubros": pd.DataFrame(
            [{"Rubro": rubros_lbl[k], "Consultas": v} for k, v in rubros_cnt.most_common(15)]
        ),
        "top_consultas": pd.DataFrame(
            [{"Consulta": consultas_lbl[k], "Cantidad": v} for k, v in consultas_cnt.most_common(15)]
        ),
        "detalle_asistente": pd.DataFrame(detalle_asistente),
    }


# ---------------------------------------------------------------------------
# Carga cacheada desde Turso (solo lectura)
# ---------------------------------------------------------------------------

@st.cache_data(ttl=180, show_spinner="Consultando Turso en modo solo lectura...")
def cargar_snapshot_turso(turso_url: str, turso_token: str) -> dict:
    tablas_rows = turso_query_readonly(
        turso_url,
        turso_token,
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name",
    )
    tablas = {str(r["name"]) for r in tablas_rows if r.get("name")}

    promos: List[dict] = []
    if "promociones" in tablas:
        promos = turso_query_readonly(
            turso_url,
            turso_token,
            """
            SELECT id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                   porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                   cuotas_sin_interes, vigencia_detalle, fuente, activa,
                   ultima_actualizacion, fecha_fin, estado_auditoria,
                   COALESCE(reportes, 0) AS reportes,
                   COALESCE(reportes_count, 0) AS reportes_count,
                   COALESCE(en_revision, 0) AS en_revision,
                   ultima_verificacion, url_fuente
            FROM promociones
            ORDER BY id DESC
            """,
        )

    metricas: List[dict] = []
    if "metricas_uso" in tablas:
        metricas = turso_query_readonly(
            turso_url,
            turso_token,
            "SELECT id, fecha_hora, evento, detalle FROM metricas_uso ORDER BY id DESC LIMIT 5000",
        )

    errores: List[dict] = []
    if "errores_app" in tablas:
        errores = turso_query_readonly(
            turso_url,
            turso_token,
            "SELECT id, fecha_hora, origen, mensaje, detalle FROM errores_app ORDER BY id DESC LIMIT 200",
        )

    logs_act: List[dict] = []
    if "log_actualizaciones" in tablas:
        logs_act = turso_query_readonly(
            turso_url,
            turso_token,
            """
            SELECT id, fecha_hora, origen, fuentes_ok, promos_activas, promos_dadas_baja, detalle
            FROM log_actualizaciones
            ORDER BY id DESC
            LIMIT 25
            """,
        )

    reportes_u: List[dict] = []
    if "reportes_usuarios" in tablas:
        reportes_u = turso_query_readonly(
            turso_url,
            turso_token,
            "SELECT id, promo_id, motivo, fecha_hora FROM reportes_usuarios ORDER BY id DESC LIMIT 100",
        )

    return {
        "tablas": sorted(tablas),
        "promos": promos,
        "metricas": metricas,
        "errores": errores,
        "logs_actualizaciones": logs_act,
        "reportes_usuarios": reportes_u,
        "consultado_en": datetime.now(TZ_ART).strftime("%d/%m/%Y %H:%M:%S ART"),
    }


# ---------------------------------------------------------------------------
# Interfaz Streamlit
# ---------------------------------------------------------------------------

def render_app() -> None:
    st.set_page_config(
        page_title="Panel de Datos Turso · Radar de Promociones",
        page_icon="📊",
        layout="wide",
    )

    turso_url, turso_token = cargar_credenciales_turso()

    st.title("📊 Panel Local de Datos — Turso (Solo Lectura)")
    if not turso_url or not turso_token:
        st.error(
            "No se encontraron `TURSO_DATABASE_URL` y `TURSO_AUTH_TOKEN` en `.env` ni en el entorno. "
            "Verificá tu archivo `.env` local."
        )
        st.stop()

    host_seguro = urlparse(_turso_pipeline_url(turso_url)).hostname or "turso.io"

    with st.sidebar:
        st.subheader("🔌 Conexión Turso")
        st.success(f"Solo lectura · `{host_seguro}`")
        if st.button("🔄 Refrescar datos", width="stretch"):
            st.cache_data.clear()
            st.rerun()

        st.divider()
        st.subheader("⚙️ Opciones del panel")
        incluir_todos_dias = st.toggle(
            "Incluir 'Todos los días' en cada día",
            value=True,
            help="Si se desactiva, el heatmap muestra solo promociones asignadas explícitamente a cada día.",
        )
        umbral_dup = st.slider(
            "Umbral de similitud para duplicados",
            min_value=0.70,
            max_value=0.95,
            value=0.82,
            step=0.02,
        )
        ventana_metricas = st.selectbox(
            "Ventana de métricas de uso",
            options=["Todo el historial", "Últimos 30 días", "Últimos 7 días"],
            index=0,
        )

    try:
        snap = cargar_snapshot_turso(turso_url, turso_token)
    except Exception as exc:
        st.error(f"Error consultando Turso (solo lectura): {exc}")
        st.stop()

    promos_todas = snap["promos"]
    promos_vigentes = [p for p in promos_todas if es_promo_vigente(p)]
    promos_inactivas = len(promos_todas) - len(promos_vigentes)

    entidades_todas = sorted({str(p.get("entidad") or "").strip() for p in promos_todas if p.get("entidad")})
    entidades_vigentes = sorted({str(p.get("entidad") or "").strip() for p in promos_vigentes if p.get("entidad")})
    entidades_sin_vigentes = [e for e in entidades_todas if e not in set(entidades_vigentes)]

    df_matriz = construir_matriz_entidad_dia(promos_vigentes, incluir_todos_los_dias=incluir_todos_dias)
    df_rubros = calcular_distribucion_rubros(promos_vigentes)
    df_duplicados = detectar_duplicados_sospechosos(promos_vigentes, umbral_similitud=umbral_dup)
    df_tope_cero = detectar_topes_cero_o_nulos(promos_vigentes)
    df_nombres_raros = detectar_nombres_sospechosos(promos_vigentes)
    df_vencidas_activas = detectar_vencidas_aun_vigentes(promos_vigentes)

    metricas_filtradas = snap["metricas"]
    if ventana_metricas != "Todo el historial":
        dias_v = 7 if "7" in ventana_metricas else 30
        corte = (datetime.now(TZ_ART) - timedelta(days=dias_v)).strftime("%Y-%m-%d %H:%M:%S")
        metricas_filtradas = [
            m for m in metricas_filtradas if str(m.get("fecha_hora") or "") >= corte
        ]
    resumen_metricas = analizar_metricas_asistente(metricas_filtradas)

    with st.sidebar:
        st.divider()
        st.caption(f"Última lectura: {snap['consultado_en']}")
        st.caption(f"Tablas en Turso: {', '.join(snap['tablas'])}")
        if snap["logs_actualizaciones"]:
            ult = snap["logs_actualizaciones"][0]
            st.caption(f"Última corrida scraper: {ult.get('fecha_hora')} ({ult.get('origen')})")

    # KPIs principales
    total_hallazgos = (
        len(df_duplicados) + len(df_tope_cero) + len(df_nombres_raros) + len(df_vencidas_activas)
    )
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Promos vigentes", len(promos_vigentes), f"{promos_inactivas} inactivas/vencidas")
    c2.metric("Entidades con promos", len(entidades_vigentes), f"{len(entidades_sin_vigentes)} vacías")
    c3.metric("Hallazgos de calidad", total_hallazgos)
    c4.metric("Consultas /asistente", resumen_metricas["total_asistente"])
    c5.metric("Errores reportados", len(snap["errores"]))

    tab_cobertura, tab_auditoria, tab_metricas = st.tabs(
        ["🗺️ Cobertura de promos", "🩺 Auditoría de calidad", "📈 Métricas de uso y errores"]
    )

    # ------------------------------------------------------------------
    # TAB 1: COBERTURA
    # ------------------------------------------------------------------
    with tab_cobertura:
        st.subheader("Cobertura Entidad × Día de la semana")

        # Alertas de bancos o días vacíos
        dias_vacios = [d for d in DIAS_SEMANA if (df_matriz[d].sum() == 0 if not df_matriz.empty else True)]
        if entidades_sin_vigentes:
            st.warning(
                f"Entidades presentes en la base pero con **0 promos vigentes**: {', '.join(entidades_sin_vigentes)}"
            )
        if dias_vacios:
            st.error(f"Días de la semana sin ninguna promoción vigente: {', '.join(dias_vacios)}")

        if not df_matriz.empty:
            entidades_con_huecos = df_matriz[df_matriz[DIAS_SEMANA].eq(0).any(axis=1)]["Entidad"].tolist()
            if entidades_con_huecos:
                st.info(
                    f"Entidades con al menos un día en 0 ({len(entidades_con_huecos)}): "
                    + ", ".join(entidades_con_huecos)
                )

            df_heat = df_matriz.melt(
                id_vars=["Entidad", "Total vigentes"],
                value_vars=DIAS_SEMANA,
                var_name="Día",
                value_name="Cantidad",
            )
            orden_entidades = df_matriz["Entidad"].tolist()
            altura = max(280, min(900, 32 * len(orden_entidades) + 60))

            base = alt.Chart(df_heat).encode(
                x=alt.X("Día:O", sort=DIAS_SEMANA, title=None, axis=alt.Axis(orient="top", labelAngle=0)),
                y=alt.Y("Entidad:O", sort=orden_entidades, title=None),
                tooltip=["Entidad", "Día", "Cantidad", "Total vigentes"],
            )
            rect = base.mark_rect(stroke="#E2E8F0", strokeWidth=1).encode(
                color=alt.condition(
                    alt.datum.Cantidad == 0,
                    alt.value("#FEE2E2"),
                    alt.Color("Cantidad:Q", scale=alt.Scale(scheme="blues"), title="Promos"),
                )
            )
            text = base.mark_text(fontSize=12, fontWeight="bold").encode(
                text="Cantidad:Q",
                color=alt.condition(
                    alt.datum.Cantidad == 0,
                    alt.value("#991B1B"),
                    alt.value("#0F172A"),
                ),
            )
            st.altair_chart((rect + text).properties(height=altura), width="stretch")

            with st.expander("Ver tabla numérica completa (Entidad × Día)", expanded=False):
                st.dataframe(df_matriz, width="stretch", hide_index=True)
        else:
            st.warning("No hay promociones vigentes en la tabla `promociones`.")

        st.divider()
        st.subheader("Distribución por Rubro")
        rubros_presentes = set(df_rubros["Rubro"].tolist()) if not df_rubros.empty else set()
        rubros_faltantes = [r for r in RUBROS_ESPERADOS if r not in rubros_presentes]
        if rubros_faltantes:
            st.warning(f"Rubros esperados con **0 promos vigentes**: {', '.join(rubros_faltantes)}")

        if not df_rubros.empty:
            col_chart, col_tbl = st.columns([1.2, 1])
            with col_chart:
                chart_rubros = (
                    alt.Chart(df_rubros)
                    .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
                    .encode(
                        x=alt.X("Promos vigentes:Q", title="Cantidad de promos vigentes"),
                        y=alt.Y("Rubro:N", sort="-x", title=None),
                        color=alt.value("#0033A0"),
                        tooltip=["Rubro", "Promos vigentes", "% del total", "Entidades", "% OFF promedio"],
                    )
                    .properties(height=max(280, 30 * len(df_rubros) + 40))
                )
                st.altair_chart(chart_rubros, width="stretch")
            with col_tbl:
                st.dataframe(df_rubros, width="stretch", hide_index=True)

    # ------------------------------------------------------------------
    # TAB 2: AUDITORÍA DE CALIDAD DE DATOS
    # ------------------------------------------------------------------
    with tab_auditoria:
        a1, a2, a3, a4 = st.columns(4)
        a1.metric("Posibles duplicados", len(df_duplicados))
        a2.metric("Tope en 0 o nulo", len(df_tope_cero))
        a3.metric("Nombres con paréntesis/slugs", len(df_nombres_raros))
        a4.metric("Vencidas aún vigentes", len(df_vencidas_activas))

        st.subheader("1. Posibles duplicados (mismo banco + comercio parecido)")
        if df_duplicados.empty:
            st.success("No se detectaron duplicados sospechosos con el umbral actual.")
        else:
            st.dataframe(df_duplicados, width="stretch", hide_index=True)

        st.subheader("2. Promos vencidas marcadas como vigentes")
        if df_vencidas_activas.empty:
            st.success("No hay promos vigentes con `fecha_fin` vencida.")
        else:
            st.dataframe(df_vencidas_activas, width="stretch", hide_index=True)

        st.subheader("3. Nombres con paréntesis o slugs raros")
        if df_nombres_raros.empty:
            st.success("Todos los nombres de comercios vigentes se ven limpios.")
        else:
            st.dataframe(df_nombres_raros, width="stretch", hide_index=True)

        st.subheader("4. Promos vigentes con tope en 0 o nulo")
        if df_tope_cero.empty:
            st.success("Todas las promos vigentes tienen tope numérico mayor a 0.")
        else:
            resumen_tope = (
                df_tope_cero.groupby(["Entidad", "Fuente"], dropna=False)
                .size()
                .reset_index(name="Promos sin tope")
                .sort_values("Promos sin tope", ascending=False)
            )
            col_r, col_d = st.columns([1, 2])
            with col_r:
                st.caption("Resumen por Entidad y Fuente")
                st.dataframe(resumen_tope, width="stretch", hide_index=True)
            with col_d:
                st.caption(f"Detalle ({len(df_tope_cero)} promociones)")
                st.dataframe(df_tope_cero, width="stretch", hide_index=True)

        with st.expander("Reportes comunitarios e historial de actualizaciones", expanded=False):
            en_rev = [
                {
                    "ID": p.get("id"),
                    "Entidad": p.get("entidad"),
                    "Comercio": p.get("comercio"),
                    "Reportes": max(int(p.get("reportes") or 0), int(p.get("reportes_count") or 0)),
                    "Estado": p.get("estado_auditoria"),
                }
                for p in promos_vigentes
                if int(p.get("en_revision") or 0) == 1
                or int(p.get("reportes") or 0) > 0
                or int(p.get("reportes_count") or 0) > 0
            ]
            st.markdown("**Promos con reportes / en revisión**")
            if en_rev:
                st.dataframe(pd.DataFrame(en_rev), width="stretch", hide_index=True)
            else:
                st.info("Sin promos en revisión actualmente.")

            if snap["logs_actualizaciones"]:
                st.markdown("**Últimas corridas de actualización (`log_actualizaciones`)**")
                st.dataframe(pd.DataFrame(snap["logs_actualizaciones"]), width="stretch", hide_index=True)

    # ------------------------------------------------------------------
    # TAB 3: MÉTRICAS DE USO Y ERRORES
    # ------------------------------------------------------------------
    with tab_metricas:
        tiene_metricas = "metricas_uso" in snap["tablas"]
        tiene_errores = "errores_app" in snap["tablas"]

        if not tiene_metricas and not tiene_errores:
            st.info("Las tablas `metricas_uso` y `errores_app` todavía no existen en Turso.")
        else:
            st.subheader(f"Uso de /asistente ({ventana_metricas})")
            if not tiene_metricas:
                st.info("La tabla `metricas_uso` no existe en Turso.")
            elif resumen_metricas["total_asistente"] == 0:
                st.info(
                    f"No hay eventos `consulta_asistente` en {ventana_metricas.lower()} "
                    f"(eventos totales en ventana: {resumen_metricas['total_eventos']})."
                )
            else:
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Consultas /asistente", resumen_metricas["total_asistente"])
                m2.metric(
                    "Tasa Cached",
                    f"{resumen_metricas['tasa_cached_pct']}%",
                    f"{resumen_metricas['cached']} respuestas",
                )
                m3.metric(
                    "Tasa Fallback",
                    f"{resumen_metricas['tasa_fallback_pct']}%",
                    f"{resumen_metricas['fallback']} respuestas",
                )
                m4.metric(
                    "IA en vivo (sin caché)",
                    f"{resumen_metricas['tasa_ia_viva_pct']}%",
                    f"{resumen_metricas['ia_viva']} respuestas",
                )

                df_modos = pd.DataFrame([
                    {"Modo": "IA en vivo", "Cantidad": resumen_metricas["ia_viva"]},
                    {"Modo": "Cached", "Cantidad": resumen_metricas["cached"]},
                    {"Modo": "Fallback", "Cantidad": resumen_metricas["fallback"]},
                ])
                chart_modos = (
                    alt.Chart(df_modos)
                    .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
                    .encode(
                        x=alt.X("Cantidad:Q", title="Cantidad de respuestas"),
                        y=alt.Y("Modo:N", sort=["IA en vivo", "Cached", "Fallback"], title=None),
                        color=alt.Color(
                            "Modo:N",
                            scale=alt.Scale(
                                domain=["IA en vivo", "Cached", "Fallback"],
                                range=["#16A34A", "#2563EB", "#DC2626"],
                            ),
                            legend=None,
                        ),
                        tooltip=["Modo", "Cantidad"],
                    )
                    .properties(height=140)
                )
                st.altair_chart(chart_modos, width="stretch")

                col_rub, col_ban = st.columns(2)
                with col_rub:
                    st.markdown("**Top Rubros consultados en /asistente**")
                    if not resumen_metricas["top_rubros"].empty:
                        chart_r = (
                            alt.Chart(resumen_metricas["top_rubros"])
                            .mark_bar(color="#0284C7")
                            .encode(
                                x="Consultas:Q",
                                y=alt.Y("Rubro:N", sort="-x", title=None),
                                tooltip=["Rubro", "Consultas"],
                            )
                            .properties(height=max(180, 28 * len(resumen_metricas["top_rubros"]) + 30))
                        )
                        st.altair_chart(chart_r, width="stretch")
                        st.dataframe(resumen_metricas["top_rubros"], width="stretch", hide_index=True)
                    else:
                        st.info("Sin rubros registrados en esta ventana.")

                with col_ban:
                    st.markdown("**Top Bancos / Billeteras consultados**")
                    if not resumen_metricas["top_bancos"].empty:
                        chart_b = (
                            alt.Chart(resumen_metricas["top_bancos"])
                            .mark_bar(color="#4F46E5")
                            .encode(
                                x="Consultas:Q",
                                y=alt.Y("Banco:N", sort="-x", title=None),
                                tooltip=["Banco", "Consultas"],
                            )
                            .properties(height=max(180, 28 * len(resumen_metricas["top_bancos"]) + 30))
                        )
                        st.altair_chart(chart_b, width="stretch")
                        st.dataframe(resumen_metricas["top_bancos"], width="stretch", hide_index=True)
                    else:
                        st.info("Sin filtros de banco registrados en esta ventana.")

                with st.expander("Ver consultas recientes de /asistente", expanded=False):
                    if not resumen_metricas["top_consultas"].empty:
                        st.markdown("**Consultas más repetidas**")
                        st.dataframe(resumen_metricas["top_consultas"], width="stretch", hide_index=True)
                    st.markdown("**Detalle cronológico**")
                    st.dataframe(resumen_metricas["detalle_asistente"], width="stretch", hide_index=True)

            if resumen_metricas["eventos_por_tipo"]:
                with st.expander("Otros tipos de eventos en `metricas_uso`", expanded=False):
                    df_ev = pd.DataFrame(
                        [{"Evento": k, "Cantidad": v} for k, v in resumen_metricas["eventos_por_tipo"].items()]
                    )
                    st.dataframe(df_ev, width="stretch", hide_index=True)

            st.divider()
            st.subheader("Últimos errores reportados (`errores_app`)")
            if not tiene_errores:
                st.info("La tabla `errores_app` no existe en Turso.")
            elif not snap["errores"]:
                st.success("No hay errores registrados en `errores_app`.")
            else:
                df_err = pd.DataFrame(snap["errores"]).rename(
                    columns={
                        "id": "ID",
                        "fecha_hora": "Fecha (ART)",
                        "origen": "Origen",
                        "mensaje": "Mensaje",
                        "detalle": "Detalle",
                    }
                )
                origenes_cnt = df_err["Origen"].value_counts().to_dict()
                st.caption(
                    "Distribución por origen: "
                    + " · ".join(f"**{k}**: {v}" for k, v in origenes_cnt.items())
                )
                st.dataframe(
                    df_err[["ID", "Fecha (ART)", "Origen", "Mensaje"]],
                    width="stretch",
                    hide_index=True,
                )
                for row in snap["errores"][:20]:
                    detalle = str(row.get("detalle") or "").strip()
                    if detalle:
                        with st.expander(
                            f"#{row.get('id')} · [{row.get('origen')}] {row.get('fecha_hora')} — {str(row.get('mensaje') or '')[:90]}"
                        ):
                            st.code(detalle, language="text")


if __name__ == "__main__":
    render_app()
