from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

import requests
from langchain.tools import tool


def _is_public_host(hostname: str) -> bool:
    """Avoid fetching localhost/private-network targets."""
    try:
        ip = ipaddress.ip_address(hostname)
        return ip.is_global
    except ValueError:
        lowered = hostname.lower().rstrip(".")
        return not (
            lowered == "localhost"
            or lowered.endswith(".localhost")
            or lowered.endswith(".local")
        )


@tool
def analyze_url(url: str) -> str:
    """
    Inspect a website URL for basic Universal Acceptance (UA) and
    internationalized-domain readiness signals. This is a diagnostic,
    not a formal UA certification or exhaustive browser test.
    """
    candidate = url.strip()
    if not candidate:
        return "Please provide a website URL."

    if "://" not in candidate:
        candidate = "https://" + candidate

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "Invalid URL. Provide a valid http:// or https:// URL."

    host = parsed.hostname.encode("idna").decode("ascii")
    if not _is_public_host(host):
        return "The URL points to a local/private host and was not fetched."

    findings = []
    findings.append(f"Submitted URL: {candidate}")
    findings.append(f"Hostname: {parsed.hostname}")
    findings.append(f"ASCII/IDNA hostname: {host}")

    is_unicode = any(ord(ch) > 127 for ch in parsed.hostname)
    findings.append(
        "Internationalized hostname: "
        + ("Yes — Unicode characters detected" if is_unicode else "No Unicode characters detected")
    )

    try:
        socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        findings.append("DNS resolution: successful")
    except socket.gaierror as exc:
        findings.append(f"DNS resolution: failed ({exc})")

    try:
        response = requests.get(
            candidate,
            timeout=12,
            allow_redirects=True,
            headers={"User-Agent": "UA-Readiness-Research/1.0"},
            stream=True,
        )
        findings.append(f"HTTP status: {response.status_code}")
        findings.append(f"Final URL: {response.url}")
        findings.append(f"Content-Type: {response.headers.get('Content-Type', 'not supplied')}")
        findings.append(f"Redirects: {len(response.history)}")

        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" in content_type:
            sample = next(response.iter_content(chunk_size=32768), b"")
            html = sample.decode(response.encoding or "utf-8", errors="replace")
            has_utf8 = "charset=utf-8" in html.lower() or "charset=\"utf-8\"" in html.lower()
            findings.append(
                "HTML sample declares UTF-8: "
                + ("yes" if has_utf8 else "not detected in the downloaded sample")
            )
            findings.append(
                "HTML sample contains lang attribute: "
                + ("yes" if re.search(r"<html\b[^>]*\blang\s*=", html, re.I) else "not detected")
            )
        response.close()
    except requests.RequestException as exc:
        findings.append(f"HTTP fetch: failed ({exc})")

    findings.append(
        "UA assessment limitation: A successful HTTP response or IDNA conversion "
        "does not prove that the website is fully UA-ready. Full validation requires "
        "testing domain handling, input fields, email validation, registration/login "
        "flows, links, certificates and application behavior with representative "
        "non-ASCII and long-TLD test cases."
    )
    return "\n".join(findings)
