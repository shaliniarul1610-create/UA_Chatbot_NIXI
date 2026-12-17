"""
URL / domain / email analyser focused on Universal Acceptance (UA) readiness.

Pure Python (no LangChain, no Streamlit) so it can be tested on its own:

    python url_analyzer.py https://www.example.com
    python url_analyzer.py "https://bücher.example"
    python url_analyzer.py "अजय@डाटामेल.भारत"

What it checks
--------------
1. Syntax      - scheme, host, port; IDNA validity; label/total length limits
2. Domain      - IDN (U-label / A-label), TLD length, IDN TLD, mixed scripts,
                 whether the TLD exists in the IANA root zone (best effort)
3. DNS         - does the A-label form resolve?
4. HTTP / TLS  - reachable, redirect chain, HTTPS certificate accepted
5. Page        - charset, <html lang>, <input type=email> rules, mailto links,
                 e-mail addresses in the text, inline JS that restricts TLD length
6. E-mail      - ASCII vs EAI (RFC 6531) addresses, IDN domains, legacy-validator test
"""

from __future__ import annotations

import re
import socket
import sys
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import idna
import requests
from bs4 import BeautifulSoup

USER_AGENT = "UA-Analyzer/1.0 (Universal Acceptance readiness check)"
MAX_BYTES = 1_500_000
HTTP_TIMEOUT = 12
IANA_TLD_URL = "https://data.iana.org/TLD/tlds-alpha-by-domain.txt"

# Status markers used in the report
OK, WARN, FAIL, INFO = "✅", "⚠️", "❌", "ℹ️"

_FILE_EXTS = {
    "py", "js", "ts", "json", "txt", "md", "pdf", "html", "htm", "css", "csv",
    "png", "jpg", "jpeg", "gif", "zip", "xml", "yml", "yaml", "exe", "doc",
    "docx", "xls", "xlsx", "ppt", "pptx", "log", "ini", "cfg", "toml", "sh",
}

URL_RE = re.compile(r"""https?://[^\s<>"'`]+""", re.I)
EMAIL_RE = re.compile(r"[^\s@<>\"'(),;:]+@[^\s@<>\"'(),;:/]+\.[^\s@<>\"'(),;:/]+")
BARE_DOMAIN_RE = re.compile(
    r"(?<![@\w/.-])([^\s/@:<>\"'(),;]+\.(?:xn--[a-z0-9-]+|[^\W\d_]{2,63}))(?![\w@])",
    re.I,
)

# Typical "legacy" validator: ASCII only and TLD of 2-3 letters
LEGACY_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,3}$")


# ----------------------------------------------------------------------------
# Result container
# ----------------------------------------------------------------------------

@dataclass
class Check:
    status: str
    title: str
    detail: str = ""


@dataclass
class Report:
    target: str
    sections: dict[str, list[Check]] = field(default_factory=dict)
    recommendations: list[str] = field(default_factory=list)

    def add(self, section: str, status: str, title: str, detail: str = ""):
        self.sections.setdefault(section, []).append(Check(status, title, detail))

    def recommend(self, text: str):
        if text not in self.recommendations:
            self.recommendations.append(text)

    def count(self, status: str) -> int:
        return sum(1 for items in self.sections.values() for c in items if c.status == status)

    def to_markdown(self) -> str:
        fails, warns = self.count(FAIL), self.count(WARN)
        if fails:
            verdict = f"{FAIL} **Needs attention** – {fails} problem(s), {warns} warning(s)"
        elif warns:
            verdict = f"{WARN} **Mostly UA-ready** – {warns} warning(s) to review"
        else:
            verdict = f"{OK} **No UA issues detected** by these automated checks"

        lines = [f"## Universal Acceptance analysis: `{self.target}`", "", verdict, ""]
        for section, checks in self.sections.items():
            lines.append(f"### {section}")
            for c in checks:
                detail = f" – {c.detail}" if c.detail else ""
                lines.append(f"- {c.status} **{c.title}**{detail}")
            lines.append("")
        if self.recommendations:
            lines.append("### Recommendations")
            lines += [f"{i}. {r}" for i, r in enumerate(self.recommendations, 1)]
            lines.append("")
        lines.append(
            "_Automated heuristics only: external JavaScript, server-side validation and "
            "mail servers (SMTPUTF8) are not inspected._"
        )
        return "\n".join(lines)


# ----------------------------------------------------------------------------
# Input extraction helpers (also used by the chatbot router)
# ----------------------------------------------------------------------------

def _strip_trailing(s: str) -> str:
    return s.rstrip(".,;:!?)]}>'\"")


def extract_url(text: str) -> str | None:
    m = URL_RE.search(text or "")
    return _strip_trailing(m.group(0)) if m else None


def extract_email(text: str) -> str | None:
    m = EMAIL_RE.search(text or "")
    return _strip_trailing(m.group(0)) if m else None


def extract_domain(text: str) -> str | None:
    for m in BARE_DOMAIN_RE.finditer(text or ""):
        cand = _strip_trailing(m.group(1))
        if cand.rsplit(".", 1)[-1].lower() in _FILE_EXTS:
            continue
        return cand
    return None


def extract_target(text: str) -> str | None:
    """Return the first URL, e-mail address or bare domain found in free text."""
    return extract_url(text) or extract_email(text) or extract_domain(text)


# ----------------------------------------------------------------------------
# Domain helpers
# ----------------------------------------------------------------------------

def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def to_alabel(host: str) -> tuple[str | None, str | None]:
    """Convert a host to its ASCII (punycode) form. Returns (ascii_host, error)."""
    host = host.strip().rstrip(".")
    if not host:
        return None, "empty host name"
    try:
        if _is_ascii(host):
            ascii_host = host.lower()
            for label in ascii_host.split("."):
                if label.startswith("xn--"):
                    idna.decode(label)  # validates punycode
            return ascii_host, None
        return idna.encode(host, uts46=True).decode("ascii"), None
    except (idna.IDNAError, UnicodeError) as e:
        return None, str(e)


def to_ulabel(host_ascii: str) -> str:
    try:
        return idna.decode(host_ascii)
    except (idna.IDNAError, UnicodeError):
        return host_ascii


def _scripts(label: str) -> set[str]:
    found = set()
    for ch in label:
        if ch.isdigit() or ch in "-_":
            continue
        try:
            found.add(unicodedata.name(ch).split()[0])
        except ValueError:
            found.add("UNKNOWN")
    return found


_iana_cache: set[str] | None = None


def _iana_tlds() -> set[str] | None:
    global _iana_cache
    if _iana_cache is not None:
        return _iana_cache
    try:
        r = requests.get(IANA_TLD_URL, timeout=6, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        _iana_cache = {
            ln.strip().lower() for ln in r.text.splitlines() if ln.strip() and not ln.startswith("#")
        }
    except Exception:
        _iana_cache = None
    return _iana_cache


def analyze_domain(rep: Report, host: str, section: str = "Domain & IDN") -> str | None:
    """Add domain checks to the report. Returns the ASCII host (or None if invalid)."""
    ascii_host, err = to_alabel(host)
    if err or not ascii_host:
        rep.add(section, FAIL, "Invalid internationalised domain name (IDNA)", err or "")
        rep.recommend("Fix the host name so it is a valid IDNA 2008 name before testing again.")
        return None

    uni = to_ulabel(ascii_host)
    labels = ascii_host.split(".")
    tld = labels[-1]
    is_idn = any(l.startswith("xn--") for l in labels) or not _is_ascii(host)

    if is_idn:
        rep.add(section, INFO, "Internationalised domain name (IDN)",
                f"Unicode form `{uni}`  →  ASCII/punycode form `{ascii_host}`")
    else:
        rep.add(section, INFO, "ASCII-only domain", f"`{ascii_host}`")

    if len(ascii_host) > 253 or any(len(l) > 63 for l in labels):
        rep.add(section, FAIL, "Length limit exceeded", "labels must be ≤ 63 and the full name ≤ 253 characters")
    else:
        rep.add(section, OK, "Label and total length are within DNS limits")

    if tld.startswith("xn--"):
        rep.add(section, WARN, f"IDN TLD `.{to_ulabel(tld)}` ({tld})",
                "IDN TLDs are still rejected by many validators and mail systems")
        rep.recommend("Test sign-up, login and e-mail flows with an IDN-TLD address; many libraries still reject them.")
    elif len(tld) > 3:
        rep.add(section, WARN, f"Long TLD `.{tld}` ({len(tld)} letters)",
                "older validators assume TLDs have 2-3 (or at most 4) characters")
        rep.recommend("Make sure every e-mail/URL validator accepts TLDs longer than 3 characters (up to 63).")
    else:
        rep.add(section, OK, f"TLD `.{tld}` is short and widely supported")

    mixed = [(l, s) for l in labels for s in [_scripts(to_ulabel(l))] if len(s) > 1]
    if mixed:
        rep.add(section, WARN, "Mixed scripts inside one label",
                "; ".join(f"`{to_ulabel(l)}` uses {', '.join(sorted(s))}" for l, s in mixed)
                + " – a possible homograph/spoofing risk")
        rep.recommend("Review mixed-script labels; registries usually restrict them for security.")

    tlds = _iana_tlds()
    if tlds is None:
        rep.add(section, INFO, "IANA root-zone check skipped", "could not download the IANA TLD list")
    elif tld in tlds:
        rep.add(section, OK, f"`.{tld}` exists in the IANA root zone")
    else:
        rep.add(section, FAIL, f"`.{tld}` was not found in the IANA root zone",
                "the TLD may be mistyped, private, or not delegated")
    return ascii_host


# ----------------------------------------------------------------------------
# E-mail analysis
# ----------------------------------------------------------------------------

def analyze_email_address(rep: Report, addr: str, section: str = "E-mail address") -> None:
    if "@" not in addr:
        rep.add(section, FAIL, "Not an e-mail address", f"`{addr}`")
        return
    local, _, domain = addr.rpartition("@")
    eai = not _is_ascii(local)
    rep.add(section, INFO, "Address", f"local part `{local}`, domain `{domain}`")

    if eai:
        rep.add(section, WARN, "Non-ASCII local part (EAI / RFC 6531)",
                "needs SMTPUTF8 on every mail server on the path, and a validator that allows Unicode")
        rep.recommend("Use SMTPUTF8-capable mail servers/libraries and a Unicode-aware e-mail validator (EAI).")
    else:
        rep.add(section, OK, "ASCII local part")

    if len(local.encode("utf-8")) > 64:
        rep.add(section, FAIL, "Local part is longer than 64 octets")
    if len(addr.encode("utf-8")) > 254:
        rep.add(section, FAIL, "Address is longer than 254 octets")

    analyze_domain(rep, domain, section="E-mail domain")

    if LEGACY_EMAIL_RE.match(addr):
        rep.add(section, OK, "Passes a typical legacy validator (ASCII, TLD ≤ 3 letters)")
    else:
        rep.add(section, WARN, "Would be REJECTED by a typical legacy validator",
                r"pattern `^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,3}$`")
        rep.recommend("Replace regex-based e-mail validation with a standards-based, Unicode-aware validator.")


# ----------------------------------------------------------------------------
# DNS / HTTP
# ----------------------------------------------------------------------------

def _resolve(rep: Report, ascii_host: str, port: int | None, section="DNS"):
    try:
        infos = socket.getaddrinfo(ascii_host, port or 443, type=socket.SOCK_STREAM)
        ips = sorted({i[4][0] for i in infos})
        rep.add(section, OK, "Resolves in DNS", ", ".join(ips[:6]))
        return True
    except socket.gaierror as e:
        rep.add(section, FAIL, "Does not resolve in DNS", f"`{ascii_host}`: {e}")
        return False


def _fetch(rep: Report, url: str, section="HTTP & TLS"):
    try:
        resp = requests.get(
            url, timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT},
            allow_redirects=True, stream=True,
        )
        body = b""
        for chunk in resp.iter_content(16384):
            body += chunk
            if len(body) > MAX_BYTES:
                break
        resp.close()
    except requests.exceptions.SSLError as e:
        rep.add(section, FAIL, "TLS/certificate error", str(e)[:200])
        rep.recommend("Install a certificate valid for the ASCII (punycode) host name.")
        return None, None
    except requests.RequestException as e:
        rep.add(section, FAIL, "Could not fetch the page", f"{type(e).__name__}: {str(e)[:200]}")
        return None, None

    chain = [h.url for h in resp.history] + [resp.url]
    rep.add(section, OK if resp.ok else WARN, f"HTTP {resp.status_code}", f"final URL `{resp.url}`")
    if len(chain) > 1:
        rep.add(section, INFO, f"{len(chain) - 1} redirect(s)", " → ".join(f"`{u}`" for u in chain[:5]))
    if resp.url.startswith("https://"):
        rep.add(section, OK, "HTTPS with a certificate accepted for this host name")
    else:
        rep.add(section, WARN, "Page is served over plain HTTP")
        rep.recommend("Serve the site over HTTPS.")

    ctype = resp.headers.get("Content-Type", "")
    cs = re.search(r"charset=([\w-]+)", ctype, re.I)
    # requests defaults text/* to ISO-8859-1 when no charset is sent, which garbles UTF-8 pages,
    # so only trust an explicit header charset and otherwise decode as UTF-8.
    encoding = cs.group(1) if cs else "utf-8"
    try:
        html = body.decode(encoding, errors="replace")
    except LookupError:
        html = body.decode("utf-8", errors="replace")
    return resp, html


# ----------------------------------------------------------------------------
# HTML analysis
# ----------------------------------------------------------------------------

_TLD_LIMIT_RE = re.compile(r"\{\s*2\s*,\s*([2-6])\s*\}")


def analyze_html(rep: Report, resp: requests.Response, html: str, section="Page content") -> None:
    soup = BeautifulSoup(html, "html.parser")

    # Encoding
    header_cs = re.search(r"charset=([\w-]+)", resp.headers.get("Content-Type", ""), re.I)
    meta = soup.find("meta", charset=True)
    meta_cs = meta["charset"] if meta else None
    if not meta_cs:
        m = soup.find("meta", attrs={"http-equiv": re.compile("content-type", re.I)})
        if m and m.get("content"):
            mm = re.search(r"charset=([\w-]+)", m["content"], re.I)
            meta_cs = mm.group(1) if mm else None
    charset = (header_cs.group(1) if header_cs else meta_cs) or ""
    if charset.lower().replace("_", "-") in ("utf-8", "utf8"):
        rep.add(section, OK, "Character encoding is UTF-8")
    elif charset:
        rep.add(section, WARN, f"Character encoding is `{charset}`", "UTF-8 is required to display Unicode names correctly")
        rep.recommend("Declare and serve pages as UTF-8.")
    else:
        rep.add(section, WARN, "No character encoding declared", "add `<meta charset=\"utf-8\">`")
        rep.recommend("Declare UTF-8 with `<meta charset=\"utf-8\">`.")

    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        rep.add(section, OK, f"`<html lang=\"{html_tag['lang']}\">` is set")
    else:
        rep.add(section, INFO, "`<html lang>` attribute is missing")

    # Form fields
    email_inputs = soup.find_all("input", attrs={"type": re.compile("^email$", re.I)})
    if email_inputs:
        rep.add(section, INFO, f"{len(email_inputs)} `<input type=\"email\">` field(s)",
                "browsers convert IDN domains to punycode, but the HTML spec's own pattern only accepts ASCII local parts")
        for inp in email_inputs:
            pat = inp.get("pattern")
            if pat:
                limit = _TLD_LIMIT_RE.search(pat)
                if limit or re.search(r"a-z[^\]]*\]\+?@", pat, re.I):
                    rep.add(section, FAIL, "`pattern` on an e-mail field restricts valid addresses",
                            f"`{pat[:90]}`")
                    rep.recommend("Remove restrictive `pattern` attributes from e-mail inputs; validate on the server with a UA-ready library.")
                else:
                    rep.add(section, INFO, "Custom `pattern` on e-mail field", f"`{pat[:90]}`")
            ml = inp.get("maxlength")
            if ml and ml.isdigit() and int(ml) < 100:
                rep.add(section, WARN, f"e-mail input `maxlength={ml}`",
                        "Unicode addresses can need more room; the limit is 254 octets")

    # Addresses
    addresses: list[str] = []
    for a in soup.find_all("a", href=True):
        if a["href"].lower().startswith("mailto:"):
            addr = a["href"][7:].split("?")[0].strip()
            if addr:
                addresses.append(addr)
    text = soup.get_text(" ", strip=True)
    addresses += [_strip_trailing(m.group(0)) for m in EMAIL_RE.finditer(text)]
    seen, uniq = set(), []
    for a in addresses:
        if a.lower() not in seen:
            seen.add(a.lower())
            uniq.append(a)
    if uniq:
        eai = [a for a in uniq if not _is_ascii(a.rpartition("@")[0])]
        idn = [a for a in uniq if not _is_ascii(a.rpartition("@")[2])]
        longtld = [a for a in uniq if len(a.rpartition(".")[2]) > 3]
        rep.add(section, INFO, f"{len(uniq)} e-mail address(es) shown on the page",
                ", ".join(f"`{a}`" for a in uniq[:6]))
        if eai:
            rep.add(section, WARN, f"{len(eai)} EAI address(es) (non-ASCII local part)")
        if idn:
            rep.add(section, INFO, f"{len(idn)} address(es) with an IDN domain")
        if longtld:
            rep.add(section, INFO, f"{len(longtld)} address(es) with a TLD longer than 3 letters")

    # Inline scripts that cap TLD length
    risky = 0
    for s in soup.find_all("script"):
        code = s.string or ""
        if re.search(r"@[^\n]{0,100}\{\s*2\s*,\s*[2-6]\s*\}", code) or re.search(
            r"\\\.\s*\[[^\]]*a-z[^\]]*\]\s*\{\s*[2-4]\s*\}", code, re.I
        ):
            risky += 1
    if risky:
        rep.add(section, FAIL, f"{risky} inline script(s) contain an e-mail regex that limits the TLD length")
        rep.recommend("Update client-side e-mail regexes so TLDs can be 2-63 characters and Unicode is accepted.")

    # IDN links
    idn_links = set()
    for a in soup.find_all("a", href=True):
        host = urlsplit(a["href"]).hostname or ""
        if host and (host.startswith("xn--") or ".xn--" in host or not _is_ascii(host)):
            idn_links.add(host)
    if idn_links:
        rep.add(section, INFO, f"{len(idn_links)} link(s) point to IDN hosts", ", ".join(sorted(idn_links)[:5]))


# ----------------------------------------------------------------------------
# Public entry point
# ----------------------------------------------------------------------------

def analyze(target: str) -> str:
    """Analyse a URL, bare domain or e-mail address and return a Markdown report."""
    target = (target or "").strip()
    if not target:
        return "Please give me a URL, domain or e-mail address to analyse."

    rep = Report(target)

    # Pull a URL / e-mail / domain out of free text if necessary
    if "://" not in target and " " in target:
        target = extract_target(target) or target
        rep.target = target

    # --- E-mail address ----------------------------------------------------
    if "@" in target and "://" not in target:
        analyze_email_address(rep, target.removeprefix("mailto:"))
        return rep.to_markdown()

    # --- URL / domain ------------------------------------------------------
    if "://" not in target:
        target = "https://" + target
    try:
        parts = urlsplit(target)
        host = parts.hostname or ""
        port = parts.port
    except ValueError as e:
        rep.add("Syntax", FAIL, "Cannot parse the URL", str(e))
        return rep.to_markdown()

    if parts.scheme not in ("http", "https"):
        rep.add("Syntax", FAIL, f"Unsupported scheme `{parts.scheme}`", "only http and https can be analysed")
        return rep.to_markdown()
    if not host:
        rep.add("Syntax", FAIL, "No host name found in the URL")
        return rep.to_markdown()

    rep.add("Syntax", OK, "URL parsed",
            f"scheme `{parts.scheme}`, host `{host}`" + (f", port {port}" if port else "")
            + (f", path `{parts.path}`" if parts.path not in ("", "/") else ""))
    if not _is_ascii(parts.path + parts.query):
        rep.add("Syntax", INFO, "Path/query contains non-ASCII characters", "they are percent-encoded (UTF-8) when sent")

    ascii_host = analyze_domain(rep, host)
    if not ascii_host:
        return rep.to_markdown()

    if _resolve(rep, ascii_host, port):
        fetch_url = urlunsplit((parts.scheme, ascii_host + (f":{port}" if port else ""),
                                parts.path or "/", parts.query, ""))
        resp, html = _fetch(rep, fetch_url)
        if resp is not None and html and "html" in resp.headers.get("Content-Type", "text/html").lower():
            analyze_html(rep, resp, html)
        elif resp is not None:
            rep.add("Page content", INFO, "Not an HTML page, content checks skipped",
                    resp.headers.get("Content-Type", ""))

    return rep.to_markdown()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python url_analyzer.py <url | domain | email>")
        sys.exit(1)
    print(analyze(" ".join(sys.argv[1:])))
