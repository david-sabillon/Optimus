from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from bybit_modules import open_usdt_positions
from calculations import CANDLE_SECONDS
from parameters_file import RISK_DEFAULTS
from risk import entry_prices, price_and_atr
from trade_conditions import enter_position

NOW = 100 * CANDLE_SECONDS
INSTRUMENT = {
    "lotSizeFilter": {"qtyStep": "0.001", "maxMktOrderQty": "100", "minOrderQty": "0.001",
                      "minNotionalValue": "5"},
    "priceFilter": {"tickSize": "0.1"},
}


def candles(price, width):
    return [[NOW * 1000, price, price * 2, 1, price]] + [
        [(NOW - i * CANDLE_SECONDS) * 1000, price, price + width, price, price]
        for i in range(1, 16)
    ]


class RiskTests(TestCase):
    def setUp(self):
        self.enterContext(patch("risk.time.time", return_value=NOW + 70))
        self.enterContext(patch("risk.get_linear_instrument", return_value=INSTRUMENT))
        self.data = self.enterContext(patch("risk.get_kline_data", return_value=candles(100000, 500)))
        self.settings = SimpleNamespace(**RISK_DEFAULTS)

    def plan(self, long=True):
        return tuple(map(Decimal, entry_prices("BTCUSDT", long, self.settings)))

    def test_long_short_and_ratio(self):
        self.assertEqual(self.plan(), (Decimal("0.15"), 99000, 101000))
        self.settings.risk_reward_ratio = 2
        self.assertEqual(self.plan(False), (Decimal("0.15"), 101000, 98000))
        self.data.assert_called_with("BTCUSDT", interval="240", limit=16)

    def test_low_volatility_caps_exposure_without_widening_stop(self):
        self.data.return_value = candles(100000, 100)
        self.assertEqual(self.plan(), (Decimal("0.15"), 99800, 100200))

    def test_high_volatility_rounds_down(self):
        self.data.return_value = candles(100000, 700)
        self.assertEqual(self.plan()[0], Decimal("0.107"))
        self.settings.max_position_value = 5
        with self.assertRaises(ValueError):
            self.plan()

    def test_gap_and_exclusion_of_live_range(self):
        rows = candles(100, 1)[:3]
        rows[-1][4] = 90
        self.assertEqual(price_and_atr(rows, 1, NOW), (100, 11))
        with self.assertRaises(ValueError):
            price_and_atr(rows, 1, NOW + CANDLE_SECONDS)
        with self.assertRaises(ValueError):
            price_and_atr(candles(100, 0), 14, NOW)

    def test_legacy_switch_cannot_disable_atr(self):
        self.settings.dynamic_qty = False
        self.assertEqual(self.plan(), (Decimal("0.15"), 99000, 101000))

    @patch("bybit_modules.requests.get")
    def test_paginated_positions(self, get):
        def page(symbol, cursor):
            response = Mock()
            response.json.return_value = {"retCode": 0, "result": {"nextPageCursor": cursor,
                "list": [{"symbol": symbol, "size": "1", "side": "Buy"}]}}
            return response
        get.side_effect = [page("A", "A=1"), page("B", "")]
        params = SimpleNamespace(api_key_valeria="test", api_secret_valeria="test", url_position="positions")
        self.assertEqual(open_usdt_positions(params), {("A", "Buy"), ("B", "Buy")})
        self.assertIn("cursor=A%3D1", get.call_args.kwargs["params"])

    @patch("trade_conditions.write_messages")
    @patch("trade_conditions.send_telegram_notification")
    @patch("trade_conditions.send_order_to_bybit", return_value=True)
    @patch("trade_conditions.open_usdt_positions", return_value={("A", "Buy"), ("B", "Sell")})
    def test_accepted_orders_count_before_exchange_refresh(self, positions, order, *_):
        self.enterContext(patch("trade_conditions.entry_market_valid", return_value=True))
        params = SimpleNamespace(status=1, direccion="alcista", url="orders",
                                 api_key_valeria="", api_secret_valeria="", tg_bot_token="", tg_chat_id="")
        accepted = set()
        self.assertTrue(enter_position("C", "alcista", params, self.settings, accepted))
        self.assertFalse(enter_position("D", "alcista", params, self.settings, accepted))
        positions.side_effect = RuntimeError("Sin datos")
        with self.assertRaises(RuntimeError):
            enter_position("E", "alcista", params, self.settings, set())
        order.assert_called_once()
