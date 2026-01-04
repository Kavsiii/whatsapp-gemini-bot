import asyncio
import unittest
from urllib.parse import urlencode
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from twilio.request_validator import RequestValidator

from server import create_app
from settings import Settings

ALICE = "whatsapp:+15550100001"
BOB = "whatsapp:+15550100002"
SANDBOX = "whatsapp:+15550100003"
SETTINGS = Settings(
    "AC" + "0" * 32, "fixture-token", "https://dev.invalid/webhook", SANDBOX,
    frozenset({ALICE, BOB}), "fixture-key", "gemini-fixture",
)


def delivery(number=1, *, sender=ALICE, body="hello", sign_url=None, **extra):
    form = {
        "AccountSid": SETTINGS.account_sid, "MessageSid": f"SM{number:032x}",
        "From": sender, "To": SANDBOX, "Body": body, "NumMedia": "0", "SmsStatus": "received",
    } | extra
    validator = RequestValidator(SETTINGS.auth_token)
    return {
        "content": urlencode(form),
        "headers": {
            "content-type": "application/x-www-form-urlencoded",
            "X-Twilio-Signature": validator.compute_signature(sign_url or SETTINGS.webhook_url, form),
        },
    }


def reply(response):
    return ElementTree.fromstring(response.text).findtext("Message")


class WebhookTest(unittest.TestCase):
    def test_signed_reply_with_context_and_clear(self):
        histories = []

        async def provider(text, turns):
            histories.append(turns)
            return f"heard <{text}>"

        with TestClient(create_app(SETTINGS, provider)) as client:
            first = client.post("/webhook", **delivery())
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(reply(first), "heard <hello>")
            self.assertIsNone(reply(client.post("/webhook", **delivery())))
            self.assertEqual(reply(client.post("/webhook", **delivery(2, body="and again"))), "heard <and again>")
            client.post("/webhook", **delivery(3, sender=BOB))
            self.assertEqual(reply(client.post("/webhook", **delivery(4, body="/clear"))), "Conversation cleared.")
            client.post("/webhook", **delivery(5))
            self.assertEqual(histories, [(), (("hello", "heard <hello>"),), (), ()])

    def test_signature_url_and_sender_are_checked(self):
        async def provider(*_):
            self.fail("Rejected webhook reached the provider.")

        with TestClient(create_app(SETTINGS, provider)) as client:
            for kwargs, status in [
                ({"sign_url": "https://other.invalid/webhook"}, 403),
                ({"sender": "whatsapp:+15550109999"}, 403),
                ({"AccountSid": "AC" + "1" * 32}, 403),
                ({"To": ALICE}, 403),
                ({"NumMedia": "1"}, 422),
                ({"SmsStatus": "delivered"}, 422),
                ({"body": "\x00"}, 422),
            ]:
                self.assertEqual(client.post("/webhook", **delivery(**kwargs)).status_code, status)
            self.assertEqual(client.post("/webhook?wrong=yes", **delivery()).status_code, 403)
            self.assertEqual(client.post("/webhook/", **delivery()).status_code, 404)
            self.assertEqual(client.get("/docs").status_code, 404)

    def test_failed_call_is_retryable_and_does_not_save_history(self):
        histories = []

        async def provider(text, turns):
            histories.append(turns)
            if len(histories) == 1:
                raise RuntimeError("synthetic outage")
            return text

        with TestClient(create_app(SETTINGS, provider)) as client:
            failed = client.post("/webhook", **delivery())
            self.assertEqual(failed.status_code, 502)
            self.assertNotIn("synthetic outage", failed.text)
            self.assertEqual(reply(client.post("/webhook", **delivery())), "hello")
            self.assertEqual(histories, [(), ()])


class ConcurrentTest(unittest.IsolatedAsyncioTestCase):
    async def test_active_delivery_is_deduplicated(self):
        entered = asyncio.Event()
        release = asyncio.Event()

        async def provider(text, _):
            entered.set()
            await release.wait()
            return text

        app = create_app(SETTINGS, provider)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            incoming = asyncio.create_task(client.post("/webhook", **delivery()))
            await asyncio.wait_for(entered.wait(), timeout=2)
            try:
                duplicate = await asyncio.wait_for(client.post("/webhook", **delivery()), timeout=1)
                self.assertEqual(duplicate.status_code, 200)
                self.assertIsNone(reply(duplicate))
            finally:
                release.set()
                original = await incoming
            self.assertEqual(reply(original), "hello")
