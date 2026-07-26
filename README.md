# data-analyst-bot

A Telegram bot backed by an LLM agent (via **GitHub Models**, free tier,
OpenAI-compatible API) that answers data-analysis questions - including
questions pointing at public datasets like MOSPI - and replies with exactly
one JSON object:

```json
{"answer": <shape requested by the question>, "log_url": "https://.../run.jsonl"}
```

## How it works

- `bot.py` - long-polls Telegram, keeps a short per-chat history for
  multi-turn questions, calls the agent, and replies with a single-line JSON
  object.
- `tools.py` - local tool implementations the agent can call: `web_search`
  (DuckDuckGo HTML, no API key needed), `fetch_url` (pulls a page/CSV/JSON),
  and `execute_python` (runs pandas/numpy code in a subprocess). GitHub
  Models only does function calling - it has no built-in server-side tools -
  so these run on your own host.
- `agent.py` - drives a manual tool-calling loop against GitHub Models
  (OpenAI-compatible `chat.completions` API) so it can search for and fetch
  real public data and compute the answer instead of guessing. Extracts the
  final JSON answer.
- `logger.py` - records every step of a run as JSONL, appends it to
  `logs/run.jsonl`, and publishes it by committing + pushing to this repo
  so the raw GitHub URL is always up to date.

## Setup

1. **Create the Telegram bot**: message [@BotFather](https://t.me/BotFather)
   on Telegram, `/newbot`, pick a name and a username ending in `bot`. Save
   the token.

2. **Get a GitHub Models token** (free, no subscription):
   [create a fine-grained personal access token](https://github.com/settings/personal-access-tokens/new)
   with **`Models: read`** permission. That's it - GitHub Models gives free
   access to hosted models (GPT, Llama, etc.) with rate limits; enable
   billing later at [github.com/settings/models](https://github.com/settings/models)
   only if you need higher limits.

3. **Clone and configure**:
   ```bash
   git clone https://github.com/<you>/data-analyst-bot
   cd data-analyst-bot
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   # fill in TELEGRAM_BOT_TOKEN, GITHUB_TOKEN, LOG_RAW_URL
   ```

4. **Let the bot push logs back to GitHub** (needed since `LOG_BACKEND=git`
   by default): the host running the bot needs push access to this repo.
   Easiest: create a
   [fine-grained GitHub Personal Access Token](https://github.com/settings/tokens)
   with write access to just this repo, then set the remote to use it:
   ```bash
   git remote set-url origin https://<your-username>:<token>@github.com/<you>/data-analyst-bot.git
   ```
   Also set a commit identity on the host:
   ```bash
   git config user.email "bot@example.com"
   git config user.name "data-analyst-bot"
   ```

   (Alternative: set `LOG_BACKEND=none` and instead publish logs to a Gist,
   S3 bucket, or Supabase public storage bucket - swap in your own
   `_publish_*` method in `logger.py`.)

5. **Run locally**:
   ```bash
   python bot.py
   ```
   Message your bot on Telegram to test it.

## Testing against the official grading harness

```bash
git clone https://github.com/Jivraj-18/tds-p1-t2-2026-telegram-bot
cd tds-p1-t2-2026-telegram-bot
# follow its README to point it at your bot username
# add your own test questions to evals/questions.json
```

## Deployment (keep it reachable during grading)

Any always-on worker process works, since this bot uses long polling (no
inbound HTTP needed). Free-tier options:

- **Railway / Render**: deploy as a "background worker", set env vars from
  `.env.example` in the dashboard, start command `python bot.py`.
- **Fly.io**: `fly launch`, set secrets via `fly secrets set`, deploy.
- **A VPS + systemd**: run `python bot.py` under a `systemd` service with
  `Restart=always` so it survives crashes/reboots.

Whatever you choose, verify the process auto-restarts on failure and stays
up through the grading window.

## GitHub Models notes

- **Rate limits**: the free tier has per-minute/per-day request limits that
  vary by model - see
  [docs.github.com/github-models/prototyping-with-ai-models#rate-limits](https://docs.github.com/github-models/prototyping-with-ai-models#rate-limits).
  If you get rate-limited during grading, either enable paid usage at
  [github.com/settings/models](https://github.com/settings/models) or pick a
  smaller/less contended model via the `GITHUB_MODEL` env var.
- **Model choice**: `GITHUB_MODEL` defaults to `openai/gpt-4o`. Any model in
  your GitHub Models catalog that supports **tool/function calling** works -
  check what's available at
  [github.com/settings/models](https://github.com/settings/models) or the
  [marketplace catalog](https://github.com/marketplace/models) if you want
  to swap it (e.g. for a cheaper/faster or higher-limit option).
- **Tools run on your own host**, not GitHub's - `execute_python` in
  `tools.py` runs as a plain subprocess with no sandboxing beyond the OS
  process boundary. That's fine for a solo grading bot, but don't expose
  this bot's execution to untrusted third parties as-is.
- **Search has no API key**: `web_search` scrapes DuckDuckGo's HTML results
  page, which is free but can occasionally be flaky/rate-limited under
  heavy use - if that becomes a problem, swap in a proper search API (Bing,
  Brave, SerpAPI, etc.) in `tools.py`.

## Notes

- The bot answers only the *last* message in a chat, using earlier messages
  in that chat as context (for multi-turn questions).
- The bot never sends anything except the single JSON reply - no markdown
  fences, no extra text.
- `logs/run.jsonl` grows over time; each grading run's steps are tagged with
  a `run_id` so you can distinguish runs within the file.
