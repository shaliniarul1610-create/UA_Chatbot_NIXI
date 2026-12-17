"""
GitHub repository analyser for Universal Acceptance (UA) readiness.

Uses the GitHub MCP server (through github_mcp_client.py) to:
  1. list the repository files              -> get_repository_tree  (falls back to get_file_contents)
  2. find files that mention e-mail/domains -> search_code          (best effort, optional)
  3. download the most relevant source files-> get_file_contents
and then scans the code for patterns that break UA, for example:

  * e-mail regexes that only allow 2-3 letter TLDs (".com" yes, ".photography" no)
  * ASCII-only e-mail / domain character classes (reject IDNs and EAI addresses)
  * hard-coded TLD allow-lists
  * ASCII-only conversions of e-mails / host names
  * validators configured to refuse SMTPUTF8 / Unicode local parts
  * mail-sending code with no sign of SMTPUTF8 support

It is a heuristic static scan of the most relevant files, not a proof of (non-)compliance.

CLI test:   python github_analyzer.py owner/repo
            python github_analyzer.py https://github.com/owner/repo/tree/main
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from github_mcp_client import GitHubMCPError, MCPSession, open_session, run_async

MAX_FILES = int(os.getenv("GITHUB_ANALYZER_MAX_FILES", "40"))
MAX_FILE_BYTES = 200_000
CONCURRENCY = 6

# ----------------------------------------------------------------------------
# Parsing "which repo?" out of free text
# ----------------------------------------------------------------------------

GH_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?"
    r"(?:/(?:tree|blob)/([^/\s]+)(?:/([^\s]*))?)?(?=[\s,;)\]]|$)",
    re.I,
)
OWNER_REPO_RE = re.compile(r"(?<![\w/.:-])([A-Za-z0-9][\w-]{0,38})/([\w.-]{1,100})(?![\w/])")
_FALSE_PAIRS = {("and", "or"), ("input", "output"), ("yes", "no"), ("true", "false"), ("read", "write"), ("client", "server")}
_NOT_REPOS = {"orgs", "features", "settings", "marketplace", "sponsors", "topics", "about", "pricing"}


@dataclass
class RepoRef:
    owner: str
    repo: str
    ref: str | None = None
    subpath: str | None = None

    @property
    def full(self) -> str:
        return f"{self.owner}/{self.repo}"


def parse_repo(text: str) -> RepoRef | None:
    """Find a GitHub repository in free text: a github.com URL, or `owner/repo` next to the word github/repo."""
    bare = re.fullmatch(r"\s*([A-Za-z0-9][\w-]*)/([\w.-]+?)(?:\.git)?\s*", text or "")
    if bare:  # the whole input is just `owner/repo` (typical when an LLM calls the tool)
        return RepoRef(bare.group(1), bare.group(2))
    m = GH_URL_RE.search(text or "")
    if m and m.group(1).lower() not in _NOT_REPOS:
        repo = m.group(2).rstrip(".")
        return RepoRef(m.group(1), repo, m.group(3), (m.group(4) or "").strip("/") or None)
    if re.search(r"\b(github|git repo|repository|repo|source code|codebase|code)\b", text or "", re.I):
        for m in OWNER_REPO_RE.finditer(text):
            owner, repo = m.group(1), m.group(2).rstrip(".")
            if "." in owner or repo.lower().rsplit(".", 1)[-1] in {"py", "js", "md", "txt", "json", "html", "com"}:
                continue  # looks like a file name or a domain, not a repo
            if (owner.lower(), repo.lower()) in _FALSE_PAIRS or len(owner) < 2:
                continue  # "and/or", "input/output" ...
            return RepoRef(owner, repo)
    return None


# ----------------------------------------------------------------------------
# UA rules
# ----------------------------------------------------------------------------

@dataclass
class Rule:
    id: str
    severity: str            # high | medium | low
    title: str
    pattern: re.Pattern
    why: str
    fix: str
    context: re.Pattern | None = None   # line must ALSO match this
    unless: re.Pattern | None = None    # ...and must NOT match this


def _r(p: str, flags=0) -> re.Pattern:
    return re.compile(p, flags)


RULES: list[Rule] = [
    Rule("UA-TLD-LENGTH", "high", "E-mail/domain regex limits the TLD length",
         _r(r"\{\s*2\s*,\s*[2-6]\s*\}"),
         "TLDs can be up to 63 characters (.photography, .international, IDN TLDs); a 2-6 limit rejects real addresses.",
         "Allow 2-63 characters (`{2,63}`) or, better, use a standards-based validator.",
         context=_r(r"@|mail|domain|tld|hostname", re.I)),
    Rule("UA-TLD-LENGTH", "high", "E-mail/domain regex limits the TLD length",
         _r(r"\\\.\s*\[[^\]]*[a-zA-Z][^\]]*\]\s*\{\s*[2-4]\s*\}"),
         "A `\\.[a-z]{2,4}` style suffix rejects every TLD longer than 4 letters.",
         "Allow 2-63 characters (`{2,63}`) or use a standards-based validator."),
    Rule("UA-ASCII-LOCAL", "medium", "ASCII-only character class before '@'",
         _r(r"\[[^\]]*[aA]-[zZ][^\]]*\][+*]?(?:\{[\d,]*\})?\)?\s*@"),
         "Rejects Unicode local parts such as `अजय@example.com` (EAI, RFC 6531).",
         "Permit Unicode letters/digits in the local part (e.g. `\\p{L}\\p{N}` with the Unicode flag) or use an EAI-aware library."),
    Rule("UA-ASCII-DOMAIN", "high", "ASCII-only character class after '@'",
         _r(r"@\s*\(?(?:\?:)?\[[^\]]*[aA]-[zZ][^\]]*\]"),
         "Rejects internationalised domain names written in Unicode, e.g. `user@bücher.de`.",
         "Accept U-labels and convert with IDNA (punycode) before DNS/SMTP use."),
    Rule("UA-TLD-ALLOWLIST", "high", "Hard-coded list of TLDs",
         _r(r"(?:['\"]?\.?(?:com|net|org|edu|gov|info|biz|io|co)['\"]?\s*[|,]\s*){2,}['\"]?\.?(?:com|net|org|edu|gov|info|biz|io|co)\b", re.I),
         "Any TLD missing from the list (over 1,400 exist) is refused, including new gTLDs and IDN TLDs.",
         "Remove the allow-list; check against the IANA root zone / Public Suffix List only if you really need to."),
    Rule("UA-ASCII-ENCODE", "medium", "Host/e-mail forced into ASCII",
         _r(r"\[\^?\\x00-\\x7[fF]\]|\\p\{ASCII\}"),
         "Raises or strips characters when the value contains a Unicode domain or e-mail address.",
         "Use IDNA/punycode for domains (`idna` / `toASCII`) and UTF-8 for the rest.",
         context=_r(r"mail|domain|host|url|username", re.I)),
    Rule("UA-ASCII-ENCODE", "medium", "Host/e-mail forced into ASCII",
         _r(r"\.isascii\(\)|\.encode\(\s*['\"]ascii['\"]"),
         "Raises or strips characters when the value contains a Unicode domain or e-mail address.",
         "Use IDNA/punycode for domains and UTF-8 for the rest.",
         context=_r(r"mail|domain|host|url|username", re.I)),
    Rule("UA-VALIDATOR-OPTION", "high", "Validator configured to refuse Unicode addresses",
         _r(r"allow_smtputf8\s*=\s*False|allow_utf8_local_part\s*:\s*false|allow_idn\s*[=:]\s*(?:False|false)"),
         "The library supports EAI/IDN but it has been switched off.",
         "Enable SMTPUTF8 / UTF-8 local parts / IDN support."),
    Rule("UA-PHP-FILTER", "medium", "PHP FILTER_VALIDATE_EMAIL without the Unicode flag",
         _r(r"FILTER_VALIDATE_EMAIL"),
         "By default PHP rejects non-ASCII local parts.",
         "Pass `FILTER_FLAG_EMAIL_UNICODE` and convert the domain with `idn_to_ascii` where needed.",
         unless=_r(r"FILTER_FLAG_EMAIL_UNICODE")),
    Rule("UA-SHORT-EMAIL-FIELD", "low", "Very short e-mail field length",
         _r(r"e?mail\w*[^\n]{0,40}(?:varchar|char|max_?length|length)\W{0,3}(?:=|:|\()?\s*(?:10|15|20|25|30|32|40|45|50)\b", re.I),
         "Unicode and long-TLD addresses need more room; addresses can be 254 characters.",
         "Allow at least 254 characters (and check the byte length for UTF-8)."),
]

POSITIVE_SIGNS: list[tuple[str, re.Pattern]] = [
    ("IDN / punycode handling", _r(r"\bidna\b|punycode|toASCII\(|domainToASCII|domainToUnicode|IDN\.toASCII|idna\.ToASCII|idn_to_ascii|IdnMapping", re.I)),
    ("SMTPUTF8 / EAI support", _r(r"smtputf8|smtp_utf8|allow_smtputf8\s*=\s*True|FILTER_FLAG_EMAIL_UNICODE|utf8_local_part\s*:\s*true", re.I)),
    ("Unicode-aware regular expressions", _r(r"\\p\{L|\\p\{Alnum|UNICODE_CHARACTER_CLASS")),
    ("`email_validator` library (EAI-capable by default)", _r(r"email_validator|validate_email\(")),
]

MAIL_LIB_RE = _r(r"\bsmtplib\b|nodemailer|javax\.mail|jakarta\.mail|PHPMailer|net/smtp|ActionMailer|django\.core\.mail|System\.Net\.Mail|MailKit|sendgrid|mailgun", re.I)
SMTPUTF8_RE = _r(r"smtputf8|smtp_utf8", re.I)

SOURCE_EXTS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".go", ".php", ".rb",
    ".cs", ".html", ".htm", ".vue", ".svelte", ".swift", ".rs", ".scala", ".erb", ".twig", ".j2", ".jinja", ".sql",
}
SKIP_PARTS = ("node_modules/", "vendor/", "dist/", "build/", "third_party/", "site-packages/", ".min.", "/.git/",
              "package-lock", "migrations/", "locale/", "i18n/")
PRIORITY_WORDS = ("email", "mail", "valid", "regex", "form", "signup", "register", "user", "account", "auth",
                  "login", "contact", "domain", "url", "host", "input", "util", "helper", "check", "parse",
                  "sanitize", "schema", "model", "field", "subscribe", "newsletter")


# ----------------------------------------------------------------------------
# Scanning
# ----------------------------------------------------------------------------

@dataclass
class Finding:
    rule: Rule
    path: str
    line: int
    snippet: str


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    positives: dict[str, str] = field(default_factory=dict)   # label -> first "path:line"
    mail_lib_files: list[str] = field(default_factory=list)
    smtputf8_seen: bool = False


def scan_text(path: str, text: str, result: ScanResult) -> None:
    seen: set[tuple[str, int]] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw[:1000]
        for rule in RULES:
            if (rule.id, lineno) in seen:
                continue
            if not rule.pattern.search(line):
                continue
            if rule.context and not rule.context.search(line):
                continue
            if rule.unless and rule.unless.search(line):
                continue
            seen.add((rule.id, lineno))
            result.findings.append(Finding(rule, path, lineno, line.strip()[:160]))
        for label, pat in POSITIVE_SIGNS:
            if label not in result.positives and pat.search(line):
                result.positives[label] = f"{path}:{lineno}"
    if MAIL_LIB_RE.search(text):
        result.mail_lib_files.append(path)
    if SMTPUTF8_RE.search(text):
        result.smtputf8_seen = True


def _is_candidate(path: str, size: int | None) -> bool:
    low = path.lower()
    if PurePosixPath(low).suffix not in SOURCE_EXTS:
        return False
    if any(part in low or low.startswith(part) for part in SKIP_PARTS):
        return False
    return size is None or size <= MAX_FILE_BYTES


def _priority(path: str, boosted: set[str]) -> int:
    low = path.lower()
    score = sum(2 for w in PRIORITY_WORDS if w in low)
    if path in boosted:
        score += 6
    if re.search(r"(^|/)(tests?|__tests__|spec|specs|fixtures?|mocks?|examples?|docs?)(/|$)", low):
        score -= 4
    score -= low.count("/") // 2
    return score


def _collect_paths(obj, out: list[str]) -> None:
    if isinstance(obj, dict):
        p = obj.get("path")
        if isinstance(p, str):
            out.append(p)
        for v in obj.values():
            _collect_paths(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_paths(v, out)


# ----------------------------------------------------------------------------
# MCP-driven repository access
# ----------------------------------------------------------------------------

async def _list_files(s: MCPSession, repo: RepoRef) -> tuple[list[tuple[str, int | None]], bool, str]:
    """Return ([(path, size)], truncated, method_used)."""
    if "get_repository_tree" in s.tool_names:
        data = await s.call_json(
            "get_repository_tree", owner=repo.owner, repo=repo.repo, recursive=True,
            tree_sha=repo.ref, path_filter=repo.subpath,
        )
        entries = data.get("tree", []) if isinstance(data, dict) else []
        files = [(e["path"], e.get("size")) for e in entries if e.get("type") in ("blob", "file") and "path" in e]
        return files, bool(isinstance(data, dict) and data.get("truncated")), "get_repository_tree"

    # Fallback: walk directories with get_file_contents (limited)
    files: list[tuple[str, int | None]] = []
    queue = [(repo.subpath or "", 0)]
    calls = 0
    while queue and calls < 80:
        directory, depth = queue.pop(0)
        calls += 1
        ref = f"refs/heads/{repo.ref}" if repo.ref else None
        data = await s.call_json("get_file_contents", owner=repo.owner, repo=repo.repo,
                                 path=directory or "/", ref=ref)
        if not isinstance(data, list):
            continue
        for e in data:
            p, kind = e.get("path", ""), e.get("type")
            if kind == "dir" and depth < 4 and not any(x in (p + "/").lower() for x in SKIP_PARTS):
                queue.append((p, depth + 1))
            elif kind == "file":
                files.append((p, e.get("size")))
    return files, bool(queue), "get_file_contents (directory walk)"


async def _boost_with_search(s: MCPSession, repo: RepoRef) -> set[str]:
    """Ask GitHub code search which files talk about e-mail / domains. Best effort only."""
    if "search_code" not in s.tool_names:
        return set()
    boosted: list[str] = []
    for q in (f"repo:{repo.full} email", f"repo:{repo.full} domain"):
        try:
            out = await s.call("search_code", query=q, perPage=30)
            if out.is_error:
                continue
            _collect_paths(json.loads(out.text), boosted)
        except Exception:  # noqa: BLE001  (search is optional; indexing may lag or be rate-limited)
            continue
    return set(boosted)


async def _read_file(s: MCPSession, repo: RepoRef, path: str, sem: asyncio.Semaphore) -> tuple[str, str | None]:
    async with sem:
        try:
            ref = f"refs/heads/{repo.ref}" if repo.ref else None
            out = await s.call("get_file_contents", owner=repo.owner, repo=repo.repo, path=path, ref=ref)
            if out.is_error or not out.resources:
                return path, None
            return path, out.resources[0]
        except Exception:  # noqa: BLE001
            return path, None


async def _analyze_async(repo: RepoRef) -> str:
    async with open_session() as s:
        try:
            files, truncated, method = await _list_files(s, repo)
        except GitHubMCPError as e:
            return (f"## GitHub analysis: `{repo.full}`\n\n❌ Could not read the repository: {e}\n\n"
                    "Check the owner/name, that the token can see the repository, and that it has not expired.")

        candidates = [(p, sz) for p, sz in files if _is_candidate(p, sz)]
        boosted = await _boost_with_search(s, repo)
        candidates.sort(key=lambda it: _priority(it[0], boosted), reverse=True)
        chosen = [p for p, _ in candidates[:MAX_FILES]]

        sem = asyncio.Semaphore(CONCURRENCY)
        contents = await asyncio.gather(*[_read_file(s, repo, p, sem) for p in chosen])

    result = ScanResult()
    scanned = unreadable = 0
    for path, text in contents:
        if text is None:
            unreadable += 1
            continue
        scanned += 1
        scan_text(path, text, result)

    return _format_report(repo, len(files), len(candidates), scanned, unreadable, truncated, method,
                          bool(boosted), result)


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------

_SEV_ICON = {"high": "🔴", "medium": "🟠", "low": "🟡"}
_SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def _format_report(repo: RepoRef, total_files: int, n_candidates: int, scanned: int, unreadable: int,
                   truncated: bool, method: str, used_search: bool, res: ScanResult) -> str:
    ref = repo.ref or "HEAD"
    url = f"https://github.com/{repo.full}"

    def link(path: str, line: int | None = None) -> str:
        suffix = f"#L{line}" if line else ""
        label = f"{path}:{line}" if line else path
        return f"[`{label}`]({url}/blob/{ref}/{path}{suffix})"

    by_rule: dict[str, list[Finding]] = {}
    for f in res.findings:
        by_rule.setdefault(f.rule.id, []).append(f)

    # repo-level finding: mail sending without any SMTPUTF8 sign
    mail_note = None
    if res.mail_lib_files and not res.smtputf8_seen:
        mail_note = ("🟡 **Outgoing mail code found, no sign of SMTPUTF8 support** – "
                     f"e.g. {link(res.mail_lib_files[0])}. Sending to Unicode addresses (EAI) needs SMTPUTF8; "
                     "verify your mail library and SMTP provider support it.")

    highs = sum(1 for f in res.findings if f.rule.severity == "high")
    mediums = sum(1 for f in res.findings if f.rule.severity == "medium")
    lows = sum(1 for f in res.findings if f.rule.severity == "low") + (1 if mail_note else 0)

    if highs:
        verdict = f"❌ **UA problems found** – {highs} high, {mediums} medium, {lows} low"
    elif mediums or lows:
        verdict = f"⚠️ **Some UA risks** – {mediums} medium, {lows} low"
    elif scanned == 0:
        verdict = "ℹ️ **No source files could be scanned**"
    else:
        verdict = "✅ **No UA problems detected** in the scanned files"

    lines = [f"## Universal Acceptance analysis of GitHub repo [`{repo.full}`]({url})", "", verdict, ""]
    scope = f"Scanned **{scanned}** source file(s) of {n_candidates} candidate(s) ({total_files} files in the repository"
    scope += (f", under `{repo.subpath}`" if repo.subpath else "") + ")."
    lines.append(scope)
    lines.append(f"Data came from the GitHub MCP server: `{method}`, `get_file_contents`"
                 + (", `search_code`." if used_search else "."))
    if truncated:
        lines.append("⚠️ The repository listing was truncated by GitHub, so some files were not considered.")
    if unreadable:
        lines.append(f"ℹ️ {unreadable} file(s) could not be read (binary, too large or access denied).")
    lines.append("")

    if by_rule or mail_note:
        lines.append("### Findings")
        ordered = sorted(by_rule.values(), key=lambda fs: (_SEV_ORDER[fs[0].rule.severity], -len(fs)))
        for fs in ordered:
            r = fs[0].rule
            lines.append(f"{_SEV_ICON[r.severity]} **{r.title}** (`{r.id}`, {len(fs)} occurrence(s))")
            lines.append(f"   - *Why it matters:* {r.why}")
            lines.append(f"   - *Fix:* {r.fix}")
            for f in fs[:4]:
                lines.append(f"   - {link(f.path, f.line)}  `{f.snippet}`")
            if len(fs) > 4:
                lines.append(f"   - …and {len(fs) - 4} more")
        if mail_note:
            lines.append(mail_note)
        lines.append("")

    if res.positives:
        lines.append("### Good signs")
        for label, where in res.positives.items():
            path, _, ln = where.rpartition(":")
            lines.append(f"- ✅ {label} – {link(path, int(ln))}")
        lines.append("")

    fixes = []
    for fs in sorted(by_rule.values(), key=lambda fs: _SEV_ORDER[fs[0].rule.severity]):
        if fs[0].rule.fix not in fixes:
            fixes.append(fs[0].rule.fix)
    if fixes:
        lines.append("### Recommended next steps")
        lines += [f"{i}. {fx}" for i, fx in enumerate(fixes, 1)]
        lines.append("")

    lines.append("_Heuristic scan of the most relevant source files (prioritising e-mail, form, "
                 "validation and URL code; tests, vendored and minified code are skipped). "
                 "Review each finding before changing code._")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Public entry point
# ----------------------------------------------------------------------------

def analyze(text: str) -> str:
    """Analyse the GitHub repository mentioned in `text` (URL or owner/repo) and return Markdown."""
    repo = parse_repo(text)
    if repo is None:
        return ("I could not find a GitHub repository in your message. Send a link such as "
                "`https://github.com/owner/repo` or write `owner/repo`.")
    try:
        return run_async(lambda: _analyze_async(repo))
    except GitHubMCPError as e:
        return f"## GitHub analysis: `{repo.full}`\n\n❌ {e}"
    except Exception as e:  # noqa: BLE001
        return f"## GitHub analysis: `{repo.full}`\n\n❌ Unexpected error: {type(e).__name__}: {e}"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python github_analyzer.py <github-url | owner/repo>")
        sys.exit(1)
    print(analyze("github " + " ".join(sys.argv[1:])))
