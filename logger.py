"""
Logs each run as JSONL and publishes it somewhere public/wget-able.

Default strategy: append to logs/run.jsonl in this repo and git push, then
point log_url at the raw.githubusercontent.com URL. This needs the repo to
be cloned with a remote that the bot process can push to (see README for
setting up a GitHub token as the git credential on your host).

If you'd rather not commit-and-push on every message (e.g. because of
concurrency/rate limits), set LOG_BACKEND=none and instead wire this class
up to a Gist / S3 / Supabase bucket - see the `_publish_*` stubs below.
"""

import os
import json
import time
import uuid
import logging
import subprocess

from dotenv import load_dotenv


log = logging.getLogger("logger")

load_dotenv()
REPO_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(REPO_DIR, "logs", "run.jsonl")

GITHUB_RAW_URL = os.getenv("LOG_RAW_URL")
LOG_BACKEND = os.getenv("LOG_BACKEND", "git")

if LOG_BACKEND == "git" and not GITHUB_RAW_URL:
    raise ValueError(
        "LOG_RAW_URL is missing. Please add it to your .env file."
    )
    
class RunLogger:
    def __init__(self):
        self.run_id = uuid.uuid4().hex[:8]
        self.entries: list[dict] = []

    def log(self, obj: dict):
        obj = dict(obj)
        obj.setdefault("ts", time.time())
        obj.setdefault("run_id", self.run_id)
        self.entries.append(obj)
        log.info("log: %s", obj.get("event"))

    def flush_and_publish(self) -> str:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            for e in self.entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

        if LOG_BACKEND == "git":
            self._publish_git()

        return self.public_url()

    def public_url(self) -> str:
        if GITHUB_RAW_URL:
            return GITHUB_RAW_URL
        raise RuntimeError(
            "LOG_RAW_URL is not set - configure it in your environment, "
            "pointing at the raw URL of logs/run.jsonl in your public repo."
        )

    def _publish_git(self):
        try:
            subprocess.run(
                ["git", "add", "logs/run.jsonl"], cwd=REPO_DIR, check=True, timeout=10
            )
            # Nothing to commit is not an error
            commit = subprocess.run(
                ["git", "commit", "-m", f"log run {self.run_id}"],
                cwd=REPO_DIR,
                timeout=10,
            )
            if commit.returncode == 0:
                subprocess.run(
                    ["git", "push"], cwd=REPO_DIR, check=True, timeout=30
                )
        except Exception:
            log.exception("Failed to publish log via git push (continuing anyway)")
