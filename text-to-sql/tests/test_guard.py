import sqlite3
import tempfile
import unittest
from pathlib import Path

from guard import (SqlRejected, check, confidence, consistency, execute, run, schema_index)

DDL = """
CREATE TABLE assets (id INTEGER, hostname TEXT, os TEXT, criticality INTEGER);
CREATE TABLE tickets (id INTEGER, asset_id INTEGER, opened_at TEXT, severity TEXT);
"""


def sandbox():
    """A throwaway sqlite file with the synthetic schema, opened read-only via URI."""
    directory = tempfile.TemporaryDirectory()
    path = Path(directory.name) / "analytics.db"
    connection = sqlite3.connect(path)
    connection.executescript(DDL)
    connection.execute("INSERT INTO assets VALUES (1, 'web01', 'debian', 5)")
    connection.execute("INSERT INTO tickets VALUES (1, 1, '2026-01-01', 'high')")
    connection.commit()
    connection.close()
    return directory, f"file:{path}?mode=ro"


class GuardTests(unittest.TestCase):
    def test_allows_a_plain_select_and_enforces_a_limit(self):
        statement = check("SELECT hostname FROM assets")
        self.assertIn("LIMIT 1000", statement.sql())
        self.assertNotIn("LIMIT", check("SELECT hostname FROM assets LIMIT 5").sql().replace("LIMIT 5", ""))

    def test_rejects_multiple_statements(self):
        with self.assertRaises(SqlRejected): check("SELECT 1; DROP TABLE assets")

    def test_rejects_dml_and_ddl(self):
        for sql in ("DELETE FROM assets", "UPDATE assets SET os='x'", "DROP TABLE assets",
                    "INSERT INTO assets VALUES (1)", "ALTER TABLE assets ADD COLUMN x"):
            with self.assertRaises(SqlRejected, msg=sql): check(sql)

    def test_rejects_dml_hidden_in_a_cte(self):
        with self.assertRaises(SqlRejected):
            check("WITH moved AS (DELETE FROM assets RETURNING *) SELECT * FROM moved")

    def test_rejects_attach_pragma_and_commands(self):
        for sql in ("ATTACH DATABASE 'x.db' AS x", "PRAGMA writable_schema=1", "VACUUM"):
            with self.assertRaises(SqlRejected, msg=sql): check(sql)

    def test_rejects_dangerous_functions(self):
        for sql in ("SELECT load_extension('evil')", "SELECT writefile('/tmp/x', 'y')"):
            with self.assertRaises(SqlRejected, msg=sql): check(sql)

    def test_allows_a_union_of_selects(self):
        self.assertIsNotNone(check("SELECT hostname FROM assets UNION SELECT hostname FROM assets"))

    def test_schema_index_reads_tables_and_columns(self):
        index = schema_index(DDL)
        self.assertEqual(index["assets"], {"id", "hostname", "os", "criticality"})
        self.assertIn("severity", index["tickets"])

    def test_confidence_drops_on_unknown_references(self):
        known, issues = confidence(check("SELECT hostname FROM assets"), schema_index(DDL))
        self.assertEqual((known, issues), (1.0, []))
        low, problems = confidence(check("SELECT secret FROM ghost"), schema_index(DDL))
        self.assertLess(low, 1.0)
        self.assertTrue(any("unknown_table" in item for item in problems))

    def test_consistency_counts_agreement(self):
        self.assertEqual(consistency(["SELECT 1", "select 1", "SELECT 1"]), 1.0)
        self.assertEqual(consistency(["SELECT 1", "SELECT 2"]), 0.5)

    def test_execute_runs_read_only(self):
        directory, uri = sandbox()
        with directory:
            rows = execute(check("SELECT hostname FROM assets"), uri)
            self.assertEqual(rows, [("web01",)])

    def test_run_gates_low_confidence_until_confirmed(self):
        directory, uri = sandbox()
        with directory:
            generate = lambda schema, question: "SELECT secret FROM ghost"
            pending = run("show secrets", generate, DDL, uri, samples=1)
            self.assertEqual(pending["status"], "needs_confirmation")
            self.assertNotIn("rows", pending)

    def test_run_returns_rows_and_sql_on_the_happy_path(self):
        directory, uri = sandbox()
        with directory:
            generate = lambda schema, question: "SELECT count(*) FROM assets"
            result = run("how many assets", generate, DDL, uri, samples=1)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["rows"], [(1,)])
            self.assertIn("SELECT", result["sql"])

    def test_run_propagates_rejection(self):
        directory, uri = sandbox()
        with directory:
            with self.assertRaises(SqlRejected):
                run("wipe", lambda schema, question: "DROP TABLE assets", DDL, uri, samples=1)


if __name__ == "__main__": unittest.main()
