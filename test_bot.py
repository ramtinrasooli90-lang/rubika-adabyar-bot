import base64
import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib import error as urllib_error
from urllib import request as urllib_request

from bot import POEMS, BridgeApp, RubikaAPIError, create_server, load_config


class FakeRubikaClient:
    def __init__(self):
        self.updates = []
        self.next_offset_id = ""
        self.sent_messages = []
        self.sent_keypads = []
        self.sent_files = []
        self.requested_file_types = []
        self.uploaded_files = []
        self.send_attempts = 0
        self.fail_send = False
        self.fail_keypad_send = False
        self.fail_api_send = False
        self.endpoint_updates = []

    def get_me(self):
        return {"bot": {"bot_id": "bot-1", "bot_username": "TestBot"}}

    def get_updates(self, offset_id, limit):
        return {"updates": self.updates[:limit], "next_offset_id": self.next_offset_id}

    def send_message(self, chat_id, text, inline_keypad=None):
        self.send_attempts += 1
        if self.fail_send:
            raise RuntimeError("simulated send failure")
        if self.fail_api_send:
            raise RubikaAPIError("RATE_LIMIT")
        if self.fail_keypad_send and inline_keypad:
            raise RubikaAPIError("simulated keypad rejection")
        self.sent_messages.append((chat_id, text))
        self.sent_keypads.append(inline_keypad)
        return {"message_id": "message-1"}

    def request_send_file(self, file_type):
        self.requested_file_types.append(file_type)
        return {"upload_url": "https://upload.example.test/file"}

    def upload_file(self, upload_url, file_bytes, file_name, mime_type):
        self.uploaded_files.append((upload_url, file_bytes, file_name, mime_type))
        return {"file_id": "file-1"}

    def send_file(self, chat_id, file_id, text=""):
        self.sent_files.append((chat_id, file_id, text))
        return {"message_id": "file-message-1"}

    def update_bot_endpoint(self, url, endpoint_type):
        self.endpoint_updates.append((url, endpoint_type))
        return {}


def make_app():
    config = {
        "rubika_bot_token": "test-rubika-token",
        "bridge_token": "test-bridge-token",
        "port": 8080,
        "poll_interval": 1,
        "poll_limit": 20,
        "request_timeout": 5,
        "max_updates": 200,
        "rubika_api_base": "https://botapi.rubika.ir/v3",
        "rubika_webhook_url": "https://example.test/webhook?token=test-secret",
        "webhook_secret": "test-secret",
    }
    app = BridgeApp(config)
    app.client = FakeRubikaClient()
    return app


class BridgeLogicTests(unittest.TestCase):
    def test_poem_library_has_twelve_poems_from_nine_poets_with_direct_links(self):
        self.assertEqual(len(POEMS), 12)
        self.assertEqual(len({poem["poet"] for poem in POEMS}), 9)
        for poem in POEMS:
            with self.subTest(poet=poem["poet"]):
                self.assertTrue(poem["url"].startswith("https://ganjoor.net/"))
                self.assertNotIn("/search?", poem["url"])
                self.assertNotIn("?", poem["url"])

    def test_send_requires_confirmation(self):
        app = make_app()
        status, payload = app.send_text(
            {"chat_id": "chat-1", "text": "hello", "request_id": "request-0001"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "CONFIRMATION_REQUIRED")
        self.assertEqual(app.client.sent_messages, [])

    def test_confirmed_send_is_deduplicated(self):
        app = make_app()
        body = {
            "chat_id": "chat-1",
            "text": "hello",
            "request_id": "request-0001",
            "confirm": True,
        }
        first_status, first_payload = app.send_text(body)
        second_status, second_payload = app.send_text(body)
        self.assertEqual(first_status, 200)
        self.assertTrue(first_payload["sent"])
        self.assertEqual(second_status, 200)
        self.assertTrue(second_payload["duplicate"])
        self.assertEqual(app.client.sent_messages, [("chat-1", "hello")])

    def test_send_failure_is_reported_as_uncertain(self):
        app = make_app()
        app.client.fail_send = True
        status, payload = app.send_text(
            {
                "chat_id": "chat-1",
                "text": "hello",
                "request_id": "request-0001",
                "confirm": True,
            }
        )
        self.assertEqual(status, 502)
        self.assertEqual(payload["error"], "SEND_UNCERTAIN")
        self.assertIsNone(payload["sent"])
        self.assertEqual(payload["delivery"], "uncertain")

    def test_poll_caches_updates_and_advances_offset(self):
        app = make_app()
        app.client.updates = [{"type": "NewMessage", "text": "/start"}]
        app.client.next_offset_id = "offset-2"
        self.assertEqual(app.poll_once(), 1)
        self.assertEqual(app.state.get_offset(), "offset-2")
        self.assertEqual(app.state.cached_updates(10)[0]["text"], "/start")
        self.assertTrue(app.state.status()["connected"])
        self.assertNotEqual(app.state.status()["lastPollAt"], "")

    def test_started_bot_receives_one_greeting_with_poem_and_meaning(self):
        app = make_app()
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": int(time.time())}
        ]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)
        chat_id, text = app.client.sent_messages[0]
        self.assertEqual(chat_id, "chat-1")
        self.assertNotIn("سلام", text)
        self.assertNotIn("از 12", text)
        self.assertIn("معنی:", text)
        keypad = app.client.sent_keypads[0]
        buttons = keypad["rows"][0]["buttons"]
        self.assertEqual(set(keypad), {"rows"})
        self.assertEqual(buttons[0]["id"], "poem_next")
        self.assertEqual(buttons[0]["button_text"], "بیت بعدی")
        self.assertEqual(buttons[1]["type"], "Link")
        self.assertTrue(buttons[1]["button_url"].startswith("https://"))
        self.assertNotIn("/search?", buttons[1]["button_url"])
        self.assertEqual(
            buttons[1]["button_url"],
            POEMS[app.last_poem_by_chat["chat-1"]]["url"],
        )
        self.assertEqual(app.state.status()["greetingsSent"], 1)

    def test_next_poem_button_sends_following_poem_with_link(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": now}
        ]
        app.poll_once()
        first_text = app.client.sent_messages[0][1]

        app.client.updates = [
            {
                "type": "NewMessage",
                "chat_id": "chat-1",
                "update_time": int(time.time()),
                "new_message": {
                    "message_id": "callback-1",
                    "text": "",
                    "aux_data": {"button_id": "poem_next"},
                },
            }
        ]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 2)
        second_text = app.client.sent_messages[1][1]
        self.assertNotEqual(first_text, second_text)
        self.assertNotIn("از 12", second_text)
        self.assertEqual(app.client.sent_keypads[1]["rows"][0]["buttons"][0]["button_text"], "بیت بعدی")

    def test_configure_webhook_registers_inline_endpoint(self):
        app = make_app()
        self.assertTrue(app.configure_webhook())
        self.assertEqual(
            app.client.endpoint_updates,
            [("https://example.test/webhook?token=test-secret", "ReceiveInlineMessage")],
        )
        self.assertTrue(app.state.status()["webhookConfigured"])

    def test_inline_webhook_sends_next_poem(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": now}
        ]
        app.poll_once()
        result = app.handle_webhook({
            "sender_id": "user-1",
            "chat_id": "chat-1",
            "message_id": "original-message-1",
            "text": "",
            "aux_data": {"button_id": "poem_next"},
        })
        self.assertTrue(result["ok"])
        self.assertEqual(len(app.client.sent_messages), 2)
        self.assertEqual(app.state.status()["webhookEvents"], 1)
        self.assertTrue(app.state.status()["lastWebhookAt"])

    def test_keypad_failure_falls_back_to_plain_message_with_link(self):
        app = make_app()
        app.client.fail_keypad_send = True
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": int(time.time())}
        ]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)
        self.assertIn("ادامهٔ شعر:", app.client.sent_messages[0][1])
        self.assertIn("https://ganjoor.net/", app.client.sent_messages[0][1])
        self.assertEqual(app.client.sent_keypads, [None])
        self.assertEqual(app.state.status()["greetingsSent"], 1)

    def test_general_api_error_does_not_trigger_fallback(self):
        app = make_app()
        app.client.fail_api_send = True
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": int(time.time())}
        ]
        app.poll_once()
        self.assertEqual(app.client.sent_messages, [])
        self.assertEqual(app.client.send_attempts, 1)
        self.assertEqual(app.state.status()["greetingsSent"], 0)

    def test_duplicate_next_poem_callback_sends_only_once(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": now}
        ]
        app.poll_once()
        callback = {
            "type": "NewMessage",
            "chat_id": "chat-1",
            "update_time": int(time.time()),
            "new_message": {
                "message_id": "callback-duplicate",
                "text": "",
                "aux_data": {"button_id": "poem_next"},
            },
        }
        app.client.updates = [callback]
        app.poll_once()
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 2)

    def test_uncertain_next_poem_failure_is_not_retried(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": now}
        ]
        app.poll_once()
        app.client.fail_send = True
        callback = {
            "type": "NewMessage",
            "chat_id": "chat-1",
            "update_time": int(time.time()),
            "new_message": {
                "message_id": "callback-uncertain",
                "text": "",
                "aux_data": {"button_id": "poem_next"},
            },
        }
        app.client.updates = [callback]
        app.poll_once()
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)
        self.assertEqual(app.client.send_attempts, 2)

    def test_old_next_poem_callback_is_ignored(self):
        app = make_app()
        app.client.updates = [
            {
                "type": "NewMessage",
                "chat_id": "chat-1",
                "update_time": int(time.time()) - 3600,
                "new_message": {
                    "message_id": "callback-old",
                    "text": "",
                    "aux_data": {"button_id": "poem_next"},
                },
            }
        ]
        app.poll_once()
        self.assertEqual(app.client.sent_messages, [])

    def test_duplicate_start_events_do_not_send_two_greetings(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [
            {"type": "StartedBot", "chat_id": "chat-1", "update_time": now},
            {
                "type": "NewMessage",
                "chat_id": "chat-1",
                "update_time": now,
                "new_message": {"text": "/start"},
            },
        ]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)

    def test_old_start_event_is_ignored(self):
        app = make_app()
        app.client.updates = [
            {
                "type": "StartedBot",
                "chat_id": "chat-1",
                "update_time": int(time.time()) - 3600,
            }
        ]
        app.poll_once()
        self.assertEqual(app.client.sent_messages, [])

    def test_start_message_greets_and_status_records_time(self):
        app = make_app()
        app.client.updates = [{
            "type": "NewMessage", "chat_id": "chat-1",
            "update_time": int(time.time()), "new_message": {"text": "/start"},
        }]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)
        self.assertEqual(app.state.status()["greetingsSent"], 1)
        self.assertTrue(app.state.status()["lastGreetingAt"])

    def test_paired_events_across_polls_are_deduplicated(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [{"type": "StartedBot", "chat_id": "chat-1", "update_time": now}]
        app.poll_once()
        app.client.updates = [{
            "type": "NewMessage", "chat_id": "chat-1", "update_time": now,
            "new_message": {"text": "/start"},
        }]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)

    def test_consecutive_greetings_use_different_poems_per_chat(self):
        app = make_app()
        with patch("bot.time.time", return_value=10000):
            app._maybe_greet([{"type": "StartedBot", "chat_id": "chat-1", "update_time": 10000}])
        with patch("bot.time.time", return_value=10016):
            app._maybe_greet([{"type": "StartedBot", "chat_id": "chat-1", "update_time": 10016}])
        self.assertEqual(len(app.client.sent_messages), 2)
        self.assertNotEqual(app.client.sent_messages[0][1], app.client.sent_messages[1][1])

    def test_uncertain_greeting_failure_does_not_retry_paired_event(self):
        app = make_app()
        app.client.fail_send = True
        now = int(time.time())
        app._maybe_greet([{"type": "StartedBot", "chat_id": "chat-1", "update_time": now}])
        app.client.fail_send = False
        app._maybe_greet([{
            "type": "NewMessage", "chat_id": "chat-1", "update_time": now,
            "new_message": {"text": "/start"},
        }])
        self.assertEqual(app.client.sent_messages, [])
        self.assertEqual(app.state.status()["greetingsSent"], 0)
        self.assertEqual(app.client.send_attempts, 1)

    def test_malformed_update_does_not_block_following_greeting(self):
        app = make_app()
        now = int(time.time())
        app.client.updates = [None, {"type": "NewMessage", "chat_id": "chat-1", "new_message": "bad"},
                              {"type": "StartedBot", "chat_id": "chat-1", "update_time": now}]
        app.poll_once()
        self.assertEqual(len(app.client.sent_messages), 1)

    def test_normal_message_does_not_trigger_greeting(self):
        app = make_app()
        app.client.updates = [
            {
                "type": "NewMessage",
                "chat_id": "chat-1",
                "update_time": int(time.time()),
                "new_message": {"text": "hello"},
            }
        ]
        app.poll_once()
        self.assertEqual(app.client.sent_messages, [])

    def test_file_send_uses_expected_rubika_flow(self):
        app = make_app()
        file_bytes = b"fake-image-bytes"
        status, payload = app.send_file(
            {
                "chat_id": "chat-1",
                "file_name": "test.png",
                "mime_type": "image/png",
                "caption": "caption",
                "base64": base64.b64encode(file_bytes).decode("ascii"),
                "request_id": "request-file-1",
                "confirm": True,
            }
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["sent"])
        self.assertEqual(app.client.requested_file_types, ["Image"])
        self.assertEqual(app.client.uploaded_files[0][1], file_bytes)
        self.assertEqual(app.client.sent_files, [("chat-1", "file-1", "caption")])

    def test_file_send_rejects_invalid_base64(self):
        app = make_app()
        with self.assertRaises(Exception) as context:
            app.send_file(
                {
                    "chat_id": "chat-1",
                    "file_name": "test.png",
                    "base64": "not-valid-base64",
                    "request_id": "request-file-1",
                    "confirm": True,
                }
            )
        self.assertEqual(getattr(context.exception, "error", ""), "INVALID_BASE64")


class HttpApiTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.server = create_server(self.app, "bridge-secret-token", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def call(self, path, method="GET", body=None, authorized=True):
        headers = {}
        data = None
        if authorized:
            headers["Authorization"] = "Bearer bridge-secret-token"
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib_request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib_request.urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib_error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health_is_public(self):
        status, payload = self.call("/health", authorized=False)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

    def test_status_requires_bearer_token(self):
        status, payload = self.call("/status", authorized=False)
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "UNAUTHORIZED")

    def test_status_with_token_reports_cached_updates(self):
        self.app.client.updates = [{"type": "StartedBot"}]
        self.app.poll_once()
        status, payload = self.call("/status")
        self.assertEqual(status, 200)
        self.assertEqual(payload["cachedUpdates"], 1)
        self.assertEqual(payload["greetingsSent"], 0)
        self.assertEqual(payload["lastGreetingAt"], "")

    def test_http_send_requires_confirmation(self):
        status, payload = self.call(
            "/send",
            method="POST",
            body={"chat_id": "chat-1", "text": "hello", "request_id": "request-0001"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "CONFIRMATION_REQUIRED")
        self.assertEqual(self.app.client.sent_messages, [])

    def test_webhook_requires_secret(self):
        status, payload = self.call(
            "/webhook?token=wrong",
            method="POST",
            body={"chat_id": "chat-1", "message_id": "message-1"},
            authorized=False,
        )
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "UNAUTHORIZED")

    def test_webhook_accepts_inline_message(self):
        status, payload = self.call(
            "/webhook?token=test-secret",
            method="POST",
            body={
                "chat_id": "chat-1",
                "message_id": "message-1",
                "text": "",
                "aux_data": {"button_id": "poem_next"},
            },
            authorized=False,
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(self.app.client.sent_messages), 1)
        self.assertEqual(self.app.state.status()["webhookEvents"], 1)


class ConfigTests(unittest.TestCase):
    def test_load_config_requires_tokens(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                load_config()


if __name__ == "__main__":
    unittest.main()

