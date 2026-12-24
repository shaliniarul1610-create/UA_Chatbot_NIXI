from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import quote

import requests
from rank_bm25 import BM25Okapi
from langchain.tools import tool

BASE = Path(__file__).resolve().parent
CATALOG_FILE = BASE / "repositories.json"
INDEX_FILE = BASE / "index.json"
GITHUB_API = "https://api.github.com"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
EMBED_MODEL = os.getenv("EMBED_MODEL", "all-minilm:latest")
MAX_REPOSITORIES = 25
MAX_FILES_PER_REPO = 4
MAX_CHUNKS_PER_REPO = 8
MAX_FILE_BYTES = 120_000
CHUNK_CHARS = 1200
OVERLAP = 180

TEXT_SUFFIXES = {
    ".md", ".mdx", ".rst", ".txt", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".java", ".go", ".rs", ".c", ".h", ".cpp", ".cs", ".php", ".json",
    ".xml", ".html", ".yml", ".yaml", ".toml", ".ini", ".cfg"
}
SKIP_PARTS = {
    "node_modules", "vendor", "dist", "build", ".git", "coverage",
    "third_party", "testdata", "__pycache__"
}


def _headers():
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NIXI-UA-Knowledge-RAG"
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get_json(url: str):
    response = requests.get(url, headers=_headers(), timeout=25)
    response.raise_for_status()
    return response.json()


def _embed(text: str) -> list[float]:
    response = requests.post(
        f"{OLLAMA_URL}/api/embeddings",
        json={"model": EMBED_MODEL, "prompt": text},
        timeout=180,
    )
    response.raise_for_status()
    vector = response.json().get("embedding")
    if not vector:
        raise RuntimeError("Ollama returned an empty embedding.")
    return vector


def _chunks(text: str):
    text = re.sub(r"\s+", " ", text).strip()
    step = CHUNK_CHARS - OVERLAP
    for start in range(0, len(text), step):
        part = text[start:start + CHUNK_CHARS].strip()
        if len(part) >= 100:
            yield part


def _candidate_files(tree: list[dict]) -> list[dict]:
    files = []
    for item in tree:
        path = item.get("path", "")
        lower = path.lower()
        parts = set(lower.split("/"))
        suffix = Path(lower).suffix
        if item.get("type") != "blob" or suffix not in TEXT_SUFFIXES:
            continue
        if parts & SKIP_PARTS or item.get("size", 0) > MAX_FILE_BYTES:
            continue
        name = Path(lower).name
        score = 0
        if name in {"readme.md", "readme.rst", "readme.txt"}:
            score += 100
        if lower.startswith(("docs/", "doc/", "documentation/")):
            score += 35
        if any(term in lower for term in ("idna", "unicode", "email", "eai", "url", "domain", "international", "smtp", "validation")):
            score += 25
        if suffix in {".md", ".rst", ".txt"}:
            score += 12
        if suffix in {".py", ".js", ".ts", ".go", ".rs", ".java"}:
            score += 5
        files.append((score, item))
    files.sort(key=lambda pair: (-pair[0], pair[1].get("path", "")))
    return [item for _, item in files[:MAX_FILES_PER_REPO]]


def build_github_knowledge_index(progress=None) -> dict:
    """Fetch and embed the configured public repositories into a persistent local RAG index."""
    if not CATALOG_FILE.exists():
        raise FileNotFoundError(f"Repository catalog not found: {CATALOG_FILE}")
    catalog = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    repositories = catalog.get("repositories", [])[:MAX_REPOSITORIES]
    all_chunks = []
    reports = []
    for repo_no, item in enumerate(repositories, 1):
        full_name = item["full_name"]
        if progress:
            progress(f"Fetching {repo_no}/{len(repositories)}: {full_name}")
        try:
            metadata = _get_json(f"{GITHUB_API}/repos/{full_name}")
            branch = metadata.get("default_branch") or "main"
            tree_data = _get_json(
                f"{GITHUB_API}/repos/{full_name}/git/trees/{quote(branch, safe='')}?recursive=1"
            )
            tree = tree_data.get("tree", [])
            selected = _candidate_files(tree)
            repo_chunks = []
            for file_item in selected:
                path = file_item["path"]
                raw_url = (
                    f"https://raw.githubusercontent.com/{full_name}/"
                    f"{quote(branch, safe='')}/{quote(path, safe='/')}"
                )
                response = requests.get(raw_url, headers={"User-Agent": "NIXI-UA-Knowledge-RAG"}, timeout=25)
                response.raise_for_status()
                content = response.content[:MAX_FILE_BYTES].decode("utf-8", errors="replace")
                for part in _chunks(content):
                    repo_chunks.append({
                        "source": f"https://github.com/{full_name}/blob/{branch}/{path}",
                        "repository": full_name,
                        "path": path,
                        "text": part,
                    })
                    if len(repo_chunks) >= MAX_CHUNKS_PER_REPO:
                        break
                if len(repo_chunks) >= MAX_CHUNKS_PER_REPO:
                    break

            for chunk in repo_chunks:
                chunk["embedding"] = _embed(chunk["text"])
                all_chunks.append(chunk)

            reports.append({
                "repository": full_name,
                "status": "indexed" if repo_chunks else "no_supported_text_files",
                "files_selected": len(selected),
                "chunks_indexed": len(repo_chunks),
            })
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            reports.append({"repository": full_name, "status": f"HTTP {status}", "chunks_indexed": 0})
        except Exception as exc:
            reports.append({"repository": full_name, "status": f"error: {str(exc)[:220]}", "chunks_indexed": 0})

    if not all_chunks:
        raise RuntimeError(
            "No GitHub content was indexed. Check internet access, GitHub API limits, "
            "repository availability and Ollama embedding connectivity."
        )

    payload = {
        "metadata": {
            "repository_count": len(repositories),
            "indexed_repository_count": len({c["repository"] for c in all_chunks}),
            "chunk_count": len(all_chunks),
            "embedding_model": EMBED_MODEL,
        },
        "chunks": all_chunks,
        "repository_reports": reports,
    }
    INDEX_FILE.write_text(json.dumps(payload), encoding="utf-8")
    return payload["metadata"] | {"repository_reports": reports}


def _load_index():
    if not INDEX_FILE.exists():
        return []
    try:
        return json.loads(INDEX_FILE.read_text(encoding="utf-8")).get("chunks", [])
    except (OSError, ValueError, TypeError):
        return []


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def retrieve_github_knowledge(query: str, top_k: int = 5) -> list[dict]:
    docs = _load_index()
    if not docs:
        return []
    qvec = _embed(query)
    semantic = sorted(
        range(len(docs)),
        key=lambda i: _cosine(qvec, docs[i]["embedding"]),
        reverse=True
    )
    corpus = [re.findall(r"[\w.-]+", d["text"].lower()) for d in docs]
    bm25 = BM25Okapi(corpus)
    lexical_scores = bm25.get_scores(re.findall(r"[\w.-]+", query.lower()))
    lexical = sorted(range(len(docs)), key=lambda i: lexical_scores[i], reverse=True)

    fused = {}
    for rank, idx in enumerate(semantic, 1):
        fused[idx] = fused.get(idx, 0) + 1 / (60 + rank)
    for rank, idx in enumerate(lexical, 1):
        fused[idx] = fused.get(idx, 0) + 1 / (60 + rank)
    return [docs[i] for i in sorted(fused, key=fused.get, reverse=True)[:top_k]]


@tool
def search_github_knowledge(query: str) -> str:
    """Search the locally indexed 20–25 GitHub repositories for UA, IDN, EAI, Unicode, DNS, URL and Internet infrastructure implementation details. Use this for conceptual or technical questions across the curated repository collection."""
    results = retrieve_github_knowledge(query)
    if not results:
        return (
            "GitHub knowledge index is empty. In the Streamlit sidebar, run "
            "'Build / refresh GitHub knowledge index' first."
        )
    passages = []
    for i, item in enumerate(results, 1):
        passages.append(
            f"SOURCE {i}\nREPOSITORY: {item['repository']}\n"
            f"FILE: {item['path']}\nURL: {item['source']}\n"
            f"PASSAGE: {item['text']}"
        )
    return "Retrieved relevant passages from the local GitHub repository index:\n\n" + "\n\n".join(passages)


def get_github_index_status() -> dict:
    if not INDEX_FILE.exists():
        return {"ready": False, "repositories": 0, "chunks": 0}
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        meta = data.get("metadata", {})
        return {
            "ready": True,
            "repositories": meta.get("indexed_repository_count", 0),
            "chunks": meta.get("chunk_count", 0),
        }
    except Exception:
        return {"ready": False, "repositories": 0, "chunks": 0}
