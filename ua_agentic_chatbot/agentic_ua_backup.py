from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Annotated

import requests
import streamlit as st
from pypdf import PdfReader
from rank_bm25 import BM25Okapi
from ddgs import DDGS

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_ollama import ChatOllama

BASE = Path(__file__).parent
DOCS_DIR = BASE / "ua_documents"
INDEX_FILE = BASE / "ua_index.json"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "llama3.2:1b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "all-minilm:latest")
VISION_MODEL = os.getenv("VISION_MODEL", "moondream")
TOP_K = 5

def check_ollama():
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", [])]
        return True, "Ollama is running. Models: " + (", ".join(names) or "none downloaded")
    except Exception as e:
        return False, f"Cannot connect to Ollama at {OLLAMA_URL}: {e}"

def _extract_docs():
    records = []
    DOCS_DIR.mkdir(exist_ok=True)
    for path in DOCS_DIR.iterdir():
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                reader = PdfReader(str(path))
                for page_no, page in enumerate(reader.pages, 1):
                    text = page.extract_text() or ""
                    if text.strip():
                        records.append((f"{path.name}, page {page_no}", text))
            elif suffix in {".txt", ".md"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                if text.strip():
                    records.append((path.name, text))
        except Exception as e:
            st.warning(f"Skipped {path.name}: {e}")
    return records



def _chunks(text, size=180, overlap=30):
    text = re.sub(r"\s+", " ", text).strip()
    step = size - overlap
    return [
        text[i:i+size]
        for i in range(0, len(text), step)
        if text[i:i+size].strip()
    ]




def _embed(text):
    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={
                "model": EMBED_MODEL,
                "prompt": text
            },
            timeout=180,
        )

        if not r.ok:
            raise RuntimeError(
                f"Ollama HTTP {r.status_code}: {r.text[:1500]}. "
                f"Input length: {len(text)} characters."
            )

        vec = r.json().get("embedding")

        if not vec:
            raise RuntimeError("Ollama returned an empty embedding.")

        return vec

    except requests.RequestException as e:
        raise RuntimeError(f"Ollama connection error: {e}") from e



def ingest_documents():
    records = _extract_docs()
    chunks = []

    for source, text in records:
        for part in _chunks(text):
            chunks.append({
                "source": source,
                "text": part
            })

    if not chunks:
        raise RuntimeError(
            f"No readable PDF, TXT or MD files found in {DOCS_DIR}"
        )

    for i, item in enumerate(chunks, 1):
        try:
            item["embedding"] = _embed(item["text"])

            if i % 10 == 0:
                st.write(f"Embedded {i}/{len(chunks)} chunks...")

        except Exception as e:
            raise RuntimeError(
                f"Embedding failed at chunk {i}/{len(chunks)} "
                f"from {item['source']}. "
                f"Text length: {len(item['text'])}. Error: {e}"
            ) from e

    INDEX_FILE.write_text(
        json.dumps(chunks),
        encoding="utf-8"
    )

    _load_index.clear()

    return len(chunks)


@st.cache_resource
def _load_index():
    if not INDEX_FILE.exists():
        return []
    try:
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

def _tokens(text):
    return re.findall(r"[\w.-]+", text.lower())

def _cosine(a, b):
    dot = sum(x*y for x, y in zip(a, b))
    na = sum(x*x for x in a) ** 0.5
    nb = sum(y*y for y in b) ** 0.5
    return dot / (na*nb) if na and nb else 0.0

def hybrid_retrieve(query, top_k=TOP_K):
    docs = _load_index()
    if not docs:
        return [], "Knowledge base is empty. Add documents and build the index."
    # Semantic ranking
    qvec = _embed(query)
    semantic = sorted(
        range(len(docs)),
        key=lambda i: _cosine(qvec, docs[i]["embedding"]),
        reverse=True
    )
    # BM25 keyword ranking
    corpus = [_tokens(d["text"]) for d in docs]
    bm25 = BM25Okapi(corpus)
    lexical = bm25.get_scores(_tokens(query))
    lexical_rank = sorted(range(len(docs)), key=lambda i: lexical[i], reverse=True)
    # Reciprocal Rank Fusion combines rankings
    scores = {}
    for rank, idx in enumerate(semantic, 1):
        scores[idx] = scores.get(idx, 0) + 1/(60+rank)
    for rank, idx in enumerate(lexical_rank, 1):
        scores[idx] = scores.get(idx, 0) + 1/(60+rank)
    chosen = sorted(scores, key=scores.get, reverse=True)[:top_k]
    return [docs[i] for i in chosen], "Hybrid retrieval: semantic embeddings + BM25 + Reciprocal Rank Fusion."

@tool
def search_ua_documents(query: str) -> str:
    """Search the local Universal Acceptance document collection. Use for UA guidelines, EAI, IDN, DNS and uploaded reference documents."""
    results, note = hybrid_retrieve(query)
    if not results:
        return note
    return note + "\n\n" + "\n\n".join(
        f"SOURCE: {d['source']}\nPASSAGE: {d['text']}" for d in results
    )

@tool
def web_search(query: str) -> str:
    """Search the public web for recent/current information, announcements, policies or developments."""
    try:
        results = list(DDGS().text(query, max_results=6))
        if not results:
            return "No web results were returned."
        return "\n\n".join(
            f"TITLE: {x.get('title','')}\nURL: {x.get('href','')}\nSNIPPET: {x.get('body','')}"
            for x in results
        )
    except Exception as e:
        return f"Web search failed: {e}. Check internet access and the ddgs package."

def answer_question(question: str) -> str:
    ok, msg = check_ollama()
    if not ok:
        raise RuntimeError(msg)
    tools = [search_ua_documents, web_search]
    llm = ChatOllama(model=CHAT_MODEL, base_url=OLLAMA_URL, temperature=0)
    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=(
            "You are the Router and research agent for a Universal Acceptance (UA) assistant. "
            "Choose search_ua_documents for questions answerable from the local UA knowledge base. "
            "Choose web_search for latest/current news, recent developments, current official announcements, "
            "or facts likely to have changed. Use BOTH tools when the user asks to compare local UA guidance "
            "with current external information. Do not claim to have searched if you did not call a tool. "
            "Answer clearly and cite local source labels and web URLs returned by tools. "
            "If local documents do not contain the answer, say so. Never invent sources."
        ),
    )
    result = agent.invoke({"messages": [{"role": "user", "content": question}]})
    messages = result.get("messages", [])
    for msg in reversed(messages):
        if getattr(msg, "type", "") == "ai" and getattr(msg, "content", None):
            return msg.content if isinstance(msg.content, str) else str(msg.content)
    return "I could not generate a response."

def describe_image(image_bytes: bytes, prompt: str) -> str:
    ok, msg = check_ollama()
    if not ok:
        raise RuntimeError(msg)
    encoded = base64.b64encode(image_bytes).decode("utf-8")
    payload = {
        "model": VISION_MODEL,
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [encoded]
        }],
        "stream": False
    }
    r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=240)
    if r.status_code == 404:
        raise RuntimeError(
            f"Vision model '{VISION_MODEL}' is not installed. Run: ollama pull {VISION_MODEL}"
        )
    r.raise_for_status()
    return r.json().get("message", {}).get("content", "No description returned.")
