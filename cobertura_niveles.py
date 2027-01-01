"""
Controles diarios de robustez para Radar de Promociones:
  1. Truncamiento de APIs (limit == recibidas o páginas/totales incompletos).
  2. Saltos en escalas numéricas (`Nivel N`) y anclas críticas por entidad/comercio/día.
  3. Cobertura de paquetes/segmentos esperados por entidad y caídas fuertes vs snapshot anterior.
  4. Fuga de atribución en `MODO` (promos de bancos adheridos guardadas bajo entidad='MODO').

Módulo reutilizable desde `scripts/auditoria_diaria.py` y `actualizar_promos_turso.py`.
No realiza escrituras en Turso; únicamente analiza filas en memoria y un snapshot local en `logs/`.
"""

from __future__ import annotations

import json
from datetime import datetime
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = ROOT_DIR / "config" / "cobertura_entidades.json"
DEFAULT_SNAPSHOT_PATH = ROOT_DIR / "logs" / "cobertura_snapshot.json"

_RE_NIVEL_NUM = re.compile(r"\bnivel\s*([1-9])\b", flags=re.IGNORECASE)

_DIAS_CANONICOS: Tuple[Tuple[str, str], ...] = (
    ("lunes", "Lunes"),
    ("martes", "Martes"),
    ("miercoles", "Miércoles"),
    ("jueves", "Jueves"),
    ("viernes", "Viernes"),
    ("sabado", "Sábado"),
    ("domingo", "Domingo"),
)

_PATRONES_FUGA_MODO_DEFAULT: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"(?:^|[^a-z0-9])(macroselecta|macrobusiness|macropreferencial|banco\s+macro|macro)(?:$|[^a-z0-9])", re.I), "Banco Macro"),
    (re.compile(r"(?:^|[^a-z0-9])(banco\s+galicia|galicia|eminent)(?:$|[^a-z0-9])", re.I), "Banco Galicia"),
    (re.compile(r"(?:^|[^a-z0-9])(banco\s+santander|santander)(?:$|[^a-z0-9])", re.I), "Banco Santander"),
    (re.compile(r"(?:^|[^a-z0-9])(bbva)(?:$|[^a-z0-9])", re.I), "BBVA"),
    (re.compile(r"(?:^|[^a-z0-9])(tdbna|bna|semananacion|banco\s+nacion|banconacion)(?:$|[^a-z0-9])", re.I), "Banco Nación"),
    (re.compile(r"(?:^|[^a-z0-9])(banco\s+ciudad|bancociudad|buepp)(?:$|[^a-z0-9])", re.I), "Banco Ciudad"),
    (re.compile(r"(?:^|[^a-z0-9])(icbc|yoy)(?:$|[^a-z0-9])", re.I), "ICBC"),
    (re.compile(r"(?:^|[^a-z0-9])(comafi)(?:$|[^a-z0-9])", re.I), "Banco Comafi"),
    (re.compile(r"(?:^|[^a-z0-9])(supervielle|identite)(?:$|[^a-z0-9])", re.I), "Banco Supervielle"),
    (re.compile(r"(?:^|[^a-z0-9])(credicoop|cabal)(?:$|[^a-z0-9])", re.I), "Banco Credicoop"),
    (re.compile(r"(?:^|[^a-z0-9])(hipotecario)(?:$|[^a-z0-9])", re.I), "Banco Hipotecario"),
    (re.compile(r"(?:^|[^a-z0-9])(banco\s+patagonia|bancopatagonia)(?:$|[^a-z0-9])", re.I), "Banco Patagonia"),
)


def _norm(texto: Any) -> str:
    s = str(texto or "").strip().lower()
    if not s:
        return ""
    s = "".join(
        ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
    )
    return " ".join(s.split())


def _norm_dia(dias_raw: Any) -> str:
    s = _norm(dias_raw)
    if not s or "todos los dias" in s or "todos" == s:
        return "todos los dias"
    presentes = [es for clave, es in _DIAS_CANONICOS if clave in s]
    if len(presentes) == 7:
        return "todos los dias"
    if presentes:
        return ", ".join(_norm(p) for p in presentes)
    return s


# Alias de comercio SOLO para el control de niveles: PlayDigital publica la misma escala de
# niveles bajo nombres de comercio distintos (ej. "Lehonor" Nv1/Nv3 y "Lehonor Altura Wines Depo"
# Nv2/Nv4; "Vinoteca(s) Campos"). Sin esto se generan falsos "saltos".
_ALIAS_COMERCIO_NIVEL: Dict[str, str] = {
    "lehonoralturawinesdepo": "lehonor",
    "vinotecascampos": "vinotecacampos",
}


def _norm_comercio_nivel(comercio: Any) -> str:
    """Normaliza el comercio para agrupar niveles: sin tildes, apóstrofes ni espacios ("D' Onore" == "D'Onore")."""
    base = re.sub(r"[^a-z0-9]+", "", _norm(comercio))
    return _ALIAS_COMERCIO_NIVEL.get(base, base)


def _es_visible_activa(row: dict) -> bool:
    if not isinstance(row, dict):
        return False
    activa = int(row.get("activa", 1) or 0) == 1
    en_rev = int(row.get("en_revision") or 0) == 1
    estado = str(row.get("estado_auditoria") or "Verificada").strip()
    return activa and (not en_rev) and estado != "Vencida"


def cargar_config_cobertura(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Carga la configuración declarativa `config/cobertura_entidades.json`."""
    ruta = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if not ruta.is_file():
        return {}
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def cargar_snapshot_cobertura(snapshot_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Lee el snapshot de conteos de la corrida anterior (si existe)."""
    ruta = Path(snapshot_path) if snapshot_path else DEFAULT_SNAPSHOT_PATH
    if not ruta.is_file():
        return None
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _clave_salto_nivel(salto: Dict[str, Any]) -> str:
    """Firma estable de un hueco interno de nivel para comparar contra el snapshot previo."""
    ent = _norm(salto.get("entidad"))
    com = _norm_comercio_nivel(salto.get("comercio"))
    dia = _norm_dia(salto.get("dias_semana"))
    falt = ",".join(str(n) for n in sorted(salto.get("niveles_faltantes") or ()))
    return f"{ent}|{com}|{dia}|{falt}"


def guardar_snapshot_cobertura(
    promos_activas: Sequence[dict],
    fecha_iso: str = "",
    snapshot_path: Optional[Path] = None,
) -> Optional[Path]:
    """Guarda snapshot simple de conteos visibles y huecos internos conocidos en `logs/` (gitignored)."""
    ruta = Path(snapshot_path) if snapshot_path else DEFAULT_SNAPSHOT_PATH
    conteos_entidad: Dict[str, int] = defaultdict(int)
    conteos_segmento: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in promos_activas:
        if not _es_visible_activa(row):
            continue
        ent = str(row.get("entidad") or "").strip()
        if not ent:
            continue
        seg = str(row.get("segmento") or "").strip() or "Cartera General"
        conteos_entidad[ent] += 1
        conteos_segmento[ent][seg] += 1

    saltos_actuales = detectar_saltos_nivel(promos_activas, incluir_tiers_altos=False)
    saltos_claves = sorted({_clave_salto_nivel(s) for s in saltos_actuales})

    payload = {
        "fecha": fecha_iso,
        "por_entidad": dict(sorted(conteos_entidad.items())),
        "por_segmento": {k: dict(sorted(v.items())) for k, v in sorted(conteos_segmento.items())},
        "saltos_nivel_claves": saltos_claves,
    }
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return ruta
    except OSError:
        return None


def _separar_saltos_aceptados(
    saltos: Sequence[Dict[str, Any]],
    aceptados: Sequence[Dict[str, Any]],
    hoy: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Separa huecos internos aceptados explícitamente en config (vigentes según `hasta` ISO)."""
    hoy_iso = hoy or datetime.now().strftime("%Y-%m-%d")
    reglas = []
    for a in aceptados or ():
        if not isinstance(a, dict):
            continue
        hasta = str(a.get("hasta") or "").strip()
        if not hasta or hasta < hoy_iso:
            continue  # sin vencimiento o vencida -> vuelve a alertar
        reglas.append((
            _norm(a.get("entidad")),
            _norm_comercio_nivel(a.get("comercio")),
            tuple(sorted(int(n) for n in a.get("niveles_faltantes") or ())),
        ))
    reales: List[Dict[str, Any]] = []
    aceptados_out: List[Dict[str, Any]] = []
    for s in saltos:
        firma = (
            _norm(s.get("entidad")),
            _norm_comercio_nivel(s.get("comercio")),
            tuple(sorted(int(n) for n in s.get("niveles_faltantes") or ())),
        )
        (aceptados_out if firma in reglas else reales).append(s)
    return reales, aceptados_out


def detectar_truncamientos_api(api_metrics: Sequence[dict]) -> List[Dict[str, Any]]:
    """Control 1: detecta APIs que pegaron contra su limit o no agotaron total_results/total_pages."""
    hallazgos: List[Dict[str, Any]] = []
    for m in api_metrics or ():
        if not isinstance(m, dict):
            continue
        fuente = str(m.get("fuente") or "API").strip()
        entidad = str(m.get("entidad") or "").strip()
        lim = int(m.get("limit_usado") or 0)
        rec = int(m.get("recibidas") or 0)
        tot = m.get("total_reportado")
        pags = int(m.get("paginas_leidas") or 1)
        tot_pags = m.get("total_pages")
        trunc_flag = bool(m.get("truncada"))

        motivo = ""
        if trunc_flag:
            motivo = "flag_truncada"
        elif isinstance(tot_pags, int) and tot_pags > 0 and pags < tot_pags:
            motivo = f"paginas_incompletas:{pags}/{tot_pags}"
        elif isinstance(tot, int) and tot > 0 and rec < tot and (tot_pags is None or pags < tot_pags):
            motivo = f"total_no_agotado:{rec}/{tot}"
        elif tot is None and tot_pags is None and lim > 0 and rec == lim and pags <= 1:
            motivo = f"recibidas_igual_a_limit:{rec}=={lim}"

        if motivo:
            hallazgos.append({
                "fuente": fuente,
                "entidad": entidad,
                "limit_usado": lim,
                "recibidas": rec,
                "total_reportado": tot,
                "paginas_leidas": pags,
                "total_pages": tot_pags,
                "motivo": motivo,
            })
    return hallazgos


def detectar_saltos_nivel(
    promos_activas: Sequence[dict],
    incluir_tiers_altos: bool = False,
) -> List[Dict[str, Any]]:
    """
    Control 2a: para cada (entidad, comercio, dia_norm) visible (`COALESCE(en_revision,0)=0`),
    extrae los `Nivel N` presentes y distingue:
      - **Hueco interno real** (alerta): `len(presentes) >= 2` y falta algún nivel entre
        `min(presentes)` y `max(presentes)` (ej. `[1, 3, 4]` -> falta `[2]`; `[1, 2, 4]` -> falta `[3]`).
      - **Tier alto exclusivo sin base** (ej. `[3, 4]` o `[4]` solo): por diseño comercial
        arranca en `N > 1` sin huecos internos; NO se incluye como alerta salvo `incluir_tiers_altos=True`.
    """
    grupos: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for row in promos_activas:
        if not _es_visible_activa(row):
            continue
        seg = str(row.get("segmento") or "").strip()
        vig = str(row.get("vigencia_detalle") or "").strip()
        niveles_row = {
            int(m.group(1))
            for txt in (seg, vig)
            for m in _RE_NIVEL_NUM.finditer(txt)
        }
        if not niveles_row:
            continue

        ent = str(row.get("entidad") or "").strip()
        com = str(row.get("comercio") or "").strip()
        dias = str(row.get("dias_semana") or "").strip() or "Todos los días"
        clave = (_norm(ent), _norm_comercio_nivel(com), _norm_dia(dias))
        if clave not in grupos:
            grupos[clave] = {
                "entidad": ent,
                "comercio": com,
                "dias_semana": dias,
                "niveles": set(),
                "ids": [],
            }
        grupos[clave]["niveles"].update(niveles_row)
        if row.get("id") is not None:
            grupos[clave]["ids"].append(int(row["id"]))

    hallazgos: List[Dict[str, Any]] = []
    for data in grupos.values():
        presentes = sorted(data["niveles"])
        min_n, max_n = presentes[0], presentes[-1]
        huecos_internos = [n for n in range(min_n, max_n + 1) if n not in data["niveles"]]
        if huecos_internos:
            hallazgos.append({
                "entidad": data["entidad"],
                "comercio": data["comercio"],
                "dias_semana": data["dias_semana"],
                "tipo": "hueco_interno",
                "niveles_presentes": presentes,
                "niveles_faltantes": huecos_internos,
                "ids": sorted(set(data["ids"])),
            })
        elif incluir_tiers_altos and min_n > 1:
            hallazgos.append({
                "entidad": data["entidad"],
                "comercio": data["comercio"],
                "dias_semana": data["dias_semana"],
                "tipo": "tier_alto_sin_base",
                "niveles_presentes": presentes,
                "niveles_faltantes": list(range(1, min_n)),
                "ids": sorted(set(data["ids"])),
            })

    hallazgos.sort(key=lambda x: (_norm(x["entidad"]), _norm(x["comercio"]), _norm(x["dias_semana"])))
    return hallazgos


def detectar_tiers_altos_sin_base(promos_activas: Sequence[dict]) -> List[Dict[str, Any]]:
    """Devuelve (informativo, sin alerta) los comercios con escala continua que arranca en N > 1."""
    return [
        h for h in detectar_saltos_nivel(promos_activas, incluir_tiers_altos=True)
        if h.get("tipo") == "tier_alto_sin_base"
    ]


def verificar_anclas_criticas(
    promos_activas: Sequence[dict],
    anclas: Sequence[dict],
) -> List[Dict[str, Any]]:
    """Control 2b: verifica presencia, cantidad mínima y niveles esperados de promos testigo."""
    visibles = [r for r in promos_activas if _es_visible_activa(r)]
    hallazgos: List[Dict[str, Any]] = []
    for ancla in anclas or ():
        if not isinstance(ancla, dict):
            continue
        ent_esp = str(ancla.get("entidad") or "").strip()
        com_esp = str(ancla.get("comercio") or "").strip()
        dia_esp = str(ancla.get("dia") or "").strip()
        min_promos = int(ancla.get("min_promos") or 1)
        niveles_esp = sorted(int(n) for n in (ancla.get("niveles_esperados") or []))

        ent_n = _norm(ent_esp)
        com_n = _norm(com_esp)
        dia_n = _norm(dia_esp)

        coincidencias = []
        niveles_presentes: Set[int] = set()
        for row in visibles:
            if _norm(row.get("entidad")) != ent_n:
                continue
            r_com = _norm(row.get("comercio"))
            if r_com != com_n and com_n not in r_com:
                continue
            if dia_n:
                r_dia = _norm_dia(row.get("dias_semana"))
                if dia_n not in r_dia and r_dia != "todos los dias":
                    continue
            coincidencias.append(row)
            for txt in (str(row.get("segmento") or ""), str(row.get("vigencia_detalle") or "")):
                for m in _RE_NIVEL_NUM.finditer(txt):
                    niveles_presentes.add(int(m.group(1)))

        faltan_niveles = [n for n in niveles_esp if n not in niveles_presentes]
        bajo_min = len(coincidencias) < min_promos
        if bajo_min or faltan_niveles:
            hallazgos.append({
                "nombre": str(ancla.get("nombre") or f"{ent_esp} · {com_esp}"),
                "entidad": ent_esp,
                "comercio": com_esp,
                "dia": dia_esp,
                "encontradas": len(coincidencias),
                "min_promos": min_promos,
                "niveles_presentes": sorted(niveles_presentes),
                "niveles_faltantes": faltan_niveles,
            })
    return hallazgos


def verificar_cobertura_paquetes(
    promos_activas: Sequence[dict],
    segmentos_esperados: Dict[str, Sequence[str]],
    snapshot_anterior: Optional[Dict[str, Any]] = None,
    caida_fuerte_pct: float = 35.0,
    min_prev_para_caida: int = 5,
    paquetes_bloqueados_publicamente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Control 3: compara segmentos visibles activos por entidad contra `segmentos_esperados`
    y detecta entidades/paquetes en 0 o caídas fuertes respecto a `snapshot_anterior`.
    Los segmentos declarados en `paquetes_bloqueados_publicamente` se informan aparte en
    `paquetes_bloqueados_en_cero` sin disparar alerta crítica ni `exit=1`.
    """
    visibles = [r for r in promos_activas if _es_visible_activa(r)]
    conteo_ent: Dict[str, int] = defaultdict(int)
    segs_por_ent: Dict[str, Set[str]] = defaultdict(set)

    for row in visibles:
        ent_n = _norm(row.get("entidad"))
        if not ent_n:
            continue
        conteo_ent[ent_n] += 1
        seg_raw = str(row.get("segmento") or "").strip()
        seg_n = _norm(seg_raw) or "cartera general"
        segs_por_ent[ent_n].add(seg_n)
        if seg_n in ("general", "todos", "todas"):
            segs_por_ent[ent_n].add("cartera general")

    bloqueados_norm: Dict[str, Tuple[Set[str], str]] = {}
    for ent_b, cfg_b in (paquetes_bloqueados_publicamente or {}).items():
        ent_bn = _norm(ent_b)
        if not ent_bn:
            continue
        if isinstance(cfg_b, dict):
            segs_b = {_norm(s) for s in (cfg_b.get("segmentos") or []) if _norm(s)}
            motivo_b = str(cfg_b.get("motivo") or "no disponible públicamente").strip()
        elif isinstance(cfg_b, (list, tuple, set)):
            segs_b = {_norm(s) for s in cfg_b if _norm(s)}
            motivo_b = "no disponible públicamente"
        else:
            continue
        if segs_b:
            bloqueados_norm[ent_bn] = (segs_b, motivo_b)

    entidades_en_cero: List[str] = []
    paquetes_en_cero: List[Dict[str, Any]] = []
    paquetes_bloqueados_en_cero: List[Dict[str, Any]] = []

    for entidad, esperados in (segmentos_esperados or {}).items():
        ent_n = _norm(entidad)
        total_ent = conteo_ent.get(ent_n, 0)
        if total_ent == 0:
            entidades_en_cero.append(entidad)
            continue
        presentes_n = segs_por_ent.get(ent_n, set())
        segs_bloq_ent, motivo_bloq = bloqueados_norm.get(ent_n, (set(), ""))
        faltantes = []
        bloqueados = []
        for seg_esp in esperados:
            seg_esp_n = _norm(seg_esp)
            # Coincidencia exacta o como parte de un segmento compuesto (ej. "Nivel 1" dentro de "Nivel 1 / Todos...")
            encontrado = seg_esp_n in presentes_n or any(
                seg_esp_n in p for p in presentes_n if seg_esp_n != "cartera general"
            )
            if not encontrado:
                if seg_esp_n in segs_bloq_ent:
                    bloqueados.append(seg_esp)
                else:
                    faltantes.append(seg_esp)
        if faltantes:
            paquetes_en_cero.append({
                "entidad": entidad,
                "total_entidad": total_ent,
                "segmentos_faltantes": faltantes,
            })
        if bloqueados:
            paquetes_bloqueados_en_cero.append({
                "entidad": entidad,
                "total_entidad": total_ent,
                "segmentos_bloqueados": bloqueados,
                "motivo": motivo_bloq,
            })

    caidas_fuertes: List[Dict[str, Any]] = []
    prev_por_ent = (snapshot_anterior or {}).get("por_entidad") or {}
    if isinstance(prev_por_ent, dict):
        for ent_prev, cnt_prev_raw in prev_por_ent.items():
            try:
                cnt_prev = int(cnt_prev_raw)
            except (TypeError, ValueError):
                continue
            if cnt_prev < int(min_prev_para_caida):
                continue
            cnt_act = conteo_ent.get(_norm(ent_prev), 0)
            if cnt_act >= cnt_prev:
                continue
            caida_pct = round(((cnt_prev - cnt_act) / cnt_prev) * 100.0, 1)
            if caida_pct >= float(caida_fuerte_pct):
                caidas_fuertes.append({
                    "entidad": ent_prev,
                    "anterior": cnt_prev,
                    "actual": cnt_act,
                    "caida_pct": caida_pct,
                })
        caidas_fuertes.sort(key=lambda x: (-x["caida_pct"], _norm(x["entidad"])))

    return {
        "entidades_en_cero": sorted(entidades_en_cero),
        "paquetes_en_cero": paquetes_en_cero,
        "paquetes_bloqueados_en_cero": paquetes_bloqueados_en_cero,
        "caidas_fuertes": caidas_fuertes,
    }


def detectar_fugas_modo(
    promos_activas: Sequence[dict],
    bancos_extra: Sequence[str] = (),
) -> List[Dict[str, Any]]:
    """
    Control 4: detecta filas activas visibles con entidad='MODO' que contengan marca/slug
    de un banco adherido (fuga de atribución MODO vs banco real).
    """
    patrones = list(_PATRONES_FUGA_MODO_DEFAULT)
    extras_norm = {_norm(b) for b in (bancos_extra or ()) if _norm(b)}
    ya_cubiertos = {
        "macro", "macroselecta", "macrobusiness", "macropreferencial", "galicia",
        "santander", "bbva", "bna", "tdbna", "semananacion", "banco nacion",
        "banco ciudad", "buepp", "icbc", "yoy", "comafi", "supervielle",
        "identite", "credicoop", "cabal", "hipotecario", "banco patagonia", "bancopatagonia",
    }
    for token in sorted(extras_norm - ya_cubiertos):
        patrones.append((re.compile(rf"(?:^|[^a-z0-9]){re.escape(token)}(?:$|[^a-z0-9])", re.I), token))

    hallazgos: List[Dict[str, Any]] = []
    for row in promos_activas:
        if not _es_visible_activa(row):
            continue
        if _norm(row.get("entidad")) != "modo":
            continue

        campos_texto = " | ".join(
            str(row.get(k) or "").strip()
            for k in ("comercio", "vigencia_detalle", "clave_externa", "segmento")
        )
        texto_norm = _norm(campos_texto)
        if not texto_norm:
            continue

        banco_detectado = ""
        evidencia = ""
        for patron, etiqueta in patrones:
            m = patron.search(texto_norm)
            if m:
                banco_detectado = etiqueta
                evidencia = m.group(0).strip(" |-_:/")
                break

        # También marcar si una fila MODO menciona explícitamente 'Nivel 1..5' (propio de Macro Selecta / Personal Pay)
        if not banco_detectado and _RE_NIVEL_NUM.search(texto_norm):
            banco_detectado = "Banco con escala Nivel N"
            evidencia = _RE_NIVEL_NUM.search(texto_norm).group(0)

        if banco_detectado:
            hallazgos.append({
                "id": row.get("id"),
                "comercio": str(row.get("comercio") or "").strip(),
                "porcentaje": row.get("porcentaje"),
                "banco_detectado": banco_detectado,
                "evidencia": evidencia,
                "fuente": str(row.get("fuente") or "").strip(),
                "clave_externa": str(row.get("clave_externa") or "").strip(),
            })

    hallazgos.sort(key=lambda x: int(x["id"] or 0))
    return hallazgos


def verificar_cobertura_y_niveles(
    promos_activas: Sequence[dict],
    config: Optional[Dict[str, Any]] = None,
    api_metrics: Sequence[dict] = (),
    snapshot_anterior: Optional[Dict[str, Any]] = None,
    evaluar_cobertura_global: bool = True,
) -> Dict[str, Any]:
    """Ejecuta los 4 controles diarios de robustez y devuelve diagnóstico estructurado."""
    cfg = config if isinstance(config, dict) else {}

    truncamientos = detectar_truncamientos_api(api_metrics)
    saltos_todos = detectar_saltos_nivel(promos_activas, incluir_tiers_altos=True)
    saltos_nivel = [h for h in saltos_todos if h.get("tipo") == "hueco_interno"]
    # Huecos verificados contra la fuente (la API no publica ese nivel): se reportan como
    # informativos (no alerta roja) y vencen en `hasta`. No afecta a truncamientos de API.
    saltos_nivel, saltos_aceptados = _separar_saltos_aceptados(saltos_nivel, cfg.get("saltos_nivel_aceptados") or ())
    tiers_altos_sin_base = [h for h in saltos_todos if h.get("tipo") == "tier_alto_sin_base"]

    # Comparar huecos internos contra el snapshot previo (si existe y corresponde a una base comparable)
    prev_por_ent = (snapshot_anterior or {}).get("por_entidad") if isinstance(snapshot_anterior, dict) else None
    total_prev_snapshot = (
        sum(int(v) for v in prev_por_ent.values() if isinstance(v, (int, float)))
        if isinstance(prev_por_ent, dict)
        else 0
    )
    snapshot_sintetico = (
        evaluar_cobertura_global
        and len(promos_activas) >= 50
        and isinstance(prev_por_ent, dict)
        and total_prev_snapshot < 50
    )
    tiene_snapshot_saltos = (
        isinstance(snapshot_anterior, dict)
        and isinstance(snapshot_anterior.get("saltos_nivel_claves"), list)
        and not snapshot_sintetico
    )
    saltos_baseline_inicial = False
    if tiene_snapshot_saltos:
        prev_claves = {str(c) for c in snapshot_anterior["saltos_nivel_claves"]}
        saltos_nivel_nuevos = [s for s in saltos_nivel if _clave_salto_nivel(s) not in prev_claves]
        saltos_nivel_conocidos = [s for s in saltos_nivel if _clave_salto_nivel(s) in prev_claves]
    elif evaluar_cobertura_global or isinstance(snapshot_anterior, dict):
        # Primera corrida, entorno efímero sin snapshot o snapshot legacy sin saltos_nivel_claves:
        # guardar baseline inicial sin spamear falsas alertas
        saltos_baseline_inicial = True
        saltos_nivel_nuevos = []
        saltos_nivel_conocidos = list(saltos_nivel)
    else:
        # Chequeo puntual sin cobertura global (ej. tests unitarios): reportar todos los huecos internos
        saltos_nivel_nuevos = list(saltos_nivel)
        saltos_nivel_conocidos = []

    fugas_modo = detectar_fugas_modo(
        promos_activas,
        bancos_extra=cfg.get("bancos_adheridos_modo") or (),
    )

    if evaluar_cobertura_global and cfg:
        anclas_fallidas = verificar_anclas_criticas(
            promos_activas,
            anclas=cfg.get("anclas_criticas") or (),
        )
        cobertura = verificar_cobertura_paquetes(
            promos_activas,
            segmentos_esperados=cfg.get("segmentos_esperados") or {},
            snapshot_anterior=None if snapshot_sintetico else snapshot_anterior,
            caida_fuerte_pct=float(cfg.get("caida_fuerte_pct") or 35.0),
            min_prev_para_caida=int(cfg.get("min_prev_para_caida") or 5),
            paquetes_bloqueados_publicamente=cfg.get("paquetes_bloqueados_publicamente") or {},
        )
    else:
        anclas_fallidas = []
        cobertura = {
            "entidades_en_cero": [],
            "paquetes_en_cero": [],
            "paquetes_bloqueados_en_cero": [],
            "caidas_fuertes": [],
        }

    alertas: List[str] = []
    if truncamientos:
        alertas.append(f"truncamientos_api={len(truncamientos)}")
    if saltos_nivel_nuevos:
        etiqueta_saltos = "saltos_nivel_nuevos" if tiene_snapshot_saltos else "saltos_nivel"
        alertas.append(f"{etiqueta_saltos}={len(saltos_nivel_nuevos)}")
    if anclas_fallidas:
        alertas.append(f"anclas_criticas={len(anclas_fallidas)}")
    if cobertura["entidades_en_cero"]:
        alertas.append(f"entidades_en_cero={len(cobertura['entidades_en_cero'])}")
    if cobertura["paquetes_en_cero"]:
        alertas.append(f"paquetes_en_cero={len(cobertura['paquetes_en_cero'])}")
    if cobertura["caidas_fuertes"]:
        alertas.append(f"caidas_fuertes={len(cobertura['caidas_fuertes'])}")
    if fugas_modo:
        alertas.append(f"fugas_modo={len(fugas_modo)}")

    return {
        "ok": len(alertas) == 0,
        "alertas": alertas,
        "truncamientos_api": truncamientos,
        "saltos_nivel": saltos_nivel,
        "saltos_nivel_nuevos": saltos_nivel_nuevos,
        "saltos_nivel_conocidos": saltos_nivel_conocidos,
        "saltos_nivel_aceptados": saltos_aceptados,
        "saltos_conocidos": len(saltos_nivel_conocidos),
        "saltos_baseline_inicial": saltos_baseline_inicial,
        "tiers_altos_sin_base": tiers_altos_sin_base,
        "anclas_fallidas": anclas_fallidas,
        "cobertura_paquetes": cobertura,
        "fugas_modo": fugas_modo,
    }


def formatear_alertas_cobertura(
    diagnostico: Dict[str, Any],
    max_items: int = 5,
    incluir_informativas: bool = False,
) -> List[str]:
    """Devuelve líneas breves listas para Telegram / logs a partir de `verificar_cobertura_y_niveles`."""
    if not isinstance(diagnostico, dict):
        return []
    lineas: List[str] = []

    truncs = diagnostico.get("truncamientos_api") or []
    if truncs:
        muestra = ", ".join(
            f"{t['entidad'] or t['fuente']} ({t['motivo']})" for t in truncs[:max_items]
        )
        extra = f" (+{len(truncs) - max_items} más)" if len(truncs) > max_items else ""
        lineas.append(f"Truncamiento API ({len(truncs)}): {muestra}{extra}")

    anclas = diagnostico.get("anclas_fallidas") or []
    for a in anclas[:max_items]:
        det = []
        if a["encontradas"] < a["min_promos"]:
            det.append(f"promos {a['encontradas']}<{a['min_promos']}")
        if a["niveles_faltantes"]:
            det.append(f"faltan N{','.join(str(n) for n in a['niveles_faltantes'])}")
        lineas.append(f"Ancla crítica {a['nombre']}: {'; '.join(det)}")

    saltos_nuevos = diagnostico.get("saltos_nivel_nuevos")
    if saltos_nuevos is None:
        saltos_nuevos = diagnostico.get("saltos_nivel") or []
    saltos_conocidos_cnt = int(diagnostico.get("saltos_conocidos") or 0)
    if saltos_nuevos:
        muestra = " | ".join(
            f"{s['entidad']}·{s['comercio']} (presentes={s['niveles_presentes']}, faltan={s['niveles_faltantes']})"
            for s in saltos_nuevos[:max_items]
        )
        extra = f" (+{len(saltos_nuevos) - max_items} más)" if len(saltos_nuevos) > max_items else ""
        nota_con = f" [conocidos={saltos_conocidos_cnt}]" if saltos_conocidos_cnt else ""
        lineas.append(f"Saltos de nivel nuevos ({len(saltos_nuevos)}){nota_con}: {muestra}{extra}")
    elif incluir_informativas and diagnostico.get("saltos_baseline_inicial") and saltos_conocidos_cnt:
        lineas.append(
            f"Saltos de nivel (baseline inicial sin snapshot previo, sin alerta): saltos_conocidos={saltos_conocidos_cnt}"
        )

    cob = diagnostico.get("cobertura_paquetes") or {}
    ents_cero = cob.get("entidades_en_cero") or []
    if ents_cero:
        lineas.append(f"Entidades en 0 ({len(ents_cero)}): {', '.join(ents_cero[:max_items])}")

    paqs_cero = cob.get("paquetes_en_cero") or []
    if paqs_cero:
        muestra = " | ".join(
            f"{p['entidad']}: {', '.join(p['segmentos_faltantes'][:4])}"
            for p in paqs_cero[:max_items]
        )
        extra = f" (+{len(paqs_cero) - max_items} más)" if len(paqs_cero) > max_items else ""
        lineas.append(f"Paquetes en 0 ({len(paqs_cero)} ent.): {muestra}{extra}")

    caidas = cob.get("caidas_fuertes") or []
    if caidas:
        muestra = ", ".join(
            f"{c['entidad']} ({c['anterior']}→{c['actual']}, -{c['caida_pct']}%)"
            for c in caidas[:max_items]
        )
        lineas.append(f"Caídas vs corrida anterior: {muestra}")

    fugas = diagnostico.get("fugas_modo") or []
    if fugas:
        muestra = " | ".join(
            f"#{f['id']} {f['comercio']}→{f['banco_detectado']}"
            for f in fugas[:max_items]
        )
        extra = f" (+{len(fugas) - max_items} más)" if len(fugas) > max_items else ""
        lineas.append(f"Fuga atribución MODO ({len(fugas)}): {muestra}{extra}")

    return lineas


def formatear_informativas_cobertura(
    diagnostico: Dict[str, Any],
    max_items: int = 5,
) -> List[str]:
    """Devuelve líneas informativas (sin disparar alerta ni exit=1), ej. brechas bloqueadas públicamente."""
    if not isinstance(diagnostico, dict):
        return []
    lineas: List[str] = []
    cob = diagnostico.get("cobertura_paquetes") or {}
    bloq = cob.get("paquetes_bloqueados_en_cero") or []
    if bloq:
        muestra = " | ".join(
            f"{p['entidad']}: {', '.join(p['segmentos_bloqueados'][:4])}"
            + (f" ({p['motivo']})" if p.get("motivo") else "")
            for p in bloq[:max_items]
        )
        extra = f" (+{len(bloq) - max_items} más)" if len(bloq) > max_items else ""
        lineas.append(f"Brechas conocidas (bloqueadas públicamente, sin alerta): {muestra}{extra}")
    return lineas
