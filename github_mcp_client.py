"""
Small client for the GitHub MCP server (https://github.com/github/github-mcp-server).

The server is started as a child process and spoken to over stdio (MCP protocol).
Three ways to start it, chosen with environment variables (or a `.env` file):

  GITHUB_PERSONAL_ACCESS_TOKEN   required - a GitHub token (read-only scopes are enough)

  GITHUB_MCP_MODE=binary         (default) run a local executable
  GITHUB_MCP_COMMAND=<path>      path/name of the executable, default "github-mcp-server"

  GITHUB_MCP_MODE=docker         run `docker run -i --rm ghcr.io/github/github-mcp-server`

  GITHUB_TOOLSETS                default "default,git"  ("git" provides get_repository_tree)

The server is always started with --read-only: this chatbot only ever reads repositories.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

try:  # optional: load GITHUB_* variables from .env next to this file
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class GitHubMCPError(RuntimeError):
    """Raised for configuration problems or failed MCP calls."""


@dataclass
class ToolOutput:
    text: str = ""                                     # all text blocks joined
    resources: list[str] = field(default_factory=list)  # text of embedded resources (file contents)
    is_error: bool = False


# ----------------------------------------------------------------------------
# Server launch configuration
# ----------------------------------------------------------------------------

def _server_params() -> StdioServerParameters:
    token = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token:
        raise GitHubMCPError(
            "GITHUB_PERSONAL_ACCESS_TOKEN is not set. Create a token at "
            "https://github.com/settings/tokens and set it (see README, step 4)."
        )
    toolsets = os.getenv("GITHUB_TOOLSETS", "default,git")
    env = {
        "GITHUB_PERSONAL_ACCESS_TOKEN": token,
        "GITHUB_TOOLSETS": toolsets,
        "GITHUB_READ_ONLY": "1",
    }
    if os.getenv("GITHUB_HOST"):  # GitHub Enterprise Server
        env["GITHUB_HOST"] = os.environ["GITHUB_HOST"]

    mode = os.getenv("GITHUB_MCP_MODE", "binary").lower()
    if mode == "docker":
        if not shutil.which("docker"):
            raise GitHubMCPError("GITHUB_MCP_MODE=docker but `docker` was not found on PATH.")
        args = ["run", "-i", "--rm",
                "-e", "GITHUB_PERSONAL_ACCESS_TOKEN", "-e", "GITHUB_TOOLSETS", "-e", "GITHUB_READ_ONLY"]
        if "GITHUB_HOST" in env:
            args += ["-e", "GITHUB_HOST"]
        args.append(os.getenv("GITHUB_MCP_IMAGE", "ghcr.io/github/github-mcp-server"))
        return StdioServerParameters(command="docker", args=args, env=env)

    cmd = os.getenv("GITHUB_MCP_COMMAND", "github-mcp-server")
    resolved = shutil.which(cmd) or (cmd if Path(cmd).is_file() else None)
    if not resolved:
        raise GitHubMCPError(
            f"GitHub MCP server executable not found: `{cmd}`. Build or download it and set "
            "GITHUB_MCP_COMMAND to its full path (or set GITHUB_MCP_MODE=docker). See README, step 3."
        )
    return StdioServerParameters(command=resolved, args=["stdio", "--read-only"], env=env)


# ----------------------------------------------------------------------------
# Session helpers
# ----------------------------------------------------------------------------

class MCPSession:
    """An open MCP session. Use through `open_session()` inside a coroutine."""

    def __init__(self, session: ClientSession):
        self._s = session
        self.tool_names: set[str] = set()

    async def load_tools(self):
        res = await self._s.list_tools()
        self.tool_names = {t.name for t in res.tools}

    async def call(self, name: str, **arguments) -> ToolOutput:
        if self.tool_names and name not in self.tool_names:
            raise GitHubMCPError(f"The MCP server does not expose the tool `{name}`.")
        res = await self._s.call_tool(name, {k: v for k, v in arguments.items() if v is not None})
        out = ToolOutput()
        # mcp 1.x uses `isError`, mcp 2.x uses `is_error`
        out.is_error = bool(getattr(res, "is_error", getattr(res, "isError", False)))
        texts: list[str] = []
        for block in res.content or []:
            kind = getattr(block, "type", "")
            if kind == "text":
                texts.append(block.text)
            elif kind == "resource":
                inner = block.resource
                if getattr(inner, "text", None) is not None:
                    out.resources.append(inner.text)  # binary blobs are ignored on purpose
        out.text = "\n".join(texts)
        return out

    async def call_json(self, name: str, **arguments):
        out = await self.call(name, **arguments)
        if out.is_error:
            raise GitHubMCPError(f"{name} failed: {out.text[:300]}")
        try:
            return json.loads(out.text)
        except json.JSONDecodeError as e:
            raise GitHubMCPError(f"{name} returned non-JSON output: {out.text[:200]}") from e


@asynccontextmanager
async def open_session():
    params = _server_params()
    try:
        # errlog=devnull keeps the server's log lines out of the Streamlit console
        with open(os.devnull, "w") as devnull:
            async with stdio_client(params, errlog=devnull) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    s = MCPSession(session)
                    await s.load_tools()
                    yield s
    except FileNotFoundError as e:
        raise GitHubMCPError(f"Could not start the GitHub MCP server: {e}") from e


def run_async(coro_factory):
    """
    Run an async function from synchronous code (LangChain tools / Streamlit).

    A dedicated thread with its own event loop is used because:
      * Streamlit/tornado may already own the current thread's loop, and
      * on Windows tornado installs a *Selector* event loop, which cannot spawn
        subprocesses; the MCP server is a subprocess, so we need a Proactor loop.
    """
    def runner():
        loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro_factory())
        finally:
            loop.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(runner).result()


# ----------------------------------------------------------------------------
# Connection test (used by the Streamlit sidebar)
# ----------------------------------------------------------------------------

def check_github_mcp() -> tuple[bool, str]:
    async def _check():
        async with open_session() as s:
            wanted = ["get_file_contents", "get_repository_tree", "search_code"]
            have = [w for w in wanted if w in s.tool_names]
            return len(s.tool_names), have

    try:
        count, have = run_async(_check)
    except GitHubMCPError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    msg = f"GitHub MCP server is running ({count} tools available)."
    if "get_repository_tree" not in have:
        msg += " `get_repository_tree` is missing - add `git` to GITHUB_TOOLSETS (slower directory walk will be used)."
    return True, msg
