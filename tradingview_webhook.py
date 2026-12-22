"""Signal-only TradingView webhook ingress.

The webhook accepts validated market events and exposes read-only event retrieval.
There is deliberately no broker or order-placement integration in this module.
"""
from __future__ import annotations

import hmac
import json
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlsplit


SCHEMA = "ajay.tv.signal.v1"
ALLOWED_SYMBOLS = frozenset(
    {
        "XAUUSD",
        "EURUSD",
        "GBPUSD",
        "USDJPY",
        "AUDUSD",
        "USDCAD",
        "USDCHF",
        "NZDUSD",
        "EURJPY",
        "GBPJPY",
        "BTCUSDT",
        "ETHUSDT",
        "SOLUSDT",
        "BNBUSDT",
        "XRPUSDT",
    }
)
ALLOWED_TIMEFRAMES = frozenset({"1", "3", "5", "15", "30", "60", "120", "240", "D", "W"})
MAX_PAYLOAD_BYTES = 16_384
DEFAULT_MAX_AGE_MS = 5 * 60 * 1000
DEFAULT_FUTURE_SKEW_MS = 30 * 1000


def _finite_positive(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a positive number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a positive number") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field} must be a finite positive number")
    return number


def normalize_symbol(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("symbol is required")
    symbol = value.strip().upper().split(":")[-1]
    if symbol not in ALLOWED_SYMBOLS:
        raise ValueError("unsupported symbol")
    return symbol


def validate_event(
    payload: Any,
    *,
    now_ms: int | None = None,
    max_age_ms: int = DEFAULT_MAX_AGE_MS,
    future_skew_ms: int = DEFAULT_FUTURE_SKEW_MS,
) -> dict[str, Any]:
    """Validate and normalize a confirmed TradingView alert event."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")

    required = {
        "schema",
        "event_id",
        "symbol",
        "timeframe",
        "side",
        "bar_close_ms",
        "close",
        "atr",
        "confirmed",
    }
    missing = required.difference(payload)
    if missing:
        raise ValueError("missing required fields: " + ", ".join(sorted(missing)))
    if payload["schema"] != SCHEMA:
        raise ValueError("unsupported schema")

    event_id = payload["event_id"]
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 200:
        raise ValueError("event_id must be a non-empty string up to 200 characters")

    symbol = normalize_symbol(payload["symbol"])
    timeframe = str(payload["timeframe"])
    if timeframe not in ALLOWED_TIMEFRAMES:
        raise ValueError("unsupported timeframe")

    side = payload["side"]
    if side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY or SELL")
    if payload["confirmed"] is not True:
        raise ValueError("only confirmed bar-close events are accepted")

    raw_timestamp = payload["bar_close_ms"]
    if isinstance(raw_timestamp, bool) or not isinstance(raw_timestamp, int):
        raise ValueError("bar_close_ms must be an integer Unix timestamp in milliseconds")
    current = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if raw_timestamp < current - max_age_ms:
        raise ValueError("stale event")
    if raw_timestamp > current + future_skew_ms:
        raise ValueError("event timestamp is in the future")

    normalized = {
        "schema": SCHEMA,
        "event_id": event_id.strip(),
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "bar_close_ms": raw_timestamp,
        "close": _finite_positive(payload["close"], "close"),
        "atr": _finite_positive(payload["atr"], "atr"),
        "confirmed": True,
        "script_version": str(payload.get("script_version", "unspecified"))[:64],
    }
    for field in ("signal_score", "session", "htf_bias", "stop_hint", "target_hint"):
        if field in payload:
            value = payload[field]
            if isinstance(value, (str, int, float, bool)) or value is None:
                normalized[field] = value
    return normalized


class WebhookSecurity:
    """Constant-time comparison for a high-entropy secret URL segment."""

    def __init__(self, secret: str):
        if not isinstance(secret, str) or not secret:
            raise ValueError("webhook secret is required")
        self._secret = secret

    def authorize(self, supplied_secret: str) -> bool:
        return isinstance(supplied_secret, str) and hmac.compare_digest(
            self._secret, supplied_secret
        )


class InMemoryEventStore:
    """Thread-safe bounded store for tests and local development only."""

    def __init__(self, max_events: int = 1000):
        self._max_events = max_events
        self._events: list[dict[str, Any]] = []
        self._ids: set[str] = set()
        self._lock = threading.Lock()

    def add_once(self, event: dict[str, Any]) -> bool:
        with self._lock:
            if event["event_id"] in self._ids:
                return False
            self._events.insert(0, dict(event))
            self._ids.add(event["event_id"])
            while len(self._events) > self._max_events:
                removed = self._events.pop()
                self._ids.discard(removed["event_id"])
            return True

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._events[: max(0, min(limit, 200))]]


class RedisEventStore:
    """Redis-backed event store with atomic event-ID deduplication."""

    def __init__(self, redis_client: Any, *, key_prefix: str = "ajay:tv"):
        self.redis = redis_client
        self.key_prefix = key_prefix

    def add_once(self, event: dict[str, Any]) -> bool:
        event_key = f"{self.key_prefix}:event:{event['event_id']}"
        encoded = json.dumps(event, separators=(",", ":"), allow_nan=False)
        pipe = self.redis.pipeline()
        pipe.set(event_key, encoded, nx=True, ex=7 * 24 * 60 * 60)
        pipe.lpush(f"{self.key_prefix}:events", encoded)
        pipe.ltrim(f"{self.key_prefix}:events", 0, 999)
        results = pipe.execute()
        if not results[0]:
            # Remove the duplicate list insertion atomically enough for this
            # bounded event feed; event-ID key remains the dedupe authority.
            self.redis.lrem(f"{self.key_prefix}:events", 1, encoded)
            return False
        return True

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.redis.lrange(
            f"{self.key_prefix}:events", 0, max(0, min(limit, 200)) - 1
        )
        return [json.loads(row) for row in rows]


class SignalService:
    def __init__(
        self,
        *,
        store: Any,
        security: WebhookSecurity,
        notifier: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.store = store
        self.security = security
        self.notifier = notifier

    def ingest(
        self,
        payload: Any,
        *,
        supplied_secret: str,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        if not self.security.authorize(supplied_secret):
            raise PermissionError("unauthorized webhook")
        event = validate_event(payload, now_ms=now_ms)
        if not self.store.add_once(event):
            return {"status": "duplicate", "event_id": event["event_id"], "execution": "DISABLED"}
        if self.notifier is not None:
            try:
                self.notifier(event)
            except Exception:
                # Notification outages must not invalidate a stored signal.
                pass
        return {
            "status": "accepted",
            "event_id": event["event_id"],
            "execution": "DISABLED",
            "verdict": "REVIEW_REQUIRED",
        }


def telegram_notifier_from_env() -> Callable[[dict[str, Any]], None] | None:
    """Return an optional Telegram sender; no credentials are logged or returned."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return None

    def send(event: dict[str, Any]) -> None:
        from urllib.parse import urlencode
        from urllib.request import Request, urlopen

        message = (
            f"AJAY TradingView signal — REVIEW ONLY\n"
            f"{event['symbol']} {event['side']} · TF {event['timeframe']}\n"
            f"Close: {event['close']} · ATR: {event['atr']}\n"
            f"Event: {event['event_id']}\nExecution: DISABLED"
        )
        body = urlencode({"chat_id": chat_id, "text": message}).encode()
        request = Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            if response.status != 200:
                raise RuntimeError("Telegram notification failed")

    return send


def create_server(
    *,
    service: SignalService,
    api_read_key: str,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Create a localhost-first HTTP server for reverse-proxy deployment."""
    if not api_read_key:
        raise ValueError("AJAY_READ_API_KEY is required")

    class Handler(BaseHTTPRequestHandler):
        def _json(self, status: int, data: dict[str, Any]) -> None:
            encoded = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self) -> None:
            parts = [part for part in urlsplit(self.path).path.split("/") if part]
            if len(parts) != 3 or parts[:2] != ["webhook", "tradingview"]:
                self._json(404, {"error": "not_found"})
                return
            length_header = self.headers.get("Content-Length", "")
            try:
                length = int(length_header)
            except ValueError:
                self._json(400, {"error": "invalid_content_length"})
                return
            if length <= 0 or length > MAX_PAYLOAD_BYTES:
                self._json(413, {"error": "payload_size_invalid"})
                return
            if self.headers.get_content_type() != "application/json":
                self._json(415, {"error": "application_json_required"})
                return
            try:
                payload = json.loads(self.rfile.read(length))
                result = service.ingest(payload, supplied_secret=parts[2])
            except PermissionError:
                self._json(401, {"error": "unauthorized"})
                return
            except (ValueError, json.JSONDecodeError):
                self._json(400, {"error": "invalid_signal"})
                return
            self._json(202 if result["status"] == "accepted" else 200, result)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._json(200, {"status": "ok", "execution": "DISABLED"})
                return
            if self.path != "/events":
                self._json(404, {"error": "not_found"})
                return
            supplied = self.headers.get("Authorization", "")
            expected = f"Bearer {api_read_key}"
            if not hmac.compare_digest(supplied, expected):
                self._json(401, {"error": "unauthorized"})
                return
            self._json(200, {"events": service.store.list_events(50), "execution": "DISABLED"})

        def log_message(self, format: str, *args: Any) -> None:
            # Never log request paths: webhook URLs contain the endpoint secret.
            return

    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    webhook_secret = os.getenv("TRADINGVIEW_WEBHOOK_SECRET", "")
    read_key = os.getenv("AJAY_READ_API_KEY", "")
    if len(webhook_secret) < 32 or len(read_key) < 32:
        raise SystemExit(
            "TRADINGVIEW_WEBHOOK_SECRET and AJAY_READ_API_KEY must each be at least 32 characters"
        )

    try:
        import redis
    except ImportError as exc:
        raise SystemExit("Install requirements.txt (redis package required)") from exc

    client = redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    client.ping()
    store = RedisEventStore(client)
    service = SignalService(
        store=store,
        security=WebhookSecurity(webhook_secret),
        notifier=telegram_notifier_from_env(),
    )
    host = os.getenv("AJAY_WEBHOOK_HOST", "127.0.0.1")
    port = int(os.getenv("AJAY_WEBHOOK_PORT", "8765"))
    server = create_server(service=service, api_read_key=read_key, host=host, port=port)
    print(f"AJAY signal-only webhook listening on {host}:{port}; execution=DISABLED")
    server.serve_forever()


if __name__ == "__main__":
    main()
