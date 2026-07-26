"""
Local tool implementations for the agent.

GitHub Models (unlike Anthropic's API) has no server-side web_search or
code_execution tools - the model only does function calling, and WE run the
functions. These three tools give the agent what it needs to do real data
analysis: search the web, fetch a page/dataset, and run Python to compute.
"""

import io
import json
import subprocess
import tempfile
import textwrap

import requests
from bs4 import BeautifulSoup

USER_AGENT = "data-analyst-bot/1.0 (+https://github.com/)"


def web_search(query: str, max_results: int = 5) -> str:
    """
    Free, no-API-key web search via DuckDuckGo's HTML endpoint.
    Returns a JSON string: list of {title, url, snippet}.
    """
    try:
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
        for r in soup.select(".result")[:max_results]:
            link = r.select_one(".result__a")
            snippet = r.select_one(".result__snippet")
            if not link:
                continue
            results.append(
                {
                    "title": link.get_text(strip=True),
                    "url": link.get("href"),
                    "snippet": snippet.get_text(strip=True) if snippet else "",
                }
            )
        return json.dumps({"query": query, "results": results})
    except Exception as e:
        return json.dumps({"query": query, "error": str(e)})


def fetch_url(url: str, max_chars: int = 12000) -> str:
    """
    Fetches a URL and returns readable text (HTML -> stripped text,
    CSV/JSON passed through as-is), truncated to max_chars.
    """
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")

        if "html" in content_type:
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            text = soup.get_text("\n", strip=True)
        else:
            # csv, json, plain text, etc. - return as-is
            text = resp.text

        truncated = len(text) > max_chars
        return json.dumps(
            {
                "url": url,
                "content_type": content_type,
                "text": text[:max_chars],
                "truncated": truncated,
            }
        )
    except Exception as e:
        return json.dumps({"url": url, "error": str(e)})


def execute_python(code: str, timeout: int = 30) -> str:
    """
    Runs Python code in a subprocess and returns stdout/stderr.
    pandas/numpy/requests are available for data work. Each call is a fresh
    process (no shared state between calls) - have the agent print()
    whatever it needs to see, and re-fetch/recompute as needed.
    """
    wrapped = textwrap.dedent(code)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False
        ) as f:
            f.write(wrapped)
            script_path = f.name

        proc = subprocess.run(
            ["python3", script_path],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return json.dumps(
            {
                "stdout": proc.stdout[-8000:],
                "stderr": proc.stderr[-4000:],
                "returncode": proc.returncode,
            }
        )
    except subprocess.TimeoutExpired:
        return json.dumps({"error": f"execution timed out after {timeout}s"})
    except Exception as e:
        return json.dumps({"error": str(e)})


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web. Use this to locate a public dataset "
            "(e.g. on MOSPI, data.gov.in) or find a fact you can't compute "
            "directly.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch the contents of a URL (webpage, CSV, JSON, "
            "etc). Use this to pull the actual data from a link found via "
            "web_search or given in the question.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_python",
            "description": "Run Python code (pandas/numpy/requests available) "
            "and get back stdout/stderr. Use this for any real computation - "
            "parsing data, aggregating, statistics - instead of doing math "
            "yourself. print() whatever result you need to see.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python source code to run"},
                },
                "required": ["code"],
            },
        },
    },
]

TOOL_FUNCTIONS = {
    "web_search": web_search,
    "fetch_url": fetch_url,
    "execute_python": execute_python,
}


def run_tool(name: str, arguments: dict) -> str:
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return json.dumps({"error": f"unknown tool: {name}"})
    return fn(**arguments)
