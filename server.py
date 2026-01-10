import asyncio
import logging
import re
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from starlette.datastructures import FormData
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from gemini import Gemini, clean_text
from sessions import Sessions
from settings import Settings, chat_id

MAX_FORM_BYTES = 16 * 1024
EVENT = re.compile(r"(?:SM|MM)[0-9a-fA-F]{32}")
log = logging.getLogger(__name__)


def twiml(reply=""):
    response = MessagingResponse()
    if reply:
        response.message(reply)
    return Response(str(response), media_type="application/xml")


def create_app(settings=None, provider=None):
    settings = settings or Settings.from_env()
    provider = provider or Gemini(settings.gemini_key, settings.gemini_model)
    validator = RequestValidator(settings.auth_token)
    sessions = Sessions()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.post("/webhook")
    async def webhook(request: Request):
        if request.url.query:
            raise HTTPException(403, "Unexpected webhook URL.")
        media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media != "application/x-www-form-urlencoded":
            raise HTTPException(415, "Send a URL-encoded Twilio form.")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_FORM_BYTES:
                raise HTTPException(413, "Webhook form is too large.")
            payload.extend(chunk)
        try:
            pairs = parse_qsl(payload.decode("utf-8"), keep_blank_values=True, errors="strict", max_num_fields=60)
        except (ValueError, UnicodeError) as exc:
            raise HTTPException(400, "Malformed webhook form.") from exc
        form = FormData(pairs)
        signature = request.headers.get("X-Twilio-Signature", "")
        if not signature or not validator.validate(settings.webhook_url, form, signature):
            raise HTTPException(403, "Invalid Twilio signature.")
        if len(form) != len(pairs):
            raise HTTPException(422, "Duplicate form fields.")
        if form.get("AccountSid") != settings.account_sid:
            raise HTTPException(403, "Sandbox account is not authorized.")
        try:
            from_value, to_value = form.get("From", ""), form.get("To", "")
            if not all(value.lower().startswith("whatsapp:") for value in (from_value, to_value)):
                raise ValueError
            sender = chat_id(from_value)
            recipient = chat_id(to_value)
        except ValueError as exc:
            raise HTTPException(422, "Expected a WhatsApp sender and recipient.") from exc
        if recipient != settings.sandbox_number or sender not in settings.allowed_senders:
            raise HTTPException(403, "Sandbox sender or recipient is not authorized.")
        body = form.get("Body", "")
        text = clean_text(body, 1600)
        sid = form.get("MessageSid", "")
        if (not EVENT.fullmatch(sid) or not text or len(body) > 1600
                or form.get("NumMedia", "0") != "0" or form.get("SmsStatus", "received") != "received"):
            raise HTTPException(422, "Expected an incoming WhatsApp text message.")

        event = sid.casefold()
        try:
            if not sessions.reserve(event):
                return twiml()
        except OverflowError as exc:
            raise HTTPException(503, "The webhook is busy. Retry later.") from exc

        delivered = False
        try:
            async with asyncio.timeout(10):
                async with sessions.lock(sender):
                    if text.casefold() == "/clear":
                        sessions.clear(sender)
                        reply = "Conversation cleared."
                    else:
                        reply = clean_text(await provider(text, sessions.recent(sender)), 1400)
                        if not reply:
                            raise RuntimeError("Gemini did not return a text reply.")
                    response = twiml(reply)
                    if text.casefold() != "/clear":
                        sessions.save(sender, text, reply)
                    delivered = True
                    return response
        except (RuntimeError, TimeoutError) as exc:
            log.warning("WhatsApp reply generation failed (%s).", type(exc).__name__)
            raise HTTPException(502, "Reply provider unavailable. Retry later.") from exc
        finally:
            sessions.finish(event, delivered)

    return app
