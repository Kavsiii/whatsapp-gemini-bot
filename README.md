# WhatsApp Gemini bot

A FastAPI webhook for the Twilio WhatsApp Sandbox. A signed text from an approved tester gets a Gemini reply through TwiML. Incoming media and status callbacks are rejected.

## Local setup

Copy `.env.example` to `.env`. Enter the sandbox account SID, its auth token, the sandbox WhatsApp number, and a comma-separated list of consenting test numbers in international format. Set `GEMINI_API_KEY` and `GEMINI_MODEL` to credentials and a model enabled for your account. Keep the file local.

To check Gemini before wiring up Twilio, run this from the project directory.

~~~sh
uv run --python 3.12 python - <<'PY'
import asyncio
import os

from dotenv import load_dotenv
from gemini import Gemini

load_dotenv()
provider = Gemini(os.environ["GEMINI_API_KEY"], os.environ["GEMINI_MODEL"])
print(asyncio.run(provider("Reply with the word hello.", ())))
PY
~~~

Set up a controlled HTTPS tunnel to `127.0.0.1:8000`. Set `TWILIO_WEBHOOK_URL` to the public HTTPS address with the path `/webhook` and start one worker.

~~~sh
uv run --python 3.12 uvicorn server:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
~~~

The application exposes only `POST /webhook`. Set the sandbox's **When a message comes in** field to the exact URL in `TWILIO_WEBHOOK_URL` and select **POST**. Join the sandbox from a phone on your tester list. [Twilio Sandbox setup](https://www.twilio.com/docs/whatsapp/sandbox).

## Test a conversation

Send “My favorite color is blue,” then “What color did I mention?” Expect one reply to each text. Send `/clear` to clear that phone's conversation. Text and recent replies go to Gemini, so use synthetic test messages.

The process keeps up to six complete turns per tester with a one-hour idle timeout. It suppresses duplicate message SIDs for 24 hours or until a restart. A provider failure returns HTTP 502 without a TwiML message and leaves the event eligible for retry. Use one worker for this sandbox. A multi-worker deployment would need a shared session store and delivery ledger.

If a message gets HTTP 403, check the public HTTPS URL character for character, including the path, and confirm the auth token, account, sandbox number, and tester number. HTTP 415 means the request was not sent as a URL-encoded form.

~~~sh
uv run python -m unittest -v
~~~

The tests sign synthetic requests, exercise retries and sender isolation, and replace Gemini with a local fixture.
