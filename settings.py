import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from dotenv import load_dotenv

PHONE = re.compile(r"\+[1-9][0-9]{7,14}")


def chat_id(value):
    value = value.strip().lower().removeprefix("whatsapp:")
    if not PHONE.fullmatch(value):
        raise ValueError("Use WhatsApp numbers in international +countrycode format.")
    return "whatsapp:" + value


@dataclass(frozen=True)
class Settings:
    account_sid: str
    auth_token: str
    webhook_url: str
    sandbox_number: str
    allowed_senders: frozenset[str]
    gemini_key: str
    gemini_model: str

    @classmethod
    def from_env(cls):
        load_dotenv()
        names = (
            "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WEBHOOK_URL", "TWILIO_SANDBOX_NUMBER",
            "WHATSAPP_ALLOWED_SENDERS", "GEMINI_API_KEY", "GEMINI_MODEL",
        )
        values = {name: os.environ.get(name, "").strip() for name in names}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise ValueError("Set these sandbox settings: " + ", ".join(missing))
        url = urlsplit(values["TWILIO_WEBHOOK_URL"])
        if (url.scheme != "https" or not url.hostname or url.path != "/webhook"
                or url.query or url.fragment or url.username is not None):
            raise ValueError("TWILIO_WEBHOOK_URL must be the public HTTPS URL ending in /webhook.")
        if not re.fullmatch(r"AC[0-9a-fA-F]{32}", values["TWILIO_ACCOUNT_SID"]):
            raise ValueError("TWILIO_ACCOUNT_SID must be an account SID.")
        if not re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]*", values["GEMINI_MODEL"]):
            raise ValueError("GEMINI_MODEL must be a Gemini model ID.")
        return cls(
            values["TWILIO_ACCOUNT_SID"], values["TWILIO_AUTH_TOKEN"], values["TWILIO_WEBHOOK_URL"],
            chat_id(values["TWILIO_SANDBOX_NUMBER"]),
            frozenset(chat_id(value) for value in values["WHATSAPP_ALLOWED_SENDERS"].split(",")),
            values["GEMINI_API_KEY"], values["GEMINI_MODEL"],
        )
