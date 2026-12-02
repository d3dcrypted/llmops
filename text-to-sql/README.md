# LLMOps Text-to-SQL with Guardrails

Turn a natural-language question into SQL, then refuse to trust it. The model is
untrusted, so every statement is parsed and policed before it runs, executed on a
read-only connection, scored for confidence, and returned to the user with the SQL
that produced the answer.

## Roadmap

- [x] sqlglot AST allow-list (single read-only SELECT; no DML/DDL/PRAGMA/ATTACH/Command; function allow-list; enforced LIMIT)
- [x] read-only sqlite sandbox (mode=ro URI + SQLite authorizer + wall-clock budget)
- [x] deterministic confidence and a confirm-before-run gate for low confidence
- [x] results returned with the SQL for audit, plus the reasons confidence was lowered
- [ ] schema-aware repair loop (feed the rejection back to the model)
- [ ] execution-accuracy eval on a golden question set

## Why three layers

One check is one bypass. The parser check (layer 1) sees structure but can be defeated
by anything it does not model; the sqlite `mode=ro` URI and `set_authorizer` (layer 2)
are the engine refusing, not a string match; the progress handler (layer 3) bounds a
query that is legal but pathological. `check()` is the primary gate; layers 2 and 3 are
what is still true when the gate is wrong.

A `WITH ... (DELETE ...) SELECT` is blocked by walking the whole tree, not by trusting
the root node; `SELECT load_extension('x')` is blocked by the function allow-list — a
node-type denylist alone lets it through, which is why the allow-list exists.

## Confidence and the confirm gate

Deterministic signals only: the query parsed, every table and column it names exists in
the schema, and the samples agree with each other. Below the threshold, `run()` returns
`status: needs_confirmation` with the SQL and the reasons instead of executing; the
caller shows it and re-invokes with `confirmed=True`.

## Run

```bash
pip install -r requirements.txt
python3 -m unittest discover -s tests -v
```

The schema is synthetic. Point it at a read-only replica in production; never the
primary, never with write credentials.

## Authorship

Human thought, machine hand. The author set the direction, took the decisions and
reviewed the result; an AI assistant produced the drafting, the code and the prose in
this file. Mistakes are the author's.

## License

MIT
