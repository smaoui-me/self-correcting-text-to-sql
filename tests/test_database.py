import sqlite3
import pytest
from src.agent.nodes import clean_sql
from src.database import Database


@pytest.mark.parametrize("sql", [
    "DELETE FROM Customer", "DROP TABLE Customer", "UPDATE Customer SET FirstName='X'",
    "INSERT INTO Artist VALUES (99, 'X')", "REPLACE INTO Artist VALUES (99, 'X')",
    "ATTACH DATABASE ':memory:' AS other", "DETACH DATABASE main",
    "PRAGMA query_only=OFF", "BEGIN", "SELECT 1; DELETE FROM Customer",
    "WITH x AS (SELECT 1) DELETE FROM Customer", "SELECT load_extension('x')",
    "CREATE TEMP TABLE stolen(value)", "ALTER TABLE Customer ADD COLUMN secret TEXT",
    "CREATE VIEW customer_view AS SELECT * FROM Customer",
    "CREATE TRIGGER customer_trigger AFTER UPDATE ON Customer BEGIN SELECT 1; END",
    "REINDEX", "ANALYZE", "VACUUM", "EXPLAIN DELETE FROM Customer",
    "SELECT readfile('secret.txt')", "SELECT writefile('secret.txt', 'x')",
])
def test_rejects_unsafe_statements(database, sql):
    before = database.path.read_bytes()
    with pytest.raises(sqlite3.Error):
        database.execute(sql)
    assert database.path.read_bytes() == before
    assert database.execute("SELECT COUNT(*) FROM Customer")["rows"] == [[3]]


def test_safe_cte_and_schema(database):
    assert database.execute("/* comment */ WITH x AS (SELECT 1 AS n) SELECT n FROM x")["rows"] == [[1]]
    assert "REFERENCES" in database.schema()


@pytest.mark.parametrize("sql, expected", [
    ("SELECT COUNT(*), SUM(Total) FROM Invoice", [[3, 10.0]]),
    ("SELECT CustomerId, ROW_NUMBER() OVER (ORDER BY CustomerId) FROM Customer", [[1, 1], [2, 2], [3, 3]]),
    ("SELECT CustomerId FROM Customer UNION SELECT CustomerId FROM Invoice ORDER BY 1", [[1], [2], [3]]),
    ("SELECT CASE WHEN EXISTS(SELECT 1 FROM Invoice) THEN 'yes' ELSE 'no' END", [["yes"]]),
    ("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<5) SELECT SUM(x) FROM n", [[15]]),
])
def test_permits_legitimate_analytical_queries(database, sql, expected):
    assert database.execute(sql)["rows"] == expected


def test_schema_chunks_and_reference_discovery(database):
    chunks = {chunk["table"]: chunk for chunk in database.schema_chunks()}
    assert {"Customer", "Invoice", "InvoiceLine"} <= chunks.keys()
    assert "Invoice" in chunks["Customer"]["related_tables"]
    assert database.referenced_tables(
        "SELECT c.CustomerId FROM Customer c JOIN Invoice i ON i.CustomerId=c.CustomerId"
    ) == ["Customer", "Invoice"]


def test_result_limit_is_error_not_silent_truncation(database):
    with pytest.raises(sqlite3.OperationalError, match="exceeds"):
        Database(database.path, max_rows=1).execute("SELECT * FROM Customer")


def test_result_byte_limit(database):
    with pytest.raises(sqlite3.OperationalError, match="byte limit"):
        Database(database.path, max_result_bytes=8).execute(
            "SELECT FirstName, LastName FROM Customer LIMIT 1")


def test_single_value_limit(database):
    with pytest.raises(sqlite3.Error):
        Database(database.path, max_value_bytes=128).execute("SELECT randomblob(1000)")


def test_column_limit(database):
    sql = "SELECT " + ", ".join("1" for _ in range(11))
    with pytest.raises(sqlite3.Error):
        Database(database.path, max_columns=10).execute(sql)


def test_sql_length_limit(database):
    with pytest.raises(sqlite3.OperationalError, match="character limit"):
        Database(database.path, max_sql_chars=20).execute("SELECT 1 /* padding padding */")


@pytest.mark.parametrize("sql", ["SELEC FROM", "SELECT 1; SELECT 2", "SELECT \x00"])
def test_malformed_or_multiple_sql_is_rejected_safely(database, sql):
    with pytest.raises(sqlite3.Error):
        database.execute(sql)


def test_timeout(database):
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        Database(database.path, timeout=0.001).execute(
            "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n) SELECT SUM(x) FROM n")


def test_missing_database_does_not_create_file(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(FileNotFoundError):
        Database(path)
    assert not path.exists()


@pytest.mark.parametrize("text", ["SELECT 1", "```sql\nSELECT 1\n```", "```\nSELECT 1\n```"])
def test_sql_fences(text):
    assert clean_sql(text) == "SELECT 1"
