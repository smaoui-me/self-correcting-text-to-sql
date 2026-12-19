"""SQLite execution boundary: read-only, single statement, bounded work/results."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, TypedDict


class QueryResult(TypedDict):
    columns: list[str]
    rows: list[list[Any]]


class SchemaChunk(TypedDict):
    table: str
    ddl: str
    related_tables: list[str]


class Database:
    def __init__(self, path: Path, max_rows: int = 1000, timeout: float = 2.0,
                 max_result_bytes: int = 1_000_000,
                 max_value_bytes: int = 256_000,
                 max_columns: int = 100,
                 max_sql_chars: int = 20_000):
        self.path = Path(path).resolve()
        if not self.path.is_file():
            raise FileNotFoundError(f"Database missing: {self.path}. Run python scripts/setup_db.py")
        limits = (max_rows, timeout, max_result_bytes, max_value_bytes,
                  max_columns, max_sql_chars)
        if any(value <= 0 for value in limits):
            raise ValueError("Database execution limits must be positive")
        self.max_rows = max_rows
        self.timeout = timeout
        self.max_result_bytes = max_result_bytes
        self.max_value_bytes = max_value_bytes
        self.max_columns = max_columns
        self.max_sql_chars = max_sql_chars

    def connect(self):
        connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True,
                                     timeout=self.timeout)
        # These are database-enforced controls. They apply even when SQL is
        # disguised with comments, CTEs, or unusual whitespace.
        connection.enable_load_extension(False)
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        defensive = getattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE", None)
        if defensive is not None and hasattr(connection, "setconfig"):
            connection.setconfig(defensive, True)
        for category, limit in (
            (getattr(sqlite3, "SQLITE_LIMIT_LENGTH", None), self.max_value_bytes),
            (getattr(sqlite3, "SQLITE_LIMIT_SQL_LENGTH", None), self.max_sql_chars),
            (getattr(sqlite3, "SQLITE_LIMIT_COLUMN", None), self.max_columns),
            (getattr(sqlite3, "SQLITE_LIMIT_ATTACHED", None), 0),
        ):
            if category is not None and hasattr(connection, "setlimit"):
                connection.setlimit(category, limit)
        return connection

    def schema(self) -> str:
        # DDL includes foreign keys, which are essential for choosing valid joins.
        with closing(self.connect()) as connection:
            rows = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        return "\n\n".join(row[0] for row in rows if row[0])

    def schema_chunks(self) -> list[SchemaChunk]:
        """Return one retrievable document per table plus its FK neighbors."""
        with closing(self.connect()) as connection:
            rows = connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            table_names = {row[0] for row in rows}
            related = {name: set() for name in table_names}
            for name in table_names:
                quoted = name.replace('"', '""')
                for foreign_key in connection.execute(
                    f'PRAGMA foreign_key_list("{quoted}")'
                ).fetchall():
                    target = foreign_key[2]
                    if target in table_names:
                        related[name].add(target)
                        related[target].add(name)
        return [
            {"table": name, "ddl": ddl,
             "related_tables": sorted(related[name], key=str.casefold)}
            for name, ddl in rows if ddl
        ]

    def referenced_tables(self, sql: str) -> list[str]:
        """Identify tables read by SQL without running the query itself."""
        tables: set[str] = set()

        def observe(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_READ and arg1:
                tables.add(arg1)
            return sqlite3.SQLITE_OK

        with closing(self.connect()) as connection:
            connection.set_authorizer(observe)
            connection.execute("EXPLAIN " + sql).fetchall()
        return sorted(tables, key=str.casefold)

    def execute(self, sql: str) -> QueryResult:
        if not isinstance(sql, str) or not sql.strip():
            raise sqlite3.OperationalError("A non-empty SQL statement is required")
        if len(sql) > self.max_sql_chars:
            raise sqlite3.OperationalError(
                f"SQL exceeds the {self.max_sql_chars} character limit")
        # An allowlist at SQLite's authorizer boundary handles comments and CTEs;
        # keyword matching alone cannot securely classify arbitrary SQL.
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ,
                   sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}

        def authorize(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in {
                "load_extension", "writefile", "readfile"
            }:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

        deadline = time.perf_counter() + self.timeout
        with closing(self.connect()) as connection:
            connection.set_authorizer(authorize)
            connection.set_progress_handler(lambda: int(time.perf_counter() > deadline), 1000)
            cursor = connection.execute(sql)
            if cursor.description is None:
                raise sqlite3.OperationalError("A SELECT result is required")
            rows = cursor.fetchmany(self.max_rows + 1)
            if len(rows) > self.max_rows:
                raise sqlite3.OperationalError(
                    f"Result exceeds {self.max_rows} rows; aggregate or use an appropriate LIMIT"
                )
            columns = [item[0] for item in cursor.description]
            size = sum(len(name.encode("utf-8", errors="replace")) for name in columns)
            for row in rows:
                for value in row:
                    if isinstance(value, bytes):
                        size += len(value)
                    elif value is not None:
                        size += len(str(value).encode("utf-8", errors="replace"))
                    if size > self.max_result_bytes:
                        raise sqlite3.OperationalError(
                            f"Result exceeds the {self.max_result_bytes} byte limit; "
                            "aggregate or select fewer values")
            return {"columns": columns, "rows": [list(row) for row in rows]}
