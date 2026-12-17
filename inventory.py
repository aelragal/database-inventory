"""Read database and table metadata through the selected engine's catalog."""

import re
from contextlib import closing
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

Engine = Literal["PostgreSQL", "Oracle", "SQL Server"]


class ConnectionForm(BaseModel):
    engine: Engine
    host: str = Field(min_length=1, max_length=253, pattern=r"^[a-zA-Z0-9._:%-]+$")
    port: int = Field(ge=1, le=65535)
    target: str = Field(min_length=1, max_length=512, pattern=r"^[^\x00]+$")
    username: str = Field(min_length=1, max_length=512, pattern=r"^[^\x00]+$")
    password: SecretStr
    include_system: bool = False
    postgres_tls: Literal["verify-full", "require", "disable"] = "verify-full"
    oracle_protocol: Literal["tcps", "tcp"] = "tcps"
    sql_trust_certificate: bool = False


class TableEntry(BaseModel):
    schema_name: str
    name: str
    kind: str


class DatabaseEntry(BaseModel):
    name: str
    kind: str
    availability: str
    status: Literal["Scanned", "Skipped", "Error"]
    detail: str = ""
    tables: list[TableEntry] = Field(default_factory=list)


class Inventory(BaseModel):
    engine: Engine
    scope: str
    notes: list[str] = Field(default_factory=list)
    databases: list[DatabaseEntry] = Field(default_factory=list)


class InventoryError(Exception):
    pass


def rows(connection, statement, params=None):
    with closing(connection.cursor()) as cursor:
        if params is None:
            cursor.execute(statement)
        else:
            cursor.execute(statement, params)
        return cursor.fetchall()


def error_code(exc):
    driver_error = exc.args[0] if exc.args else None
    code = getattr(exc, "sqlstate", None) or getattr(driver_error, "full_code", None)
    if not code and isinstance(driver_error, str):
        code = driver_error
    if isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{5}|(?:ORA|DPY|DPI)-[0-9]{4,5}", code):
        return f" ({code})"
    return ""


def scan_database(result, name, kind, availability, error_type, read_tables, skip=""):
    entry = DatabaseEntry(name=name, kind=kind, availability=availability, status="Skipped")
    result.databases.append(entry)
    if skip:
        entry.detail = skip
        return
    try:
        entry.tables = [TableEntry(schema_name=schema, name=table, kind=kind)
                        for schema, table, kind in read_tables(name)]
        entry.status = "Scanned"
    except error_type as exc:
        entry.status = "Error"
        entry.detail = "Could not read table metadata" + error_code(exc) + "."


POSTGRES_DATABASES = """
    SELECT datname, datistemplate, datallowconn,
           pg_catalog.has_database_privilege(oid, 'CONNECT')
    FROM pg_catalog.pg_database ORDER BY datname
"""
POSTGRES_TABLES = """
    SELECT table_schema, table_name, table_type
    FROM information_schema.tables
    WHERE table_type IN ('BASE TABLE', 'FOREIGN')
      AND (%s OR (table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND left(table_schema, 3) <> 'pg_'))
    ORDER BY table_schema, table_name
"""


def postgres_inventory(form):
    try:
        import psycopg
    except ImportError as exc:
        raise InventoryError("Install the PostgreSQL driver from requirements.txt.") from exc

    def connect(database):
        return psycopg.connect(
            host=form.host, port=form.port, dbname=database, user=form.username,
            password=form.password.get_secret_value(), sslmode=form.postgres_tls,
            connect_timeout=8, options="-c statement_timeout=20000", autocommit=True,
        )

    def read_tables(database):
        with connect(database) as connection:
            return rows(connection, POSTGRES_TABLES, (form.include_system,))

    result = Inventory(engine=form.engine, scope="PostgreSQL cluster",
                       notes=["Table visibility follows the connected role's metadata permissions."])
    try:
        with connect(form.target) as connection:
            databases = rows(connection, POSTGRES_DATABASES)
    except psycopg.Error as exc:
        raise InventoryError(
            "PostgreSQL catalog discovery failed" + error_code(exc)
            + ". Check the initial database, credentials, connectivity, and TLS settings."
        ) from exc
    for name, template, allows_connections, can_connect in databases:
        skip = ""
        if not allows_connections:
            skip = "The database has connections disabled."
        elif not can_connect:
            skip = "The current role lacks CONNECT."
        scan_database(result, name, "Template" if template else "Database",
                      "Connections enabled" if allows_connections else "Connections disabled",
                      psycopg.Error, read_tables, skip)
    return result


SQL_DATABASES = """
    SELECT name, database_id, state_desc, HAS_DBACCESS(name)
    FROM sys.databases ORDER BY name
"""
SQL_TABLES = """
    SELECT s.name, t.name, CASE WHEN t.type = 'ET' THEN 'EXTERNAL TABLE' ELSE 'BASE TABLE' END
    FROM sys.objects AS t JOIN sys.schemas AS s ON s.schema_id = t.schema_id
    WHERE t.type IN ('U', 'ET') AND (? = 1 OR t.is_ms_shipped = 0)
    UNION ALL
    SELECT s.name, t.name, 'SYSTEM TABLE'
    FROM sys.system_objects AS t JOIN sys.schemas AS s ON s.schema_id = t.schema_id
    WHERE ? = 1 AND t.type = 'S'
    ORDER BY 1, 2
"""


def odbc_value(value):
    return "{" + value.replace("}", "}}") + "}"


def sql_server_inventory(form):
    try:
        import pyodbc
        driver = "ODBC Driver 18 for SQL Server"
        if driver not in pyodbc.drivers():
            raise InventoryError("Install Microsoft ODBC Driver 18 for SQL Server.")
    except ImportError as exc:
        raise InventoryError("Install pyodbc and Microsoft ODBC Driver 18 for SQL Server.") from exc

    def connect(database):
        server = form.host
        if ":" in server:
            server = f"[{server}]"
        attributes = {
            "Driver": driver, "Server": f"tcp:{server},{form.port}", "Database": database,
            "UID": form.username, "PWD": form.password.get_secret_value(), "Encrypt": "yes",
            "TrustServerCertificate": "yes" if form.sql_trust_certificate else "no",
        }
        connection = pyodbc.connect(
            ";".join(f"{key}={odbc_value(val)}" for key, val in attributes.items()),
            timeout=8, autocommit=True,
        )
        connection.timeout = 20
        return connection

    def read_tables(database):
        with closing(connect(database)) as connection:
            include = int(form.include_system)
            return rows(connection, SQL_TABLES, (include, include))

    result = Inventory(engine=form.engine, scope="SQL Server instance",
                       notes=["Database and table visibility follows the connected login's permissions."])
    try:
        with closing(connect(form.target)) as connection:
            databases = rows(connection, SQL_DATABASES)
    except pyodbc.Error as exc:
        raise InventoryError(
            "SQL Server catalog discovery failed" + error_code(exc)
            + ". Check the initial database, credentials, connectivity, and server certificate."
        ) from exc
    for name, database_id, state, access in databases:
        skip = ""
        if state != "ONLINE":
            skip = f"Database state is {state}."
        elif access != 1:
            skip = "The current login has no database access."
        scan_database(result, name, "System database" if database_id <= 4 else "Database",
                      state, pyodbc.Error, read_tables, skip)
    return result


ORACLE_CONTEXT = """
    SELECT SYS_CONTEXT('USERENV', 'DB_NAME'), SYS_CONTEXT('USERENV', 'CON_NAME')
    FROM dual
"""
ORACLE_PDBS = "SELECT name, open_mode FROM v$pdbs ORDER BY name"
ORACLE_TABLES = """
    SELECT t.owner, t.table_name, 'TABLE'
    FROM all_tables t
    WHERE (:include_system = 1 OR EXISTS (
        SELECT 1 FROM all_users u WHERE u.username = t.owner AND u.oracle_maintained = 'N'
    ))
    ORDER BY t.owner, t.table_name
"""


def oracle_inventory(form):
    try:
        import oracledb
    except ImportError as exc:
        raise InventoryError("Install the Oracle driver from requirements.txt.") from exc

    def connect():
        params = oracledb.ConnectParams(
            host=form.host, port=form.port, service_name=form.target, protocol=form.oracle_protocol,
            ssl_server_dn_match=True, tcp_connect_timeout=8, retry_count=0,
        )
        connection = oracledb.connect(
            user=form.username, password=form.password.get_secret_value(), params=params,
        )
        connection.call_timeout = 20_000
        return connection

    def read_tables(name):
        with connect() as connection:
            if name != initial_name:
                # The name comes from V$PDBS, and Oracle container names are identifiers.
                quoted = '"' + name.replace('"', '""') + '"'
                with closing(connection.cursor()) as cursor:
                    cursor.execute(f"ALTER SESSION SET CONTAINER = {quoted}")
            return rows(connection, ORACLE_TABLES, {"include_system": int(form.include_system)})

    result = Inventory(engine=form.engine, scope="Connected Oracle service",
                       notes=["Table visibility follows the connected user's ALL_TABLES permissions."])
    try:
        with connect() as connection:
            db_name, container = rows(connection, ORACLE_CONTEXT)[0]
            initial_name = container or db_name
            pdbs = []
            if container == "CDB$ROOT":
                result.scope = f"Oracle CDB {db_name}"
                try:
                    pdbs = rows(connection, ORACLE_PDBS)
                    result.notes.append("PDB discovery follows the common user's V$PDBS visibility.")
                except oracledb.Error as exc:
                    result.notes.append("PDB discovery failed" + error_code(exc)
                                        + ". The count covers the root only.")
            else:
                result.notes.append("The count covers the connected service only. "
                                    "For a multitenant database, use its CDB root service to discover sibling PDBs.")
    except oracledb.Error as exc:
        raise InventoryError(
            "Oracle catalog discovery failed" + error_code(exc)
            + ". Check the service name, credentials, connectivity, and transport settings."
        ) from exc
    initial_kind = "CDB root" if container == "CDB$ROOT" else "Connected database/container"
    scan_database(result, initial_name, initial_kind, "Connected", oracledb.Error, read_tables)
    for name, mode in pdbs:
        skip = "" if mode in {"READ WRITE", "READ ONLY"} else f"Container open mode is {mode}."
        scan_database(result, name, "Seed PDB" if name == "PDB$SEED" else "PDB", mode,
                      oracledb.Error, read_tables, skip)
    return result


def discover(form):
    if "\x00" in form.password.get_secret_value():
        raise InventoryError("The password contains an unsupported null character.")
    return {
        "PostgreSQL": postgres_inventory,
        "Oracle": oracle_inventory,
        "SQL Server": sql_server_inventory,
    }[form.engine](form)
