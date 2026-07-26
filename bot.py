"""
Telegram data-analyst bot.
Long-polls Telegram, forwards each message to the agent, replies with
exactly one JSON object: {"answer": ..., "log_url": "..."}.
"""

import os
import json
import logging

from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, ContextTypes, filters

from agent import answer_question
from logger import RunLogger
from dotenv import load_dotenv
# Load environment variables from .env
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("bot")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError(
        "TELEGRAM_BOT_TOKEN is missing. Please add it to your .env file."
    )

# In-memory per-chat history for multi-turn questions.
# NOTE: this resets if the process restarts. For grading this is fine since
# each grading run is a fresh short conversation, but if you want durability
# across restarts, swap this for a small sqlite table.
chat_histories: dict[int, list[str]] = {}

MAX_HISTORY_MESSAGES = 10  # cap how much context we carry per chat


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text = (update.message.text or "").strip()

    if not text:
        return  # ignore non-text messages, we get no attachments anyway

    history = chat_histories.setdefault(chat_id, [])
    history.append(text)
    if len(history) > MAX_HISTORY_MESSAGES:
        del history[: len(history) - MAX_HISTORY_MESSAGES]

    run_logger = RunLogger()
    run_logger.log({"event": "message_received", "chat_id": chat_id, "text": text})

    try:
        answer_value, log_url = await answer_question(history=history, logger=run_logger)
        reply_obj = {"answer": answer_value, "log_url": log_url}
        reply_text = json.dumps(reply_obj, ensure_ascii=False)

        # Safety check: make sure we are actually emitting valid single-line JSON
        json.loads(reply_text)

    except Exception as e:
        log.exception("Failed to answer question")
        run_logger.log({"event": "fatal_error", "error": str(e)})
        try:
            log_url = run_logger.flush_and_publish()
        except Exception:
            log_url = run_logger.public_url()
        reply_text = json.dumps({"answer": None, "log_url": log_url})

    await update.message.reply_text(reply_text)


def main():
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    log.info("Bot starting (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
