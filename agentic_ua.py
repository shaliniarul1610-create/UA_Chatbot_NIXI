
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

import requests
import streamlit as st

from pypdf import PdfReader
from rank_bm25 import BM25Okapi
from ddgs import DDGS

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_ollama import ChatOllama
from github_analyzer import analyze as analyze_github


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE = Path(__file__).parent

DOCS_DIR = BASE / "ua_documents"
INDEX_FILE = BASE / "ua_index.json"

OLLAMA_URL = os.getenv(
    "OLLAMA_URL",
    "http://192.168.208.1:11434"
)

CHAT_MODEL = os.getenv(
    "CHAT_MODEL",
    "llama3.2:3b"
)

EMBED_MODEL = os.getenv(
    "EMBED_MODEL",
    "all-minilm:latest"
)

VISION_MODEL = os.getenv(
    "VISION_MODEL",
    "moondream"
)

TOP_K = 5


# ============================================================
# 2. CHECK OLLAMA CONNECTION
# ============================================================

def check_ollama():
    try:
        response = requests.get(
            f"{OLLAMA_URL}/api/tags",
            timeout=5
        )

        response.raise_for_status()

        names = [
            model.get("name", "")
            for model in response.json().get("models", [])
        ]

        return (
            True,
            "Ollama is running. Models: "
            + (", ".join(names) or "none downloaded")
        )

    except Exception as e:
        return (
            False,
            f"Cannot connect to Ollama at {OLLAMA_URL}: {e}"
        )


# ============================================================
# 3. DOCUMENT EXTRACTION
# ============================================================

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

                        records.append(
                            (
                                f"{path.name}, page {page_no}",
                                text
                            )
                        )

            elif suffix in {".txt", ".md"}:

                text = path.read_text(
                    encoding="utf-8",
                    errors="replace"
                )

                if text.strip():

                    records.append(
                        (path.name, text)
                    )

        except Exception as e:

            st.warning(
                f"Skipped {path.name}: {e}"
            )

    return records


# ============================================================
# 4. TEXT CHUNKING
# ============================================================

def _chunks(text, size=180, overlap=30):

    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()

    step = size - overlap

    return [
        text[i:i + size]
        for i in range(0, len(text), step)
        if text[i:i + size].strip()
    ]


# ============================================================
# 5. OLLAMA EMBEDDINGS
# ============================================================

def _embed(text):

    try:

        response = requests.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={
                "model": EMBED_MODEL,
                "prompt": text
            },
            timeout=180
        )

        if not response.ok:

            raise RuntimeError(
                f"Ollama HTTP {response.status_code}: "
                f"{response.text[:1500]}. "
                f"Input length: {len(text)} characters."
            )

        vector = response.json().get("embedding")

        if not vector:

            raise RuntimeError(
                "Ollama returned an empty embedding."
            )

        return vector

    except requests.RequestException as e:

        raise RuntimeError(
            f"Ollama connection error: {e}"
        ) from e


# ============================================================
# 6. DOCUMENT INGESTION AND INDEXING
# ============================================================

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

            item["embedding"] = _embed(
                item["text"]
            )

            if i % 10 == 0:

                st.write(
                    f"Embedded {i}/{len(chunks)} chunks..."
                )

        except Exception as e:

            raise RuntimeError(
                f"Embedding failed at chunk {i}/{len(chunks)} "
                f"from {item['source']}. "
                f"Text length: {len(item['text'])}. "
                f"Error: {e}"
            ) from e

    INDEX_FILE.write_text(
        json.dumps(chunks),
        encoding="utf-8"
    )

    _load_index.clear()

    return len(chunks)


# ============================================================
# 7. LOAD INDEX
# ============================================================

@st.cache_resource
def _load_index():

    if not INDEX_FILE.exists():
        return []

    try:

        return json.loads(
            INDEX_FILE.read_text(
                encoding="utf-8"
            )
        )

    except Exception:

        return []


# ============================================================
# 8. TEXT PROCESSING
# ============================================================

def _tokens(text):

    return re.findall(
        r"[\w.-]+",
        text.lower()
    )


# ============================================================
# 9. COSINE SIMILARITY
# ============================================================

def _cosine(a, b):

    dot = sum(
        x * y
        for x, y in zip(a, b)
    )

    na = sum(
        x * x
        for x in a
    ) ** 0.5

    nb = sum(
        y * y
        for y in b
    ) ** 0.5

    return (
        dot / (na * nb)
        if na and nb
        else 0.0
    )


# ============================================================
# 10. TABLE OF CONTENTS DETECTION
# ============================================================

def _is_toc(text):

    lower = text.lower()

    return (
        "table of contents" in lower
        or re.search(r"\.{3,}", text) is not None
        or (
            "contents" in lower
            and len(text) < 180
        )
    )


# ============================================================
# 11. IMPROVED HYBRID RETRIEVAL
# ============================================================

def hybrid_retrieve(query, top_k=TOP_K):

    docs = _load_index()

    if not docs:

        return (
            [],
            "Knowledge base is empty. "
            "Add documents and build the index."
        )

    # STEP 1: SEMANTIC SEARCH

    qvec = _embed(query)

    semantic = sorted(
        range(len(docs)),
        key=lambda i: _cosine(
            qvec,
            docs[i]["embedding"]
        ),
        reverse=True
    )

    # STEP 2: BM25 KEYWORD SEARCH

    corpus = [
        _tokens(doc["text"])
        for doc in docs
    ]

    bm25 = BM25Okapi(corpus)

    lexical = bm25.get_scores(
        _tokens(query)
    )

    lexical_rank = sorted(
        range(len(docs)),
        key=lambda i: lexical[i],
        reverse=True
    )

    # STEP 3: RECIPROCAL RANK FUSION

    scores = {}

    for rank, idx in enumerate(semantic, 1):

        scores[idx] = (
            scores.get(idx, 0)
            + 1 / (60 + rank)
        )

    for rank, idx in enumerate(lexical_rank, 1):

        scores[idx] = (
            scores.get(idx, 0)
            + 1 / (60 + rank)
        )

    ranked = sorted(
        scores,
        key=scores.get,
        reverse=True
    )

    # STEP 4: REDUCE TABLE-OF-CONTENTS RESULTS

    useful = [
        idx
        for idx in ranked
        if not _is_toc(docs[idx]["text"])
    ]

    toc = [
        idx
        for idx in ranked
        if _is_toc(docs[idx]["text"])
    ]

    ordered = useful + toc

    # STEP 5: ADD NEIGHBORING CHUNK CONTEXT

    results = []

    for idx in ordered:

        if len(results) >= top_k:
            break

        current = docs[idx]

        source = current.get(
            "source",
            ""
        )

        context_parts = []

        for neighbor_idx in range(
            max(0, idx - 1),
            min(len(docs), idx + 2)
        ):

            neighbor = docs[neighbor_idx]

            if neighbor.get("source") == source:

                context_parts.append(
                    neighbor.get("text", "")
                )

        result = dict(current)

        result["matched_text"] = current.get(
            "text",
            ""
        )

        result["text"] = " ".join(
            context_parts
        )

        results.append(result)

    return (
        results,
        "Hybrid retrieval: semantic embeddings + BM25 + "
        "Reciprocal Rank Fusion + neighboring context."
    )


# ============================================================
# 12. LOCAL UA DOCUMENT SEARCH TOOL
# ============================================================

@tool
def search_ua_documents(query: str) -> str:

    """
    Search local Universal Acceptance documents
    for UA, EAI, IDN, DNS and related guidelines.
    """

    results, note = hybrid_retrieve(query)

    if not results:
        return note

    passages = []

    for i, doc in enumerate(results, 1):

        passages.append(
            f"RESULT {i}\n"
            f"SOURCE: {doc.get('source', 'Unknown')}\n"
            f"MATCHED PASSAGE: "
            f"{doc.get('matched_text', '')}\n"
            f"CONTEXT: {doc.get('text', '')}"
        )

    return (
        note
        + "\n\n"
        + "\n\n".join(passages)
    )


# ============================================================
# 13. WEB SEARCH TOOL
# ============================================================

@tool
def web_search(query: str) -> str:

    """
    Search the public web for recent information,
    announcements, policies and developments.
    """

    try:

        results = list(
            DDGS().text(
                query,
                max_results=6
            )
        )

        if not results:

            return "No web results were returned."

        return "\n\n".join(

            f"TITLE: {item.get('title', '')}\n"
            f"URL: {item.get('href', '')}\n"
            f"SNIPPET: {item.get('body', '')}"

            for item in results
        )

    except Exception as e:

        return (
            f"Web search failed: {e}. "
            "Check internet access and the ddgs package."
        )

# ============================================================
# GITHUB REPOSITORY ANALYSIS TOOL
# ============================================================

@tool
def github_repository_analyzer(repository: str) -> str:
    """
    Analyze a GitHub repository for Universal Acceptance
    compliance issues, code-level risks, and recommended fixes.

    Accepts a GitHub URL or owner/repository.
    """
    return analyze_github(repository)
# ============================================================
# 14. AGENTIC QUESTION ANSWERING
# ============================================================


def answer_question(question: str) -> str:

    ok, msg = check_ollama()

    if not ok:
        raise RuntimeError(msg)

    tools = [
        search_ua_documents,
        web_search,
        github_repository_analyzer
    ]

    llm = ChatOllama(
        model=CHAT_MODEL,
        base_url=OLLAMA_URL,
        temperature=0
    )

    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=(
            "You are an expert Universal Acceptance "
            "(UA) research assistant. "

            "For questions about UA, EAI, IDN, DNS, "
            "and uploaded reference documents, use "
            "search_ua_documents. "

            "For latest news, current developments, "
            "official announcements, and changing facts, "
            "use web_search. "

            "For requests involving GitHub repositories, "
            "repository URLs, source-code analysis, or "
            "Universal Acceptance code compliance, use "
            "github_repository_analyzer. "

            "Do not use GitHub analysis for ordinary "
            "UA knowledge questions. "

            "Explain identified compliance issues and "
            "provide actionable recommendations. "

            "Use both tools when the user asks to compare "
            "local guidance with current information. "

            "Answer in simple, clear and technically "
            "accurate language. "

            "Explain technical terms when necessary. "

            "Use the retrieved passages as evidence. "

            "Cite local document names and page numbers "
            "when available. "

            "Include web URLs when using web search. "

            "Do not invent facts, sources, citations, "
            "or search results. "

            "If the local documents do not contain "
            "the answer, clearly say so."
        )
    )

    result = agent.invoke({
        "messages": [
            {
                "role": "user",
                "content": question
            }
        ]
    })

    print("\n========== DEBUG: AGENT TOOL CALLS ==========")

    messages = result.get("messages", [])

    for msg in messages:
        print("\nMESSAGE TYPE:", getattr(msg, "type", "unknown"))
        print("CONTENT:", getattr(msg, "content", ""))

        tool_calls = getattr(msg, "tool_calls", [])

        if tool_calls:
            print("TOOL CALLS:", tool_calls)

        if getattr(msg, "type", "") == "tool":
            print("TOOL NAME:", getattr(msg, "name", "unknown"))

    for msg in reversed(messages):

        if (
            getattr(msg, "type", "") == "ai"
            and getattr(msg, "content", None)
        ):
            content = msg.content

            return (
                content
                if isinstance(content, str)
                else str(content)
            )
    return "I could not generate a response."


# ============================================================
# 15. IMAGE DESCRIPTION USING OLLAMA VISION
# ============================================================

def describe_image(
    image_bytes: bytes,
    prompt: str
) -> str:

    ok, msg = check_ollama()

    if not ok:
        raise RuntimeError(msg)

    encoded = base64.b64encode(
        image_bytes
    ).decode("utf-8")

    payload = {

        "model": VISION_MODEL,

        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [encoded]
            }
        ],

        "stream": False
    }

    response = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json=payload,
        timeout=240
    )

    if response.status_code == 404:

        raise RuntimeError(
            f"Vision model '{VISION_MODEL}' is not installed. "
            f"Run: ollama pull {VISION_MODEL}"
        )

    response.raise_for_status()

    return response.json().get(
        "message",
        {}
    ).get(
        "content",
        "No description returned."
    )
