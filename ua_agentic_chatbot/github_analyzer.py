from __future__ import annotations

import re
from urllib.parse import urlparse

import requests
from langchain.tools import tool

GITHUB_API = "https://api.github.com"
MAX_FILES = 35
MAX_FILE_BYTES = 180_000
SOURCE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm",
    ".java", ".php", ".cs", ".go", ".rb", ".json", ".xml"
}


def _parse_repo(value: str) -> tuple[str, str] | None:
    value = value.strip().rstrip("/")
    if value.startswith("https://") or value.startswith("http://"):
        parsed = urlparse(value)
        if parsed.hostname not in {"github.com", "www.github.com"}:
            return None
        parts = [p for p in parsed.path.split("/") if p]
    else:
        parts = [p for p in value.split("/") if p]

    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        return None
    return owner, repo


def _get_json(url: str):
    response = requests.get(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "UA-Readiness-Analyzer"
        },
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


@tool
def analyze_github_repository(repository: str) -> str:
    """
    Analyze a public GitHub repository for code-level Universal Acceptance
    readiness indicators, including Unicode, IDN, EAI and email/URL validation.
    This is a limited static scan, not a formal compliance certification.
    """
    parsed = _parse_repo(repository)
    if not parsed:
        return "Provide a public GitHub repository as owner/repository or a github.com URL."

    owner, repo = parsed
    base = f"{GITHUB_API}/repos/{owner}/{repo}"

    try:
        metadata = _get_json(base)
        branch = metadata.get("default_branch") or "main"
        tree = _get_json(f"{base}/git/trees/{branch}?recursive=1")
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        if status == 404:
            return "Repository not found, private, or inaccessible through the public GitHub API."
        if status == 403:
            return "GitHub API rate limit or access restriction. Try again later or configure a GitHub token."
        return f"GitHub API request failed (HTTP {status}): {exc}"
    except requests.RequestException as exc:
        return f"Could not reach GitHub: {exc}"

    entries = tree.get("tree", [])
    candidates = [
        item for item in entries
        if item.get("type") == "blob"
        and any(item.get("path", "").lower().endswith(ext) for ext in SOURCE_EXTENSIONS)
        and item.get("size", 0) <= MAX_FILE_BYTES
    ][:MAX_FILES]

    patterns = {
        "ASCII-only validation hints": re.compile(
            r"isascii|ascii_only|\\x00-\\x7f|\\u0000-\\u007f|A-Za-z0-9", re.I
        ),
        "Email validation": re.compile(r"email|e-mail|mailaddress", re.I),
        "URL/domain validation": re.compile(r"urlparse|is_url|hostname|domain|tld", re.I),
        "IDN/IDNA handling": re.compile(r"idna|punycode|uts.?46|internationalized", re.I),
        "Unicode/UTF-8 handling": re.compile(r"unicode|utf.?8|normalize|unicodedata", re.I),
        "Internationalized email support hints": re.compile(r"smtputf8|eai|internationalized.*email", re.I),
    }

    counts = {key: 0 for key in patterns}
    examples = {key: [] for key in patterns}
    scanned = 0
    fetch_errors = []

    for item in candidates:
        path = item.get("path", "")
        try:
            file_data = _get_json(f"{base}/contents/{path}")
            import base64
            content = base64.b64decode(file_data.get("content", "")).decode("utf-8", errors="replace")
            scanned += 1
            for label, pattern in patterns.items():
                matches = pattern.findall(content)
                if matches:
                    counts[label] += len(matches)
                    if len(examples[label]) < 3:
                        examples[label].append(path)
        except Exception as exc:
            fetch_errors.append(f"{path}: {exc}")

    lines = [
        f"Repository: {owner}/{repo}",
        f"Description: {metadata.get('description') or 'Not provided'}",
        f"Default branch: {branch}",
        f"Stars: {metadata.get('stargazers_count', 0)}",
        f"Primary language: {metadata.get('language') or 'Not identified'}",
        f"Files in repository tree: {len(entries)}",
        f"Candidate source files selected: {len(candidates)}",
        f"Source files successfully scanned: {scanned}",
        "",
        "Static UA-related indicators (keyword/pattern matches; not proof of support):",
    ]

    for label, count in counts.items():
        locations = ", ".join(examples[label]) if examples[label] else "No matching file found in scanned files"
        lines.append(f"- {label}: {count} match(es). Files: {locations}")

    if fetch_errors:
        lines.append(f"Files not scanned due to fetch errors: {len(fetch_errors)}")

    lines.extend([
        "",
        "Interpretation:",
        "- Matches indicate code areas worth reviewing; they do not establish correct implementation.",
        "- No match does not prove a feature is absent; the feature may be implemented indirectly or in unscanned files.",
        "- A complete UA assessment should test real user flows with non-ASCII domain names, long TLDs, Unicode email addresses and SMTPUTF8/EAI behavior.",
        "- This analyzer scans public repository files only and does not execute code."
    ])
    return "\n".join(lines)
