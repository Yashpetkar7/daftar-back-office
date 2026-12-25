"""SQL safety for the owner analyst. Four layers, all in code:

1. parse with sqlglot: exactly one statement, a plain SELECT, only the pack's allowed views
2. rewrite: every view becomes (SELECT * FROM view WHERE workspace_id = '<ws>') so rows never cross workspaces;
   a LIMIT is added or capped
3. run under an SQLite authorizer that allows only reads of allowed views (and what those views read inside),
   and only an allow-list of functions
4. a time limit (5 s) via the progress handler

INVARIANTS rule 6: the analyst never runs a statement that is not a single SELECT on allowed views.
"""
from __future__ import annotations

import re
import sqlite3
import time
from typing import Any

import sqlglot
from sqlglot import exp

MAX_ROWS = 200
TIMEOUT_S = 5.0
ALLOWED_FUNCS = {"count", "sum", "avg", "min", "max", "round", "abs", "coalesce", "ifnull", "lower", "upper", "substr", "substring",
                 "length", "julianday", "date", "strftime", "total", "group_concat", "printf", "nullif", "iif", "instr", "replace",
                 "trim", "cast", "like", "glob", "greatest", "least"}
WS_RE = re.compile(r"^ws_[A-Za-z0-9]{4,40}$")


class SqlRejected(ValueError):
    pass


def check_and_rewrite(sql: str, allowed_views: set[str], workspace_id: str, max_rows: int = MAX_ROWS) -> str:
    if not WS_RE.match(workspace_id or ""):
        raise SqlRejected("bad workspace id")
    if not isinstance(sql, str) or not sql.strip():
        raise SqlRejected("empty query")
    try:
        stmts = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise SqlRejected(f"could not parse: {str(e)[:120]}") from e
    if len(stmts) != 1:
        raise SqlRejected("exactly one statement is allowed")
    tree = stmts[0]
    if not isinstance(tree, exp.Select):
        raise SqlRejected("only a single SELECT is allowed")
    if not tree.expressions or not (tree.args.get("from") or tree.args.get("from_")):
        raise SqlRejected("a query must select columns from one of the allowed views")
    for node in tree.walk():
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command,
                             exp.Pragma if hasattr(exp, "Pragma") else exp.Command, exp.Attach if hasattr(exp, "Attach") else exp.Command)):
            raise SqlRejected("only reading is allowed")
    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        name = t.name
        if t.args.get("db") or t.args.get("catalog"):
            raise SqlRejected("schema-qualified tables are not allowed")
        if name in cte_names:
            continue
        if name not in allowed_views:
            raise SqlRejected(f"'{name}' is not one of the allowed views")
    for f in tree.find_all(exp.Func):
        if isinstance(f, (exp.Cast, exp.Case, exp.If, exp.Paren, exp.Connector, exp.Binary, exp.Unary, exp.Predicate)):
            continue
        fname = str(f.name if isinstance(f, exp.Anonymous) else f.sql_name()).lower()
        if fname not in ALLOWED_FUNCS:
            raise SqlRejected(f"function {fname} is not allowed")

    def scope(node):
        if isinstance(node, exp.Table) and node.name in allowed_views and node.name not in cte_names:
            alias = node.alias or node.name
            sub = sqlglot.parse_one(f"SELECT * FROM {node.name} WHERE workspace_id = 'X'", read="sqlite")
            sub.find(exp.Literal).replace(exp.Literal.string(workspace_id))
            return exp.Subquery(this=sub, alias=exp.TableAlias(this=exp.to_identifier(alias)))
        return node

    tree = tree.transform(scope)
    lim = tree.args.get("limit")
    if lim is None:
        tree = tree.limit(max_rows)
    else:
        try:
            n = int(lim.expression.name) if lim.expression is not None else max_rows
        except (ValueError, AttributeError):
            n = max_rows
        tree = tree.limit(min(n, max_rows))
    out = tree.sql(dialect="sqlite")
    # check our own output once more: it must parse back as one SELECT over allowed views only
    try:
        again = [x for x in sqlglot.parse(out, read="sqlite") if x is not None]
    except sqlglot.errors.ParseError as e:
        raise SqlRejected("query is not valid SQL") from e
    if len(again) != 1 or not isinstance(again[0], exp.Select) or any(
            t.name not in allowed_views and t.name not in cte_names for t in again[0].find_all(exp.Table)):
        raise SqlRejected("query is not a plain SELECT over the allowed views")
    return out


def run_readonly(dbapi_conn: sqlite3.Connection, sql: str, allowed_views: set[str], timeout_s: float = TIMEOUT_S,
                 max_rows: int = MAX_ROWS) -> tuple[list[str], list[tuple]]:
    """Execute an already-checked query under an authorizer and a time limit."""
    def authorizer(action, arg1, arg2, dbname, inner):
        if action in (sqlite3.SQLITE_SELECT, getattr(sqlite3, "SQLITE_RECURSIVE", 33)):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if arg1 in allowed_views or (inner and inner in allowed_views):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK if (arg2 or "").lower() in ALLOWED_FUNCS else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    start = time.monotonic()

    def progress():
        return 1 if time.monotonic() - start > timeout_s else 0

    dbapi_conn.set_authorizer(authorizer)
    dbapi_conn.set_progress_handler(progress, 10_000)
    try:
        cur = dbapi_conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(max_rows)
        return cols, rows
    except sqlite3.DatabaseError as e:
        raise SqlRejected(f"query failed: {e}") from e
    finally:
        dbapi_conn.set_authorizer(None)
        dbapi_conn.set_progress_handler(None, 0)
