"""Optional HTTP adapters for the retrieval stages. Stdlib only; rag_core never imports this.

Embeddings: OpenAI-compatible POST {base}/v1/embeddings, as served by Ollama and by
            llama-server with an embedding model.
Rerank:     POST {base}/v1/rerank, as served by llama-server --reranking.

The base URL is operator input, not end-user input, so these are not an SSRF boundary;
responses are validated because a proxy or a wrong model would otherwise fail silently
into bad vectors.
"""
import json
from urllib.parse import urlparse
from urllib.request import Request, urlopen

MAX_REPLY_BYTES = 64 * 1024 * 1024

def _post(base: str, path: str, payload: dict, timeout: float) -> dict:
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError("http(s) base URL required")
    request = Request(base.rstrip("/") + path, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=timeout) as response:
        body = response.read(MAX_REPLY_BYTES + 1)
    if len(body) > MAX_REPLY_BYTES:
        raise ValueError("reply exceeds MAX_REPLY_BYTES")
    return json.loads(body)

def http_embedder(base: str, model: str, timeout: float = 60.0):
    """Return embed(texts) -> list[vector], in input order."""
    def embed(texts: list[str]) -> list[list[float]]:
        data = _post(base, "/v1/embeddings", {"model": model, "input": texts}, timeout).get("data")
        if not isinstance(data, list) or len(data) != len(texts):
            raise ValueError("embedding reply: wrong item count")
        rows = sorted(data, key=lambda item: item.get("index", -1))
        if [row.get("index") for row in rows] != list(range(len(texts))):
            raise ValueError("embedding reply: bad indices")
        vectors = [row.get("embedding") for row in rows]
        if not all(isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v)
                   for v in vectors):
            raise ValueError("embedding reply: non-numeric vector")
        return vectors
    return embed

def http_reranker(base: str, model: str, timeout: float = 60.0):
    """Return score(query, texts) -> list[float], in input order."""
    def score(query: str, texts: list[str]) -> list[float]:
        results = _post(base, "/v1/rerank",
                        {"model": model, "query": query, "documents": texts}, timeout).get("results")
        by_index = {}
        for item in results if isinstance(results, list) else []:
            index, value = item.get("index"), item.get("relevance_score")
            if not (isinstance(index, int) and 0 <= index < len(texts) and isinstance(value, (int, float))):
                raise ValueError("rerank reply: bad item")
            by_index[index] = float(value)
        if len(by_index) != len(texts):
            raise ValueError("rerank reply: missing scores")
        return [by_index[i] for i in range(len(texts))]
    return score
