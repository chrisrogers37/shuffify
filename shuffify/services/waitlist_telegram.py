"""Best-effort private operator notifications. The waitlist database owns each request."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

import requests

logger = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="waitlist-notify")
_slots = BoundedSemaphore(20)


def _call(token, method, payload):
    # Telegram puts the bot credential in the URL. Never log provider exceptions or bodies.
    try:
        response = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload,
                                 allow_redirects=False, timeout=(3, 5))
        if response.status_code == 200 and response.json().get("ok") is True:
            return
    except (requests.RequestException, ValueError, AttributeError):
        pass
    logger.warning("Telegram waitlist notification was not confirmed")


def notify(config, entry_id, email):
    chat = config.get("WAITLIST_TELEGRAM_OPERATOR_ID", "")
    token = config.get("WAITLIST_TELEGRAM_BOT_TOKEN", "")
    if not token or not chat or not config.get("WAITLIST_TELEGRAM_WEBHOOK_SECRET"):
        return
    if not _slots.acquire(blocking=False):
        logger.warning("Telegram waitlist notification queue is full")
        return
    buttons = [{"text": "Review requests", "url": config["PUBLIC_ORIGIN"].rstrip("/") + "/ops/waitlist"}]
    if config["WAITLIST_INVITATIONS_ENABLED"]:
        buttons.append({"text": "Admit", "callback_data": f"raccoon-admit:{entry_id}"})
    payload = {"chat_id": chat, "text": f"New Raccoon waitlist request\n{email}", "protect_content": True,
               "reply_markup": {"inline_keyboard": [buttons]}}

    def send():
        try:
            _call(token, "sendMessage", payload)
        finally:
            _slots.release()

    try:
        _pool.submit(send)
    except RuntimeError:
        _slots.release()
        logger.warning("Telegram waitlist notification queue is unavailable")


def answer(config, callback_id, result):
    _call(config["WAITLIST_TELEGRAM_BOT_TOKEN"], "answerCallbackQuery",
          {"callback_query_id": callback_id, "text": result})
