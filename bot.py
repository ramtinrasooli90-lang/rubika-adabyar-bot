import base64
import binascii
import hashlib
import hmac
import json
import os
import random
import signal
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request


POEMS = [
    {
        "poet": "حافظ",
        "text": "الا یا ایها الساقی ادر کاسا و ناولها\nکه عشق آسان نمود اول ولی افتاد مشکلها",
        "meaning": "عشق در نگاه اول آسان به نظر می‌رسد، اما ورود به آن دردها و دشواری‌های بسیاری دارد.",
        "url": "https://ganjoor.net/hafez/ghazal/sh1",
    },
    {
        "poet": "سعدی",
        "text": "بنی‌آدم اعضای یکدیگرند\nکه در آفرینش ز یک گوهرند",
        "meaning": "تمام انسان‌ها اعضای یک بدن‌اند و از یک اصل و ماهیت مشترک آفریده شده‌اند.",
        "url": "https://ganjoor.net/saadi/golestan/gbab1/sh10",
    },
    {
        "poet": "مولانا",
        "text": "ای کرده تو مهمانم در پیش درآ جانم\nزان روی که حیرانم من خانه نمی‌دانم",
        "meaning": "در حیرت و سرگشتگی، شاعر از یار می‌خواهد راه خانهٔ دلش را نشان دهد.",
        "url": "https://ganjoor.net/moulavi/shams/ghazalsh/sh1465",
    },
    {
        "poet": "خیام",
        "text": "این قافلهٔ عمر عجب می‌گذرد\nدریاب دمی که با طرب می‌گذرد",
        "meaning": "کاروان عمر شتابان می‌گذرد؛ لحظه‌های شاد زندگی را دریاب.",
        "url": "https://ganjoor.net/khayyam/robaee/sh66",
    },
    {
        "poet": "فردوسی",
        "text": "توانا بود هر که دانا بود\nز دانش دل پیر برنا بود",
        "meaning": "قدرت واقعی با دانش است؛ دانایی حتی دل پیر و خسته را جوان و سرزنده می‌کند.",
        "url": "https://ganjoor.net/ferdousi/shahname/aghaz/sh1",
    },
    {
        "poet": "شیخ محمود شبستری",
        "text": "به نام آن که جان را فکرت آموخت\nچراغ دل به نور جان برافروخت",
        "meaning": "خداوند به جان، اندیشه آموخت و دل را با نور جان روشن کرد.",
        "url": "https://ganjoor.net/shabestari/golshaneraz/sh1",
    },
    {
        "poet": "عطار",
        "text": "برو بند قفس بشکن که بازان را قفس نبود",
        "meaning": "برای روح آزاد، قفس‌های محدودکننده سزاوار نیست؛ راه آزادی را پیدا کن.",
        "url": "https://ganjoor.net/attar/divana/ghasidea/sh29",
    },
    {
        "poet": "بابا طاهر",
        "text": "اگر یار مرا دیدی به خلوت\nبگو ای بی‌وفا ای بی‌مروت",
        "meaning": "شاعر از بی‌وفایی و بی‌مروتی یار شکایت می‌کند و عمق زخم دلش را بیان می‌سازد.",
        "url": "https://ganjoor.net/babataher/2beytiha/sh3",
    },
    {
        "poet": "صائب تبریزی",
        "text": "این چه حرفی است که در عالم بالاست بهشت\nهرجا وقت خوش افتاد، همانجاست بهشت",
        "meaning": "بهشت همیشه جای دیگری نیست؛ گاهی در لحظه‌های شاد و آرامش درونی پیدا می‌شود.",
        "url": "https://ganjoor.net/saeb/divan-saeb/ghazalkasa/sh1632",
    },
    {
        "poet": "عطار",
        "text": "مرغ جانم پر ندارد چون کنم چون بر پرم",
        "meaning": "مرغ جان در این قفس تن فرود آمده و برای پرواز به سوی آرامش، بال و پر ندارد.",
        "url": "https://ganjoor.net/attar/divana/ghasidea/sh23",
    },
    {
        "poet": "بابا طاهر",
        "text": "نپرسی حال یار دلفکارت\nکه هجران چون کند با روزگارت",
        "meaning": "شاعر از بی‌توجهی یار شکایت می‌کند و می‌گوید دوری چطور روزگارش را تلخ کرده است.",
        "url": "https://ganjoor.net/babataher/2beytiha/sh7",
    },
    {
        "poet": "صائب تبریزی",
        "text": "یک عمر می‌توان سخن از زلف یار گفت\nدر بند آن مباش که مضمون نمانده است",
        "meaning": "دربارهٔ زیبایی یار می‌توان سخن‌های بسیار گفت، اما نباید انسان در همین سخن گم شود و فراموش کند که مضمون نهایی چیست.",
        "url": "https://ganjoor.net/saeb/divan-saeb/takbeit/sh442/",
    },
]


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sanitize(message, *secrets):
    text = str(message)
    for secret in secrets:
        if secret:
            text = text.replace(str(secret), "***")
    return text[:1000]


class RequestError(Exception):
    def __init__(self, status, error, message="", payload=None):
        super().__init__(message or error)
        self.status = status
        self.error = error
        self.payload = payload


class RubikaAPIError(RuntimeError):
    def is_keypad_rejection(self):
        text = str(self).upper()
        return any(
            marker in text
            for marker in ("KEYPAD", "KEYBOARD", "INVALID_INPUT", "INVALID_BUTTON", "BAD_REQUEST")
        )


class RubikaAPI:
    def __init__(self, token, base_url="https://botapi.rubika.ir/v3", timeout=25):
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def call(self, method, payload=None):
        url = f"{self.base_url}/{self.token}/{method}"
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        request = urllib_request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib_request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib_error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                sanitize(f"Rubika {method} HTTP {exc.code}: {detail}", self.token)
            ) from exc
        except Exception as exc:
            raise RuntimeError(sanitize(f"Rubika {method} failed: {exc}", self.token)) from exc
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Rubika {method} returned invalid JSON") from exc
        if str(result.get("status", "")).upper() != "OK":
            raise RubikaAPIError(f"Rubika {method} returned status {result.get('status')}")
        return result.get("data") or {}

    def get_me(self):
        return self.call("getMe")

    def get_updates(self, offset_id="", limit=20):
        payload = {"limit": limit}
        if offset_id:
            payload["offset_id"] = offset_id
        return self.call("getUpdates", payload)

    def send_message(self, chat_id, text, inline_keypad=None):
        payload = {"chat_id": chat_id, "text": text}
        if inline_keypad:
            payload["inline_keypad"] = inline_keypad
        return self.call("sendMessage", payload)

    def request_send_file(self, file_type):
        return self.call("requestSendFile", {"type": file_type})

    def upload_file(self, upload_url, file_bytes, file_name, mime_type):
        boundary = "----RubikaBot" + uuid.uuid4().hex
        safe_name = file_name.replace('"', "_").replace("\r", " ").replace("\n", " ")
        prefix = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        body = prefix + file_bytes + f"\r\n--{boundary}--\r\n".encode("ascii")
        request = urllib_request.Request(
            upload_url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib_request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib_error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(sanitize(f"Rubika upload HTTP {exc.code}: {detail}", self.token)) from exc
        except Exception as exc:
            raise RuntimeError(sanitize(f"Rubika upload failed: {exc}", self.token)) from exc
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Rubika upload returned invalid JSON") from exc
        if str(result.get("status", "")).upper() != "OK":
            raise RuntimeError(f"Rubika upload returned status {result.get('status')}")
        return result.get("data") or result

    def send_file(self, chat_id, file_id, text=""):
        payload = {"chat_id": chat_id, "file_id": file_id}
        if text:
            payload["text"] = text
        return self.call("sendFile", payload)

    def update_bot_endpoint(self, url, endpoint_type):
        return self.call("updateBotEndpoints", {"url": url, "type": endpoint_type})


class BridgeState:
    def __init__(self, max_updates=200):
        self.lock = threading.RLock()
        self.max_updates = max_updates
        self.updates = []
        self.offset = ""
        self.connected = False
        self.last_error = ""
        self.last_poll_at = ""
        self.last_poll_error = ""
        self.bot = None
        self.started_at = time.time()
        self.requests = {}
        self.greetings_sent = 0
        self.last_greeting_at = ""
        self.webhook_configured = False
        self.webhook_last_error = ""
        self.webhook_events = 0
        self.last_webhook_at = ""

    def add_updates(self, updates):
        with self.lock:
            self.updates.extend(updates)
            self.updates = self.updates[-self.max_updates :]

    def set_offset(self, offset):
        with self.lock:
            self.offset = str(offset or "")

    def get_offset(self):
        with self.lock:
            return self.offset

    def set_connected(self, connected, error=""):
        with self.lock:
            self.connected = bool(connected)
            self.last_error = str(error or "")

    def set_poll_result(self, connected, error=""):
        with self.lock:
            self.connected = bool(connected)
            self.last_error = str(error or "")
            self.last_poll_at = utc_now()
            self.last_poll_error = str(error or "")

    def set_bot(self, bot):
        with self.lock:
            self.bot = bot

    def record_greeting(self):
        with self.lock:
            self.greetings_sent += 1
            self.last_greeting_at = utc_now()

    def set_webhook_status(self, configured, error=""):
        with self.lock:
            self.webhook_configured = bool(configured)
            self.webhook_last_error = str(error or "")

    def record_webhook(self):
        with self.lock:
            self.webhook_events += 1
            self.last_webhook_at = utc_now()

    def status(self):
        with self.lock:
            return {
                "ok": True,
                "connected": self.connected,
                "lastError": self.last_error,
                "lastPollAt": self.last_poll_at,
                "lastPollError": self.last_poll_error,
                "bot": self.bot,
                "offset": self.offset,
                "cachedUpdates": len(self.updates),
                "greetingsSent": self.greetings_sent,
                "lastGreetingAt": self.last_greeting_at,
                "webhookConfigured": self.webhook_configured,
                "webhookLastError": self.webhook_last_error,
                "webhookEvents": self.webhook_events,
                "lastWebhookAt": self.last_webhook_at,
                "uptimeSeconds": round(time.time() - self.started_at, 1),
            }

    def cached_updates(self, limit):
        with self.lock:
            return list(self.updates[-limit:])

    def begin_request(self, request_id):
        with self.lock:
            existing = self.requests.get(request_id)
            if existing:
                return existing
            self.requests[request_id] = {"state": "in_progress"}
            if len(self.requests) > 500:
                for key in list(self.requests)[: len(self.requests) - 500]:
                    self.requests.pop(key, None)
            return None

    def finish_request(self, request_id, status, payload):
        with self.lock:
            self.requests[request_id] = {"state": "done", "status": status, "payload": payload}


class BridgeApp:
    def __init__(self, config):
        self.config = config
        self.client = RubikaAPI(config["rubika_bot_token"], config["rubika_api_base"], config["request_timeout"])
        self.state = BridgeState(config["max_updates"])
        self.stop_event = threading.Event()
        self.poller = None
        self.poll_lock = threading.Lock()
        self.greeted_chats = {}
        self.last_poem_by_chat = {}
        self.processed_callbacks = {}

    def start(self):
        self.poller = threading.Thread(target=self._run, daemon=True)
        self.poller.start()

    def _run(self):
        try:
            bot = self.client.get_me()
            self.state.set_bot(bot.get("bot") or bot)
            self.state.set_connected(True)
            self.configure_webhook()
        except Exception as exc:
            self.state.set_connected(False, sanitize(exc, self.config["rubika_bot_token"]))
        self._poll_loop()

    def configure_webhook(self):
        webhook_url = str(self.config.get("rubika_webhook_url") or "").strip()
        if not webhook_url:
            self.state.set_webhook_status(False, "webhook URL is not configured")
            return False
        try:
            self.client.update_bot_endpoint(webhook_url, "ReceiveInlineMessage")
        except Exception as exc:
            self.state.set_webhook_status(
                False, sanitize(exc, self.config["rubika_bot_token"])
            )
            return False
        self.state.set_webhook_status(True)
        return True

    def handle_webhook(self, payload):
        if not isinstance(payload, dict):
            raise RequestError(400, "INVALID_WEBHOOK_PAYLOAD")
        inline_message = payload.get("inline_message") or payload
        if not isinstance(inline_message, dict):
            raise RequestError(400, "INVALID_INLINE_MESSAGE")

        chat_id = str(inline_message.get("chat_id") or "").strip()
        message_id = str(inline_message.get("message_id") or "").strip()
        if not chat_id or not message_id:
            raise RequestError(400, "INVALID_INLINE_MESSAGE")

        aux_data = inline_message.get("aux_data") or {}
        if not isinstance(aux_data, dict):
            aux_data = {}
        update = {
            "type": "NewMessage",
            "chat_id": chat_id,
            "update_time": int(time.time()),
            "new_message": {
                "message_id": message_id,
                "text": str(inline_message.get("text") or ""),
                "aux_data": aux_data,
            },
        }
        self.state.record_webhook()
        self.state.add_updates([update])
        self._maybe_greet([update])
        return {"ok": True}

    def stop(self):
        self.stop_event.set()
        if self.poller:
            self.poller.join(timeout=5)

    def _poll_loop(self):
        while not self.stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                self.state.set_poll_result(False, sanitize(exc, self.config["rubika_bot_token"]))
            self.stop_event.wait(self.config["poll_interval"])

    def poll_once(self):
        with self.poll_lock:
            try:
                data = self.client.get_updates(self.state.get_offset(), self.config["poll_limit"])
                updates = data.get("updates") or []
                self.state.add_updates(updates)
                next_offset = data.get("next_offset_id")
                if next_offset:
                    self.state.set_offset(next_offset)
                self.state.set_poll_result(True)
                self._maybe_greet(updates)
                return len(updates)
            except Exception as exc:
                self.state.set_poll_result(False, sanitize(exc, self.config["rubika_bot_token"]))
                raise

    def _maybe_greet(self, updates):
        now = time.time()
        for update in updates:
            if not isinstance(update, dict):
                continue
            chat_id = str(update.get("chat_id") or "").strip()
            if not chat_id:
                continue

            update_type = update.get("type")
            message = update.get("new_message")
            if not isinstance(message, dict):
                if update_type == "NewMessage":
                    continue
                message = {}
            button_id = str((message.get("aux_data") or {}).get("button_id") or "").strip()
            if update_type == "NewMessage" and button_id == "poem_next":
                self._handle_next_poem(update, chat_id, message, now)
                continue

            is_start = update_type == "StartedBot"
            if update_type == "NewMessage":
                text = str(message.get("text") or "").strip()
                is_start = text == "/start" or text.startswith("/start ") or text.startswith("/start@")
            if not is_start:
                continue

            try:
                event_time = int(update.get("update_time") or 0)
            except (TypeError, ValueError):
                event_time = 0
            if not event_time or abs(now - event_time) > 600:
                continue

            last_greeting = self.greeted_chats.get(chat_id, 0)
            if last_greeting and now - last_greeting < 15:
                continue

            last_poem_index = self.last_poem_by_chat.get(chat_id, -1)
            poem_choices = [
                (index, poem)
                for index, poem in enumerate(POEMS)
                if index != last_poem_index
            ]
            poem_index, poem = random.choice(poem_choices)
            greeting = self._format_poem(poem)

            self.greeted_chats[chat_id] = now
            try:
                self.client.send_message(chat_id, greeting, self._poem_keypad(poem))
            except RubikaAPIError as exc:
                if not exc.is_keypad_rejection():
                    print(
                        f"{utc_now()} Greeting API rejected for {chat_id}: "
                        f"{sanitize(exc, self.config['rubika_bot_token'])}",
                        flush=True,
                    )
                    continue
                print(
                    f"{utc_now()} Greeting keypad rejected for {chat_id}: "
                    f"{sanitize(exc, self.config['rubika_bot_token'])}",
                    flush=True,
                )
                try:
                    self.client.send_message(chat_id, greeting)
                except Exception as fallback_exc:
                    print(
                        f"{utc_now()} Greeting fallback failed for {chat_id}: "
                        f"{sanitize(fallback_exc, self.config['rubika_bot_token'])}",
                        flush=True,
                    )
                    continue
            except Exception as exc:
                print(
                    f"{utc_now()} Greeting failed for {chat_id}: "
                    f"{sanitize(exc, self.config['rubika_bot_token'])}",
                    flush=True,
                )
                continue

            self.last_poem_by_chat[chat_id] = poem_index
            self.state.record_greeting()

    def _handle_next_poem(self, update, chat_id, message, now):
        try:
            event_time = int(update.get("update_time") or 0)
        except (TypeError, ValueError):
            event_time = 0
        if not event_time or abs(now - event_time) > 600:
            return

        message_id = str(message.get("message_id") or "").strip()
        callback_key = f"{chat_id}:{message_id}:poem_next"
        if callback_key in self.processed_callbacks:
            return
        self.processed_callbacks[callback_key] = None
        if len(self.processed_callbacks) > 500:
            self.processed_callbacks.pop(next(iter(self.processed_callbacks)))

        last_poem_index = self.last_poem_by_chat.get(chat_id, -1)
        poem_index = (last_poem_index + 1) % len(POEMS)
        poem = POEMS[poem_index]
        text = self._format_poem(poem)
        try:
            self.client.send_message(chat_id, text, self._poem_keypad(poem))
        except RubikaAPIError as exc:
            if not exc.is_keypad_rejection():
                print(
                    f"{utc_now()} Next poem API rejected for {chat_id}: "
                    f"{sanitize(exc, self.config['rubika_bot_token'])}",
                    flush=True,
                )
                return
            print(
                f"{utc_now()} Next poem keypad rejected for {chat_id}: "
                f"{sanitize(exc, self.config['rubika_bot_token'])}",
                flush=True,
            )
            try:
                self.client.send_message(chat_id, text)
            except Exception as fallback_exc:
                print(
                    f"{utc_now()} Next poem fallback failed for {chat_id}: "
                    f"{sanitize(fallback_exc, self.config['rubika_bot_token'])}",
                    flush=True,
                )
                return
        except Exception as exc:
            print(
                f"{utc_now()} Next poem failed for {chat_id}: "
                f"{sanitize(exc, self.config['rubika_bot_token'])}",
                flush=True,
            )
            return

        self.last_poem_by_chat[chat_id] = poem_index

    def _format_poem(self, poem):
        return (
            f"{poem['text']}\n\n"
            f"— {poem['poet']}\n\n"
            f"معنی:\n{poem['meaning']}\n\n"
            f"ادامهٔ شعر:\n{poem['url']}"
        )

    def _poem_keypad(self, poem):
        return {
            "rows": [
                {
                    "buttons": [
                        {"id": "poem_next", "type": "Simple", "button_text": "بیت بعدی"},
                        {
                            "id": "poem_link",
                            "type": "Link",
                            "button_text": "ادامهٔ شعر",
                            "button_url": poem["url"],
                        },
                    ]
                }
            ],
        }

    def send_text(self, body):
        chat_id = str(body.get("chat_id") or "").strip()
        text = str(body.get("text") or "").strip()
        request_id = str(body.get("request_id") or "").strip()
        confirm = body.get("confirm") is True
        if not chat_id or len(chat_id) > 128:
            raise RequestError(400, "INVALID_CHAT_ID")
        if not text or len(text) > 4000:
            raise RequestError(400, "INVALID_TEXT")
        if not request_id or not (8 <= len(request_id) <= 128):
            raise RequestError(400, "INVALID_REQUEST_ID")
        if not confirm:
            return 400, {
                "ok": False,
                "error": "CONFIRMATION_REQUIRED",
                "sent": False,
                "preview": {"chat_id": chat_id, "text_preview": text[:120], "request_id": request_id},
            }
        return self._send_with_dedup(
            request_id,
            lambda: self.client.send_message(chat_id, text),
            {"chat_id": chat_id},
        )

    def send_file(self, body):
        chat_id = str(body.get("chat_id") or "").strip()
        file_name = str(body.get("file_name") or "").strip()
        mime_type = str(body.get("mime_type") or "application/octet-stream").strip()
        caption = str(body.get("caption") or "").strip()
        request_id = str(body.get("request_id") or "").strip()
        confirm = body.get("confirm") is True
        if not chat_id or len(chat_id) > 128:
            raise RequestError(400, "INVALID_CHAT_ID")
        if not file_name or len(file_name) > 180:
            raise RequestError(400, "INVALID_FILE_NAME")
        if not mime_type or len(mime_type) > 255 or "\r" in mime_type or "\n" in mime_type:
            raise RequestError(400, "INVALID_MIME_TYPE")
        if len(caption) > 4000:
            raise RequestError(400, "INVALID_CAPTION")
        if not request_id or not (8 <= len(request_id) <= 128):
            raise RequestError(400, "INVALID_REQUEST_ID")
        if not confirm:
            return 400, {
                "ok": False,
                "error": "CONFIRMATION_REQUIRED",
                "sent": False,
                "preview": {"chat_id": chat_id, "file_name": file_name, "request_id": request_id},
            }
        try:
            file_bytes = base64.b64decode(str(body.get("base64") or ""), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RequestError(400, "INVALID_BASE64") from exc
        if not file_bytes or len(file_bytes) > 6 * 1024 * 1024:
            raise RequestError(400, "INVALID_FILE_SIZE")

        def upload_and_send():
            file_type = "File"
            if mime_type.startswith("image/"):
                file_type = "Gif" if mime_type == "image/gif" else "Image"
            elif mime_type.startswith("audio/"):
                file_type = "Voice" if mime_type in ("audio/ogg", "audio/opus") else "Music"
            ticket = self.client.request_send_file(file_type)
            upload_url = ticket.get("upload_url")
            if not upload_url:
                raise RuntimeError("Rubika did not return an upload URL")
            uploaded = self.client.upload_file(upload_url, file_bytes, file_name, mime_type)
            file_id = uploaded.get("file_id")
            if not file_id:
                raise RuntimeError("Rubika did not return a file_id")
            return self.client.send_file(chat_id, file_id, caption)

        return self._send_with_dedup(
            request_id,
            upload_and_send,
            {"chat_id": chat_id, "file_name": file_name},
        )

    def _send_with_dedup(self, request_id, operation, meta):
        existing = self.state.begin_request(request_id)
        if existing:
            if existing["state"] == "in_progress":
                return 409, {"ok": False, "error": "REQUEST_IN_PROGRESS", "request_id": request_id}
            payload = dict(existing.get("payload") or {})
            payload["duplicate"] = True
            return existing.get("status") or 200, payload
        try:
            result = operation()
        except Exception as exc:
            payload = {
                "ok": False,
                "error": "SEND_UNCERTAIN",
                "sent": None,
                "delivery": "uncertain",
                "request_id": request_id,
                "message": sanitize(exc, self.config["rubika_bot_token"]),
                **meta,
            }
            self.state.finish_request(request_id, 502, payload)
            return 502, payload
        payload = {
            "ok": True,
            "sent": True,
            "request_id": request_id,
            "result": result,
            **meta,
        }
        self.state.finish_request(request_id, 200, payload)
        return 200, payload


def create_server(app, bridge_token, port):
    owner = app

    class Handler(BaseHTTPRequestHandler):
        server_version = "RubikaBotCloud/1.0"

        def log_message(self, fmt, *args):
            safe_args = tuple(
                str(arg).split("?", 1)[0] if isinstance(arg, str) else arg
                for arg in args
            )
            print(f"{utc_now()} {fmt % safe_args}", flush=True)

        def _send(self, status, payload, content_type="application/json; charset=utf-8"):
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            elif isinstance(payload, str):
                payload = payload.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def _auth(self):
            header = self.headers.get("Authorization", "")
            if not header.lower().startswith("bearer "):
                return False
            provided = header[7:].strip().encode("utf-8")
            expected = bridge_token.encode("utf-8")
            return hmac.compare_digest(provided, expected)

        def _json(self, max_bytes=9 * 1024 * 1024):
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError as exc:
                raise RequestError(400, "INVALID_CONTENT_LENGTH") from exc
            if length <= 0:
                return {}
            if length > max_bytes:
                raise RequestError(413, "PAYLOAD_TOO_LARGE")
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RequestError(400, "INVALID_JSON") from exc
            if not isinstance(payload, dict):
                raise RequestError(400, "INVALID_JSON_OBJECT")
            return payload

        def do_GET(self):
            parsed = urllib_parse.urlparse(self.path)
            if parsed.path == "/health":
                return self._send(200, {"ok": True, "service": "Rubika Bot Cloud", "timestamp": utc_now()})
            if not self._auth():
                return self._send(401, {"ok": False, "error": "UNAUTHORIZED"})
            try:
                if parsed.path == "/status":
                    return self._send(200, owner.state.status())
                if parsed.path == "/updates":
                    try:
                        limit = min(200, max(1, int(urllib_parse.parse_qs(parsed.query).get("limit", ["50"])[0])))
                    except (TypeError, ValueError) as exc:
                        raise RequestError(400, "INVALID_QUERY") from exc
                    return self._send(200, {"ok": True, "updates": owner.state.cached_updates(limit)})
                return self._send(404, {"ok": False, "error": "NOT_FOUND"})
            except RequestError as exc:
                return self._send(exc.status, {"ok": False, "error": exc.error, "message": str(exc)})
            except Exception as exc:
                return self._send(500, {"ok": False, "error": "INTERNAL_ERROR", "message": sanitize(exc, owner.config["rubika_bot_token"])})

        def do_POST(self):
            parsed = urllib_parse.urlparse(self.path)
            path = parsed.path
            if path == "/webhook":
                provided = urllib_parse.parse_qs(parsed.query).get("token", [""])[0]
                expected = str(owner.config.get("webhook_secret") or "")
                if not expected or not hmac.compare_digest(
                    provided.encode("utf-8"), expected.encode("utf-8")
                ):
                    return self._send(401, {"ok": False, "error": "UNAUTHORIZED"})
                try:
                    payload = self._json(64 * 1024)
                    return self._send(200, owner.handle_webhook(payload))
                except RequestError as exc:
                    return self._send(exc.status, {"ok": False, "error": exc.error, "message": str(exc)})
                except Exception as exc:
                    return self._send(500, {"ok": False, "error": "INTERNAL_ERROR", "message": sanitize(exc, owner.config["rubika_bot_token"])})
            if not self._auth():
                return self._send(401, {"ok": False, "error": "UNAUTHORIZED"})
            try:
                if path == "/poll":
                    self._json(1024)
                    count = owner.poll_once()
                    return self._send(200, {"ok": True, "newUpdates": count})
                if path == "/send":
                    status, payload = owner.send_text(self._json(64 * 1024))
                    return self._send(status, payload)
                if path == "/send-file":
                    status, payload = owner.send_file(self._json())
                    return self._send(status, payload)
                return self._send(404, {"ok": False, "error": "NOT_FOUND"})
            except RequestError as exc:
                return self._send(exc.status, {"ok": False, "error": exc.error, "message": str(exc)})
            except Exception as exc:
                return self._send(500, {"ok": False, "error": "INTERNAL_ERROR", "message": sanitize(exc, owner.config["rubika_bot_token"])})

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    return server


def load_config():
    token = os.environ.get("RUBIKA_BOT_TOKEN", "").strip()
    bridge_token = os.environ.get("BRIDGE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("RUBIKA_BOT_TOKEN is required")
    if not bridge_token:
        raise RuntimeError("BRIDGE_TOKEN is required")
    if len(bridge_token) < 32:
        raise RuntimeError("BRIDGE_TOKEN must be at least 32 characters")

    public_base_url = os.environ.get(
        "RUBIKA_PUBLIC_BASE_URL",
        "https://rubikaadabyarbot-production.up.railway.app",
    ).strip().rstrip("/")
    webhook_secret = os.environ.get("WEBHOOK_SECRET", "").strip() or hashlib.sha256(
        f"{bridge_token}:rubika-webhook".encode("utf-8")
    ).hexdigest()
    webhook_url = os.environ.get("RUBIKA_WEBHOOK_URL", "").strip()
    if not webhook_url:
        webhook_url = (
            f"{public_base_url}/webhook?token={urllib_parse.quote(webhook_secret, safe='')}"
        )

    def env_int(name, default, minimum, maximum):
        raw = os.environ.get(name, str(default))
        try:
            value = int(raw)
        except ValueError as exc:
            raise RuntimeError(f"{name} must be an integer") from exc
        if not minimum <= value <= maximum:
            raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
        return value

    return {
        "rubika_bot_token": token,
        "bridge_token": bridge_token,
        "port": env_int("PORT", 8080, 1, 65535),
        "poll_interval": env_int("POLL_INTERVAL", 4, 1, 3600),
        "poll_limit": env_int("POLL_LIMIT", 20, 1, 100),
        "request_timeout": env_int("REQUEST_TIMEOUT", 25, 1, 120),
        "max_updates": env_int("MAX_UPDATES", 200, 1, 5000),
        "rubika_api_base": os.environ.get("RUBIKA_API_BASE", "https://botapi.rubika.ir/v3"),
        "rubika_webhook_url": webhook_url,
        "webhook_secret": webhook_secret,
    }


def main():
    config = load_config()
    app = BridgeApp(config)
    server = create_server(app, config["bridge_token"], config["port"])
    app.start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"{utc_now()} Rubika Bot Cloud listening on port {config['port']}", flush=True)

    def shutdown(*_args):
        app.stop()
        server.shutdown()
        server.server_close()

    signal.signal(signal.SIGTERM, lambda *_args: threading.Thread(target=shutdown, daemon=True).start())
    signal.signal(signal.SIGINT, lambda *_args: threading.Thread(target=shutdown, daemon=True).start())
    try:
        while True:
            time.sleep(3600)
    finally:
        app.stop()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()

