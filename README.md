# Database Inventory

Run this Python app on a computer that can reach your PostgreSQL, Oracle, or Microsoft SQL Server host. It shows the number of databases or Oracle containers discovered, their scan status, and a table inventory with database, schema or owner, table name, and type. Each export contains the full inventory for the last scan.

## Run locally

Requires Python 3.10 or later. For SQL Server, also install [Microsoft ODBC Driver 18 for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server). Use the system prerequisites in Microsoft's platform-specific installation instructions.

Extract the archive, open a terminal in this directory, and run:

```sh
python -m venv .venv
```

Activate the environment on macOS or Linux:

```sh
source .venv/bin/activate
```

In Windows PowerShell, use:

```powershell
.\.venv\Scripts\Activate.ps1
```

Then install the dependencies and start the application:

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local app](http://127.0.0.1:8000), select an engine, and enter the host, TCP port, initial database or service name, and username and password. Select **Discover databases**. Use **Export Excel** or **Export PDF** after the scan. Use the database selector to narrow the on-screen table list. The export includes every database and table from the scan.

## Connection and inventory scope

| Engine | Initial connection | Discovery scope and permissions |
| --- | --- | --- |
| PostgreSQL | An accessible database, commonly `postgres` | `pg_database` lists cluster databases, including templates. The role needs `CONNECT` to scan each database. `information_schema.tables` lists visible base and foreign tables. |
| Oracle | Use the CDB root service for multitenant discovery. A PDB or non-CDB service can be scanned directly. | A root scan counts the CDB root and the PDBs visible through `V$PDBS`, including the seed when visible. The common user needs root catalog access, suitable `CONTAINER_DATA` visibility, and the privileges to enter each PDB, including `SET CONTAINER`. `ALL_TABLES` lists visible tables within each container. |
| SQL Server | An accessible database, commonly `master`, using a SQL Server login | `sys.databases` lists the databases visible to the login, including visible system databases. Each scan opens a connection to that database. Catalog permissions control table visibility. |

The default inventory focuses on user tables. **Include system tables** includes visible PostgreSQL system schemas, Oracle-maintained schemas, or SQL Server system tables. Disabled, closed, and inaccessible databases can appear with a scan status of **Skipped** or **Error** and a blank table count. A successful scan with no visible tables has a count of zero. Discovery totals reflect the account's catalog visibility.

PostgreSQL defaults to certificate and hostname verification. Configure the [libpq trusted root certificate](https://www.postgresql.org/docs/current/libpq-ssl.html) and use the hostname on the server certificate. Oracle defaults to TCPS using python-oracledb Thin mode and a trusted server certificate. Enter your listener's port. For Oracle deployments where Thin mode cannot switch into a PDB, connect directly to that PDB's service for its inventory. SQL Server uses encrypted connections with server certificate validation by default.

The application listens on the local loopback interface. It uses catalog queries and, for Oracle root scans, a session-level container switch. It does not retrieve table contents. The application clears the password from the form on submission, does not store it, and does not include credentials in exported reports. Keep the application local to the operator's machine.

## Source files

| File | Purpose |
| --- | --- |
| `app.py` | Local FastAPI server and discovery and export routes |
| `inventory.py` | Connection handling and database catalog queries |
| `exports.py` | Excel workbooks and paginated PDF reports |
| `index.html`, `app.js`, `style.css` | Browser interface |
| `requirements.txt` | Python dependencies |

Catalog references: [PostgreSQL tables](https://www.postgresql.org/docs/current/infoschema-tables.html), [Oracle multitenant privileges](https://docs.oracle.com/en/database/oracle/oracle-database/26/dbseg/how-oracle-multitenant-option-affects-privileges.html), [SQL Server metadata visibility](https://learn.microsoft.com/en-us/sql/relational-databases/security/metadata-visibility-configuration).
