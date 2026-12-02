"""SQL generation: the model as an injected callable, plus a thin HTTP adapter.

`guard.py` never imports this; the generator is passed in. The interface is one
function, `generate(schema_ddl, question) -> str`, so a stub in tests and a real
model in production are interchangeable.
"""
from __future__ import annotations
import json
from urllib.parse import urlparse
from urllib.request import Request, urlopen

PROMPT = """You are a SQLite analyst. Write ONE read-only SELECT statement that answers the \
question using only the tables and columns in the schema. Do not modify data. Output the SQL \
alone, with no markdown fence.

Schema:
{schema}

Question: {question}
"""


def build_prompt(schema_ddl: str, question: str) -> str:
    return PROMPT.format(schema=schema_ddl.strip(), question=question.strip())


def http_generator(base: str, model: str, timeout: float = 60.0):
    """Return generate(schema_ddl, question) -> str, via an OpenAI-compatible chat endpoint."""
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError("http(s) base URL required")

    def generate(schema_ddl: str, question: str) -> str:
        payload = {"model": model, "temperature": 0,
                   "messages": [{"role": "user", "content": build_prompt(schema_ddl, question)}]}
        request = Request(base.rstrip("/") + "/v1/chat/completions",
                          data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read())
        content = body["choices"][0]["message"]["content"].strip()
        return content.removeprefix("```sql").removeprefix("```").removesuffix("```").strip()

    return generate
