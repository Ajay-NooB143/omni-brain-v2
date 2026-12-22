import unittest

from tradingview_webhook import (
    ALLOWED_SYMBOLS,
    InMemoryEventStore,
    SignalService,
    WebhookSecurity,
    validate_event,
)


NOW = 1_800_000_000_000


def event(**overrides):
    payload = {
        "schema": "ajay.tv.signal.v1",
        "event_id": "OANDA:XAUUSD:15:1800000000000:BUY",
        "symbol": "OANDA:XAUUSD",
        "timeframe": "15",
        "side": "BUY",
        "bar_close_ms": NOW,
        "close": 2650.25,
        "atr": 4.5,
        "confirmed": True,
        "script_version": "ajay-tv-1.0.0",
    }
    payload.update(overrides)
    return payload


class ValidateEventTests(unittest.TestCase):
    def test_accepts_supported_gold_event_and_normalizes_symbol(self):
        result = validate_event(event(), now_ms=NOW)
        self.assertEqual(result["symbol"], "XAUUSD")
        self.assertEqual(result["side"], "BUY")
        self.assertTrue(result["confirmed"])

    def test_supports_all_configured_market_symbols(self):
        for symbol in ALLOWED_SYMBOLS:
            payload = event(symbol=f"TEST:{symbol}")
            self.assertEqual(validate_event(payload, now_ms=NOW)["symbol"], symbol)

    def test_rejects_unknown_symbol(self):
        with self.assertRaises(ValueError):
            validate_event(event(symbol="OANDA:UNKNOWN"), now_ms=NOW)

    def test_rejects_unconfirmed_or_intrabar_event(self):
        with self.assertRaises(ValueError):
            validate_event(event(confirmed=False), now_ms=NOW)

    def test_rejects_invalid_side(self):
        with self.assertRaises(ValueError):
            validate_event(event(side="EXECUTE"), now_ms=NOW)

    def test_rejects_stale_event(self):
        with self.assertRaises(ValueError):
            validate_event(event(bar_close_ms=NOW - 600_000), now_ms=NOW)

    def test_rejects_future_timestamp(self):
        with self.assertRaises(ValueError):
            validate_event(event(bar_close_ms=NOW + 60_000), now_ms=NOW)

    def test_rejects_non_finite_or_non_positive_prices(self):
        for value in (0, -1, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_event(event(close=value), now_ms=NOW)

    def test_rejects_missing_fields_and_wrong_schema(self):
        payload = event()
        del payload["event_id"]
        with self.assertRaises(ValueError):
            validate_event(payload, now_ms=NOW)
        with self.assertRaises(ValueError):
            validate_event(event(schema="other"), now_ms=NOW)


class SecurityAndIngestionTests(unittest.TestCase):
    def test_secret_comparison_accepts_only_exact_secret(self):
        security = WebhookSecurity("a-long-random-secret")
        self.assertTrue(security.authorize("a-long-random-secret"))
        self.assertFalse(security.authorize("wrong-secret"))
        self.assertFalse(security.authorize(""))

    def test_duplicate_event_is_not_processed_twice(self):
        store = InMemoryEventStore()
        service = SignalService(store=store, security=WebhookSecurity("secret"))
        first = service.ingest(event(), supplied_secret="secret", now_ms=NOW)
        second = service.ingest(event(), supplied_secret="secret", now_ms=NOW)
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(len(store.list_events()), 1)

    def test_bad_secret_is_rejected_before_event_storage(self):
        store = InMemoryEventStore()
        service = SignalService(store=store, security=WebhookSecurity("secret"))
        with self.assertRaises(PermissionError):
            service.ingest(event(), supplied_secret="bad", now_ms=NOW)
        self.assertEqual(store.list_events(), [])

    def test_signal_result_is_explicitly_non_executable(self):
        service = SignalService(
            store=InMemoryEventStore(), security=WebhookSecurity("secret")
        )
        result = service.ingest(event(), supplied_secret="secret", now_ms=NOW)
        self.assertEqual(result["execution"], "DISABLED")
        self.assertNotIn("order", result)
        self.assertNotIn("broker", result)


if __name__ == "__main__":
    unittest.main()
