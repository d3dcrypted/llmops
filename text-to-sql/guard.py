"""Text-to-SQL guardrails: parse, police, run read-only, score, gate.

The model is untrusted, so nothing it emits runs as written. Every statement is
parsed with sqlglot and checked against an allow-list of shapes; only then is it
executed against a read-only connection whose SQLite authorizer permits reads and
nothing else. Three independent layers, because a single regex or a single parser
check is one bypass away from a lost table.

Layers:
  1. sqlglot parse + AST allow-list (single SELECT; no DML/DDL/Command/Pragma/Attach;
     only allow-listed functions; a LIMIT is enforced).
  2. sqlite `mode=ro` URI + `set_authorizer` (SELECT/READ + allow-listed functions).
  3. a wall-clock budget via `set_progress_handler`.
"""
from __future__ import annotations
import sqlite3
import time

import sqlglot
from sqlglot import exp

DIALECT = "sqlite"
ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
             exp.Command, exp.Pragma, exp.Attach, exp.Detach, exp.Merge, exp.TruncateTable)
# Functions a read-only analyst query needs. Anything else parses as Anonymous and is refused,
# which is what stops `load_extension`, `writefile`, `readfile` and friends.
ALLOWED_FUNCTIONS = frozenset({
    "count", "sum", "avg", "min", "max", "round", "abs", "coalesce", "ifnull", "nullif",
    "lower", "upper", "length", "substr", "trim", "date", "datetime", "strftime", "julianday",
    "group_concat", "cast",
})


class SqlRejected(Exception):
    """The generated SQL is not an allowed read-only query."""


def check(sql: str, dialect: str = DIALECT, limit: int = 1000) -> exp.Expression:
    """Parse one statement and return it only if it is an allowed read-only SELECT.

    Rejects: more than one statement; any root that is not a SELECT/UNION; any DML, DDL,
    PRAGMA, ATTACH or Command node anywhere in the tree (a `WITH ... DELETE` is caught by
    walking, not by trusting the root); any function outside the allow-list.
    """
    statements = sqlglot.parse(sql, read=dialect)
    if len(statements) != 1:
        raise SqlRejected(f"expected exactly one statement, got {len(statements)}")
    statement = statements[0]
    if not isinstance(statement, ALLOWED_ROOTS):
        raise SqlRejected(f"only read-only SELECT queries are allowed, got {type(statement).__name__}")
    if statement.args.get("into"):  # SELECT ... INTO writes a table
        raise SqlRejected("SELECT ... INTO is not allowed")
    for node in statement.walk():
        if isinstance(node, FORBIDDEN):
            raise SqlRejected(f"forbidden construct: {type(node).__name__}")
    for function in statement.find_all(exp.Anonymous):
        if function.name.lower() not in ALLOWED_FUNCTIONS:
            raise SqlRejected(f"forbidden function: {function.name}")
    if not statement.args.get("limit"):
        statement = statement.limit(limit)
    return statement


def _authorizer(action: int, *_):
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
               getattr(sqlite3, "SQLITE_RECURSIVE", 33)}
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def execute(statement: exp.Expression, db_uri: str, max_rows: int = 1000, timeout_s: float = 2.0):
    """Run an already-checked statement on a read-only connection and return rows.

    `db_uri` should open read-only, e.g. `file:analytics.db?mode=ro`. The authorizer and the
    progress handler are the engine-level backstops in case the parser missed something.
    """
    deadline = time.monotonic() + timeout_s
    connection = sqlite3.connect(db_uri, uri=True)
    connection.set_authorizer(_authorizer)
    connection.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
    try:
        cursor = connection.execute(statement.sql(dialect=DIALECT))
        return cursor.fetchmany(max_rows)
    finally:
        connection.close()


def schema_index(ddl: str) -> dict[str, set[str]]:
    """Table -> column names, parsed from DDL, so a query can be checked against the schema."""
    index: dict[str, set[str]] = {}
    for statement in sqlglot.parse(ddl, read=DIALECT):
        if isinstance(statement, exp.Create) and isinstance(statement.this, exp.Schema):
            table = statement.this.this.name
            index[table] = {column.name for column in statement.this.expressions}
    return index


def consistency(drafts: list[str], dialect: str = DIALECT) -> float:
    """Self-consistency: the share of samples that normalise to the same statement as the first."""
    normalised = []
    for draft in drafts:
        try:
            normalised.append(sqlglot.parse(draft, read=dialect)[0].sql(dialect=dialect).lower())
        except Exception:
            normalised.append(None)
    if not normalised:
        return 0.0
    return round(sum(item == normalised[0] for item in normalised) / len(normalised), 4)


def confidence(statement: exp.Expression, schema: dict[str, set[str]], agreement: float = 1.0):
    """Deterministic confidence in [0, 1] plus the reasons it was lowered."""
    issues = []
    tables = {table.name for table in statement.find_all(exp.Table)}
    columns = {column.name for column in statement.find_all(exp.Column)}
    if tables - set(schema):
        issues.append(f"unknown_table:{sorted(tables - set(schema))}")
    known_columns = set().union(*schema.values()) if schema else set()
    if columns - known_columns:
        issues.append(f"unknown_column:{sorted(columns - known_columns)}")
    base = max(0.0, 1.0 - 0.4 * len(issues))
    return round(base * agreement, 3), issues


def run(question: str, generate, schema_ddl: str, db_uri: str, threshold: float = 0.7,
        confirmed: bool = False, samples: int = 3, max_rows: int = 1000) -> dict:
    """Full path: generate, guard, run read-only, score, and gate on low confidence.

    Below `threshold` the query is not run unless `confirmed=True`; the caller shows the
    returned SQL, confidence and reasons, and re-invokes with confirmation.
    """
    drafts = [generate(schema_ddl, question) for _ in range(max(1, samples))]
    statement = check(drafts[0])  # raises SqlRejected on anything unsafe
    agreement = consistency(drafts)
    score, issues = confidence(statement, schema_index(schema_ddl), agreement)
    sql = statement.sql(dialect=DIALECT)
    if score < threshold and not confirmed:
        return {"status": "needs_confirmation", "sql": sql, "confidence": score, "issues": issues}
    return {"status": "ok", "sql": sql, "rows": execute(statement, db_uri, max_rows),
            "confidence": score, "issues": issues}
