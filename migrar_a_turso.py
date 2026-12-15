import base64
import os
import re
import sqlite3
import sys
from typing import Any, Dict, List, Sequence, Tuple
import requests

DB_PATH_DEFAULT = "promos_bancarias.db"
BATCH_SIZE = 100
TURSO_TIMEOUT_SECONDS = 30.0


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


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
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii")}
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


def turso_execute_pipeline(
    pipeline_url: str,
    auth_token: str,
    statements: Sequence[Tuple[str, Sequence[Any]]],
    timeout: float = TURSO_TIMEOUT_SECONDS,
) -> List[List[dict]]:
    requests_body: List[dict] = []
    for sql, params in statements:
        stmt: dict = {"sql": sql}
        if params:
            stmt["args"] = [_turso_encode_arg(v) for v in params]
        requests_body.append({"type": "execute", "stmt": stmt})
    requests_body.append({"type": "close"})

    resp = requests.post(
        pipeline_url,
        headers={
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/json",
        },
        json={"requests": requests_body},
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()

    resultados: List[List[dict]] = []
    for idx, entry in enumerate(body.get("results", [])):
        if entry.get("type") == "error":
            err = entry.get("error") or {}
            code = err.get("code") or "TURSO_ERROR"
            msg = err.get("message") or "Error desconocido en Turso"
            sql_preview = statements[idx][0][:120] if idx < len(statements) else ""
            raise RuntimeError(f"Error en sentencia #{idx + 1} ({code}): {msg} | SQL: {sql_preview}")
        response = entry.get("response") or {}
        if response.get("type") == "execute":
            res = response.get("result") or {}
            cols = [c["name"] for c in res.get("cols", [])]
            rows = [
                {col: _turso_decode_value(cell) for col, cell in zip(cols, row)}
                for row in res.get("rows", [])
            ]
            resultados.append(rows)
    return resultados


def _to_create_table_if_not_exists(sql: str) -> str:
    return re.sub(
        r"^\s*CREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS\b)",
        "CREATE TABLE IF NOT EXISTS ",
        sql.strip(),
        count=1,
        flags=re.IGNORECASE,
    )


def _to_create_index_if_not_exists(sql: str) -> str:
    return re.sub(
        r"^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(?!IF\s+NOT\s+EXISTS\b)",
        r"CREATE \1INDEX IF NOT EXISTS ",
        sql.strip(),
        count=1,
        flags=re.IGNORECASE,
    )


def _ordenar_tablas_por_fk(conn: sqlite3.Connection, tablas: List[str]) -> List[str]:
    """Ordena tablas con padres primero para respetar claves foráneas al crear/insertar."""
    tabla_set = set(tablas)
    deps: Dict[str, set] = {t: set() for t in tablas}
    for t in tablas:
        fks = conn.execute(f"PRAGMA foreign_key_list({_quote_ident(t)})").fetchall()
        for fk in fks:
            parent = fk[2]
            if parent in tabla_set and parent != t:
                deps[t].add(parent)

    ordenadas: List[str] = []
    pendientes = list(tablas)
    while pendientes:
        progreso = False
        for t in list(pendientes):
            if deps[t].issubset(ordenadas):
                ordenadas.append(t)
                pendientes.remove(t)
                progreso = True
        if not progreso:
            ordenadas.extend(pendientes)
            break
    return ordenadas


def leer_base_local(db_path: str):
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"No se encontró la base local: {db_path}")

    conn = sqlite3.connect(db_path)
    try:
        table_rows = conn.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL "
            "ORDER BY rowid"
        ).fetchall()
        index_rows = conn.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'index' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL "
            "ORDER BY rowid"
        ).fetchall()

        schemas = {name: _to_create_table_if_not_exists(sql) for name, sql in table_rows}
        tablas_ordenadas = _ordenar_tablas_por_fk(conn, [name for name, _ in table_rows])
        indices = [_to_create_index_if_not_exists(sql) for _, sql in index_rows]

        datos: Dict[str, Tuple[List[str], List[Tuple[Any, ...]]]] = {}
        for tabla in tablas_ordenadas:
            cur = conn.execute(f"SELECT * FROM {_quote_ident(tabla)}")
            cols = [desc[0] for desc in cur.description]
            filas = cur.fetchall()
            datos[tabla] = (cols, filas)

        return tablas_ordenadas, schemas, indices, datos
    finally:
        conn.close()


def migrar(turso_url: str, turso_token: str, db_path: str = DB_PATH_DEFAULT) -> None:
    pipeline_url = _turso_pipeline_url(turso_url)
    tablas, schemas, indices, datos = leer_base_local(db_path)

    print(f"Leyendo esquema y datos desde '{db_path}' ({len(tablas)} tablas)...")
    print(f"Destino Turso: {pipeline_url}")

    # 1. Crear tablas e índices (CREATE ... IF NOT EXISTS)
    ddl_statements: List[Tuple[str, Sequence[Any]]] = [
        (schemas[tabla], ()) for tabla in tablas
    ]
    for idx_sql in indices:
        ddl_statements.append((idx_sql, ()))
    turso_execute_pipeline(pipeline_url, turso_token, ddl_statements)
    print(f"Esquema asegurado ({len(tablas)} tablas, {len(indices)} índices).")

    # 2. Limpiar tablas existentes en orden inverso de FK (hijas primero) para evitar duplicados
    delete_statements: List[Tuple[str, Sequence[Any]]] = [("BEGIN", ())]
    for tabla in reversed(tablas):
        delete_statements.append((f"DELETE FROM {_quote_ident(tabla)}", ()))
    delete_statements.append(("COMMIT", ()))
    turso_execute_pipeline(pipeline_url, turso_token, delete_statements)

    # 3. Insertar todos los registros en lotes (padres primero)
    for tabla in tablas:
        cols, filas = datos[tabla]
        if not filas:
            print(f"  - {tabla}: 0 registros (tabla vacía)")
            continue

        cols_sql = ", ".join(_quote_ident(c) for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        insert_sql = f"INSERT OR REPLACE INTO {_quote_ident(tabla)} ({cols_sql}) VALUES ({placeholders})"

        total_subidas = 0
        for inicio in range(0, len(filas), BATCH_SIZE):
            lote = filas[inicio : inicio + BATCH_SIZE]
            batch_stmts: List[Tuple[str, Sequence[Any]]] = [("BEGIN", ())]
            for fila in lote:
                batch_stmts.append((insert_sql, fila))
            batch_stmts.append(("COMMIT", ()))
            turso_execute_pipeline(pipeline_url, turso_token, batch_stmts)
            total_subidas += len(lote)

        print(f"  - {tabla}: {total_subidas} registros subidos")

    # 4. Verificar conteos finales en Turso
    verify_stmts = [
        (f"SELECT COUNT(*) AS total FROM {_quote_ident(tabla)}", ())
        for tabla in tablas
    ]
    verify_res = turso_execute_pipeline(pipeline_url, turso_token, verify_stmts)
    print("\nVerificación en Turso:")
    for tabla, res in zip(tablas, verify_res):
        remoto = res[0]["total"] if res else 0
        local = len(datos[tabla][1])
        estado = "OK" if remoto == local else "DIFERENCIA"
        print(f"  - {tabla}: local={local}, turso={remoto} [{estado}]")


def main() -> int:
    turso_url = os.getenv("TURSO_DATABASE_URL", "").strip()
    turso_token = os.getenv("TURSO_AUTH_TOKEN", "").strip()
    db_path = sys.argv[1] if len(sys.argv) > 1 else DB_PATH_DEFAULT

    if not turso_url or not turso_token:
        print(
            "Faltan variables de entorno requeridas: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN.\n"
            "Ejemplo:\n"
            "  export TURSO_DATABASE_URL='libsql://tu-db-usuario.turso.io'\n"
            "  export TURSO_AUTH_TOKEN='tu-token'\n"
            "  python migrar_a_turso.py"
        )
        return 1

    migrar(turso_url, turso_token, db_path=db_path)
    print("\nMigración a Turso finalizada correctamente.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
