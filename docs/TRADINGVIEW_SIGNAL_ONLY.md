# TradingView Signal-Only Integration

This integration accepts TradingView Pine alerts, validates and deduplicates them,
stores a bounded event feed in Redis, and optionally sends Telegram notifications.
It does not place, modify, or close broker orders.

## Components

- `tradingview/AJAY_TradingView_Signal_Bridge.pine`: Pine v6 transport adapter.
- `tradingview_webhook.py`: webhook receiver, schema validation, Redis event store,
  and read-only event API.
- `tests/test_tradingview_webhook.py`: deterministic validation and security tests.

## Safety boundary

- No MT4/MT5/broker connector is imported by this module.
- Every response includes `execution: DISABLED`.
- The Pine demo EMA signal input defaults to disabled. Do not enable it as a
  substitute for the approved AJAY signal conditions.
- Only confirmed bar-close events are accepted.
- No payload field can request an order or specify a broker account.
- The existing `pipeline_run.py` live-mode path is outside this integration and
  must not be used as a webhook consumer.

## Setup

1. Copy `.env.example` to a private `.env`.
2. Generate two independent random secrets, each at least 32 characters:
   `TRADINGVIEW_WEBHOOK_SECRET` and `AJAY_READ_API_KEY`.
3. Configure Redis and confirm it is reachable.
4. Install dependencies with `pip install -r requirements.txt`.
5. Start the service with `python tradingview_webhook.py`.
6. Keep it bound to localhost and expose it through a TLS reverse proxy. Do not
   expose the Python HTTP server directly to the public internet.

Example secret generation:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The TradingView webhook URL is:

```text
https://YOUR_DOMAIN/webhook/tradingview/YOUR_TRADINGVIEW_WEBHOOK_SECRET
```

The secret is in the URL path because TradingView webhook alerts do not provide a
general custom-header configuration. The receiver deliberately suppresses request
path logging. The reverse proxy must also redact this path from access logs.

## TradingView setup

1. Open the Pine file in TradingView's Pine Editor.
2. Replace `longSignal` and `shortSignal` with the reviewed, confirmed AJAY
   signal booleans. Keep the demo EMA input disabled.
3. Add the indicator to the chart.
4. Create an alert and select **Any alert() function call**.
5. Paste the HTTPS webhook URL above into the alert's Webhook URL field.
6. Set the alert message only through the Pine `alert()` payload. Do not place
   credentials or broker details in the message.
7. Start with one instrument in a paper/staging environment. Verify the event
   appears in the read-only API before creating the remaining alert instances.

## Supported symbols

The receiver allows these normalized symbols:

- Gold: XAUUSD
- Forex: EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD, EURJPY, GBPJPY
- Crypto: BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT

TradingView chart provider prefixes are removed before allowlist validation.
Confirm the final instrument mapping against the actual chart feed.

## API

Health check:

```http
GET /health
```

Read latest events (read-only; bearer key required):

```http
GET /events
Authorization: Bearer YOUR_AJAY_READ_API_KEY
```

Webhook POST:

```http
POST /webhook/tradingview/YOUR_TRADINGVIEW_WEBHOOK_SECRET
Content-Type: application/json
```

The receiver returns quickly after validating and storing the event. Duplicate
event IDs return `status: duplicate`. Invalid, stale, unconfirmed, unsupported,
or unauthorized events are rejected.

## Notifications

If both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set, accepted events
are sent to Telegram as review-only signals. Telegram failures do not discard the
stored event. Do not expose the bot token in Pine Script, TradingView alert
messages, source control, or logs.

ChatGPT can retrieve events through a separately configured read-only MCP/API
connector to `GET /events`. This repository change does not create that external
ChatGPT connector automatically.

## Tests

Run focused tests:

```bash
python -m unittest tests.test_tradingview_webhook -v
```

Run the repository suite:

```bash
pytest -v --cov=. --cov-report=xml
```

## Production hardening still required

- Terminate TLS at a maintained reverse proxy.
- Configure TradingView's published webhook source IP allowlist at the edge.
- Redact webhook path secrets from reverse-proxy logs and monitoring.
- Restrict Redis to private networking and require authentication.
- Use a dedicated Redis ACL/user and dedicated key prefix for this service.
- Add alerting for webhook failures, Redis outages, and notification delivery.
- Validate Pine compilation and a real TradingView test alert before rollout.

This integration is signal-only. Live execution requires a separate explicit
authorization and a separately reviewed execution design.
