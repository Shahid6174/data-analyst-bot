"""
The actual data-analysis agent - now backed by GitHub Models (free tier,
OpenAI-compatible) instead of a paid provider.

GitHub Models has no server-side web_search/code_execution tools, so we
implement our own (see tools.py) and drive a manual function-calling loop.
"""

import os
import json
import logging

from openai import OpenAI

from tools import TOOL_SCHEMAS, run_tool
from dotenv import load_dotenv

load_dotenv()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_MODEL = os.getenv("GITHUB_MODEL", "openai/gpt-4o")

if not GITHUB_TOKEN:
    raise ValueError("GITHUB_TOKEN is missing. Set it in your .env file.")

log = logging.getLogger("agent")

client = OpenAI(
    base_url="https://models.github.ai/inference",
    api_key=GITHUB_TOKEN,
)

# GitHub Models model catalog naming: "<publisher>/<model>". Swap this for
# any tool-calling-capable model in your GitHub Models catalog (Settings ->
# Models on github.com) if you hit availability/rate limits on this one.
MODEL = GITHUB_MODEL

MAX_TOOL_ITERATIONS = 8

SYSTEM_PROMPT = """You are a rigorous data-analyst agent operating headlessly, \
with no human to ask follow-up questions.

You will receive a short conversation. The LAST message is the question you \
must answer. Earlier messages are context only (e.g. they may define a \
dataset or scenario used by the final question).

Rules:
- The question itself specifies the EXACT JSON shape required for the answer \
  (e.g. `{"answer": {"state": "<state name>"}}`). Read it carefully and match \
  the requested shape exactly - same keys, same nesting, same value types.
- If the question references a public dataset (MOSPI, data.gov.in, census, \
  etc.) and does not paste the data inline, use the web_search and fetch_url \
  tools to find and download the real data, then use execute_python to \
  compute the answer. Do not guess or hallucinate numbers.
- If the data is embedded directly in the message, use execute_python to \
  parse and compute from that text reliably rather than doing arithmetic \
  yourself.
- Each execute_python call is a fresh process with no memory of previous \
  calls - print() everything you need, and re-fetch/recompute within a \
  single call if you need earlier results again.
- Your final message must contain ONLY the JSON value that belongs in the \
  "answer" field of the response - valid JSON, nothing else. No markdown \
  fences, no prose, no commentary before or after.
"""


async def answer_question(history: list[str], logger) -> tuple[object, str]:
    """
    Runs the agent on the conversation history (answering the last message),
    logs every step, publishes the log, and returns (answer_value, log_url).
    """
    logger.log({"event": "agent_start", "history": history})

    conversation_text = _format_history(history)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": conversation_text},
    ]

    final_text = None
    for iteration in range(MAX_TOOL_ITERATIONS):
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            max_tokens=2000,
        )
        choice = response.choices[0]
        msg = choice.message
        logger.log(
            {
                "event": "llm_response",
                "iteration": iteration,
                "finish_reason": choice.finish_reason,
                "content": msg.content,
                "tool_calls": [
                    {"name": tc.function.name, "arguments": tc.function.arguments}
                    for tc in (msg.tool_calls or [])
                ],
            }
        )

        if not msg.tool_calls:
            final_text = msg.content
            break

        # Append the assistant's tool-call message, then run each tool and
        # append its result, so the model sees outcomes on the next loop.
        messages.append(
            {
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ],
            }
        )

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = run_tool(tc.function.name, args)
            logger.log(
                {
                    "event": "tool_result",
                    "iteration": iteration,
                    "tool": tc.function.name,
                    "arguments": args,
                    "result_preview": result[:2000],
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )
    else:
        raise RuntimeError(
            f"Exceeded {MAX_TOOL_ITERATIONS} tool-call iterations without a final answer"
        )

    if final_text is None:
        raise ValueError("Model returned no final content")

    answer_value = _extract_json(final_text)
    logger.log({"event": "agent_answer", "answer": answer_value})

    log_url = logger.flush_and_publish()
    return answer_value, log_url


def _format_history(history: list[str]) -> str:
    if len(history) == 1:
        return history[0]
    lines = [f"[message {i+1}] {msg}" for i, msg in enumerate(history)]
    lines.append(
        "\nAnswer only the LAST message above, using earlier messages as context."
    )
    return "\n".join(lines)


def _extract_json(text: str):
    """
    The model is instructed to return only JSON, but strip code fences /
    stray whitespace defensively, and fall back to locating the outermost
    {...} or [...] if needed.
    """
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    start_candidates = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not start_candidates:
        raise ValueError(f"No JSON found in model output: {text!r}")
    start = min(start_candidates)
    end_char = "}" if text[start] == "{" else "]"
    end = text.rfind(end_char)
    if end == -1:
        raise ValueError(f"Unbalanced JSON in model output: {text!r}")
    return json.loads(text[start : end + 1])
