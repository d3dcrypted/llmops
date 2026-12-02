# Design decisions

One entry per non-obvious choice: what was decided, why, and what was rejected.
`README.md` says what exists; this file says why it exists this way.

## 1. The first non-stdlib dependency in the tree is a SQL parser

- **Decided by:** Human.
- **Choice:** `sqlglot` is a pinned dependency of this block only (`requirements.txt`).
- **Why:** every other block is dependency-free because its logic is a few dozen lines.
  Parsing SQL correctly is not; a hand-rolled parser is the classic source of an
  allow-list bypass. A parser is a tool, and re-implementing it is how the guards get
  holes. The dependency is pure-Python and offline, so CI stays offline.
- **Rejected:** regex checks (one comment or one Unicode trick away from a bypass) and a
  hand-written parser.

## 2. Allow-list, not denylist

- **Decided by:** Human.
- **Choice:** the root must be a SELECT/UNION (allow), and functions must be in a known
  set; everything else is refused.
- **Why:** a denylist enumerates what the author thought of; `SELECT load_extension('x')`
  passed a node-type denylist during review and only the function allow-list stopped it.
  The set of safe reads is bounded; the set of dangerous things is not.
- **Rejected:** blocking a fixed list of keywords.

## 3. Walk the whole tree, do not trust the root

- **Decided by:** Human.
- **Choice:** the check walks every node, so DML inside a CTE is caught even though the
  outer statement is a SELECT.
- **Why:** `WITH d AS (DELETE ... RETURNING *) SELECT * FROM d` is a SELECT at the root
  and a write underneath. Checking only the root type is the exact hole it exploits.
- **Rejected:** validating the top-level statement only.

## 4. Read-only is enforced by the engine, not the parser

- **Decided by:** Human.
- **Choice:** execution opens `file:...?mode=ro` with a `set_authorizer` that permits
  SELECT/READ and nothing else, plus a progress-handler time budget.
- **Why:** the parser is the gate; the engine is the backstop for what the gate missed.
  Defense that does not depend on the same assumption twice is the point.
- **Rejected:** trusting the AST check alone and running on a normal connection.

## 5. Confidence is deterministic, then gated

- **Decided by:** Human.
- **Choice:** confidence is schema-existence plus sample self-consistency; below the
  threshold the tool does not run the query without confirmation.
- **Why:** a low-confidence query is often a low-confidence *answer*, and the useful move
  is to show the human the SQL and the reasons rather than silently run it. The result is
  always returned with its SQL so it can be audited.
- **Rejected:** an LLM-judged confidence, which is another untrusted model in the trust
  path for the run decision.
