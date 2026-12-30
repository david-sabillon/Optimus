import json
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from django.contrib.auth import get_user_model
from django.test import TestCase

import main
import market
import market_data
import market_store
import parameters_file as params
import scanner
from calculations import CANDLE_SECONDS as BLOCK
from config_storage import read_config, write_config
from trade_conditions import enter_position

NOW = 100000 * BLOCK
SETTINGS = SimpleNamespace(system_on=True, **params.MARKET_DEFAULTS, **params.RISK_DEFAULTS,
                           **params.SPRINT_DEFAULTS)
VALUES = dict(score=65, volume=20000000, rvol=2, intensity=4, corr=-0.2, residual=-5,
              spread=0.02, slippage=0.05)


def candles(start, frequency):
    rows = []
    for i in range(100):
        p = 100 + math.sin((start // BLOCK - 99 + i) * frequency) * 2
        rows.append([(start - (99 - i) * BLOCK) * 1000, p, p + 1, p - 1, p, 1, 200 if i >= 93 else 100])
    return rows


class FakeFeed:
    def __init__(self):
        self.start = NOW
        self.limits = []
        self.catalog_calls = 0

    def get(self, endpoint, **params):
        names = ["BTCUSDT", "AAAUSDT", "BBBUSDT", "CCCUSDT", "LOWUSDT", "STOCKUSDT", "NEWUSDT"]
        if endpoint == "instruments-info":
            self.catalog_calls += 1
            first = not params.get("cursor")
            items = [dict(symbol=s, baseCoin=s[:-4], contractType="LinearPerpetual", status="Trading",
                          settleCoin="USDT", quoteCoin="USDT", symbolType="stock" if s == "STOCKUSDT" else "",
                          launchTime=1000 * (NOW if s == "NEWUSDT" else NOW - 1000 * BLOCK))
                     for s in (names[:2] if first else names[2:])]
            return {"list": items, "nextPageCursor": "next" if first else ""}
        if endpoint == "tickers":
            return {"list": [dict(symbol=s, turnover24h=1 if s == "LOWUSDT" else 20000000,
                                  bid1Price=100, ask1Price=100.01) for s in names]}
        if endpoint == "kline":
            # CCC replica a BTC. AAA y BBB se mueven juntas.
            frequency = 0.3 if params["symbol"] in ("BTCUSDT", "CCCUSDT") else 1.4
            self.limits.append(params["limit"])
            return {"list": candles(self.start, frequency)[::-1][:params["limit"]]}
        if endpoint == "orderbook":
            return {"b": [[100, 1000]], "a": [[100.01, 1000]]}
        raise AssertionError(endpoint)


class MarketTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(scanner, "DB_PATH", directory / "sprint.sqlite3"))
        self.enterContext(patch.object(params, "JSON_DIR", directory))
        self.enterContext(patch("panel.views.JSON_DIR", directory))
        self.db = self.enterContext(scanner.database())
        self.feed = FakeFeed()
        self.enterContext(patch("main.log"))
        write_config(directory / "global_parameters.json", {"system_on": True, "pnl_nr": -65}, create_mode=0o600)
        account = dict(symbol="BTCUSDT", asset="BTC", crypto="USDT", software="test",
                       url_demo="demo", url_position_demo="positions", bot_token="secret", chat_id="test",
                       status=1, trade_now=True)
        account["api_key_valeria"] = account["api_secret_valeria"] = "test-key"
        write_config(directory / "parameters_btcusdt.json", account, create_mode=0o600)

    def publish(self, now, names=(), positions=(), unknown=()):
        selection = {s: VALUES for s in names}
        market_store.publish(self.db, now, SETTINGS, selection, selection, {}, set(unknown), positions, 20, 10)

    def test_paginated_catalog_correlation_and_incremental_cache(self):
        samples = market.discover(self.db, self.feed, NOW, SETTINGS, set())
        self.assertEqual(set(samples), {"AAAUSDT", "BBBUSDT", "CCCUSDT"})
        current = market_store.members(self.db)
        self.assertEqual(list(current), ["AAAUSDT"])
        self.assertEqual(json.loads(current["AAAUSDT"]["metrics"])["rvol"], 2)
        self.assertEqual(self.feed.catalog_calls, 2)
        self.feed.start += BLOCK
        self.feed.limits.clear()
        market.discover(self.db, self.feed, NOW + BLOCK, SETTINGS, set())
        self.assertEqual(self.feed.limits, [2] * 4)
        self.assertEqual(self.feed.catalog_calls, 2)
        self.assertEqual(market_store.members(self.db)["AAAUSDT"]["joined"], NOW)
        market_data.catalog(self.db, self.feed, NOW + 86400)
        self.assertEqual(self.feed.catalog_calls, 4)

    def test_live_candle_never_changes_indicators(self):
        raw = candles(NOW, 0.8)
        btc = market.returns(candles(NOW, 0.3), SETTINGS.correlation_period)
        first = market.indicators(raw, NOW, SETTINGS, btc, 1e7)
        raw[-1][1:] = [500, 700, 1, 2, 1, 1e9]
        self.assertEqual(first, market.indicators(raw, NOW, SETTINGS, btc, 1e7))
        self.assertEqual(len(first[0]), 84)

    def test_score_weights_and_depth(self):
        items = {"A": VALUES.copy(), "B": VALUES | dict(intensity=1, residual=1, rvol=1, corr=0.6, volume=1)}
        self.assertEqual(market.rank(items), ["A", "B"])
        self.assertEqual((items["A"]["score"], items["B"]["score"]), (100, 0))
        feed = Mock()
        for asks in ([[100.01, 1]], [[100.01, 1], [110, 200]], [[102, 300]]):
            feed.get.return_value = {"b": [[100, 1000]], "a": asks}
            self.assertIsNone(market_data.book_quality(feed, "AAAUSDT", SETTINGS))

    def test_grace_reentry_and_protected_members(self):
        names = ["OPENUSDT", "WAITUSDT", "ORDERUSDT", "ERRORUSDT", "OLDUSDT"]
        self.publish(NOW, names)
        self.publish(NOW + 71 * 3600)
        self.assertEqual(set(market_store.members(self.db)), set(names))
        with self.db:
            self.db.execute("INSERT INTO patterns VALUES (?, ?, ?, ?, NULL, 'watch', ?)",
                            ("WAITUSDT", NOW - BLOCK, "alcista", NOW, NOW))
        path = params.asset_path("ORDERUSDT")
        write_config(path, read_config(path) | {"status": 1, "trade_now": True})
        self.publish(NOW + 72 * 3600, positions={"OPENUSDT"}, unknown={"ERRORUSDT"})
        self.assertEqual(set(market_store.members(self.db)), set(names[:-1]))
        self.publish(NOW + 76 * 3600, names, positions=None)
        members, _, events = market_store.overview(scanner.DB_PATH, True)
        self.assertEqual(len(events), 6)
        self.assertEqual(members["OLDUSDT"]["joined"], NOW + 76 * 3600)
        self.assertFalse(params.get_parameters("OLDUSDT").status)

    def test_panel_and_separate_config(self):
        self.publish(NOW, ["AAAUSDT"])
        p = params.get_parameters("AAAUSDT")
        self.assertEqual((p.status, p.trade_now), (0, False))
        self.assertNotIn("qty", vars(p))
        self.assertEqual(p.api_key_valeria, "test-key")
        path = params.asset_path("AAAUSDT")
        self.assertNotIn("secret", path.read_text())
        self.assertNotIn("test-key", path.read_text())
        self.client.force_login(get_user_model().objects.create_user("test-market"))
        response = self.client.get("/", HTTP_HOST="localhost")
        for label in ("Mercado dinámico", "Historial de mercado", "Seleccionado", "AAAUSDT", "max_btc_correlation"):
            self.assertContains(response, label)
        self.assertNotContains(response, 'name="qty"')
        self.assertNotContains(response, 'name="dynamic_qty"')
        self.assertNotContains(response, 'href="#config-aaausdt"')
        self.client.post("/activos/aaausdt/estado/", {"status": 1}, HTTP_HOST="localhost")
        with patch("main.time.time", return_value=NOW + 90), patch("main.get_kline_data", return_value=candles(NOW, 1)), \
                patch("main.current_direction", return_value="alcista"), patch("main.is_position_open", return_value=False), \
                patch("main.enter_position", return_value=True) as enter:
            response = self.client.post("/activos/aaausdt/operar/", {"trade_now": "true"}, HTTP_HOST="localhost")
            self.assertEqual(response.status_code, 302)
            enter.assert_called_once()
        self.assertEqual(market_store.members(self.db)["AAAUSDT"]["managed_side"], "Buy")
        self.assertEqual(params.get_parameters("AAAUSDT").status, 0)
        self.assertEqual(params.get_parameters("BTCUSDT").status, 1)
        self.assertEqual(self.client.post("/ajustes/mercado/", params.MARKET_DEFAULTS,
                                         HTTP_HOST="localhost").status_code, 302)
        self.assertTrue(read_config(params.JSON_DIR / "global_parameters.json")["system_on"])

    @patch("main.get_global_parameters", return_value=SETTINGS)
    @patch("main.get_kline_data", return_value=candles(NOW, 1))
    @patch("main.open_usdt_positions", return_value=set())
    @patch("main.is_position_open", return_value="Buy")
    @patch("main.check_exit")
    @patch("market.refresh", side_effect=RuntimeError("Sin red"))
    def test_failed_scan_preserves_positions_no_manual_closures(self, refresh, exit_order, side, *_):
        self.publish(NOW - BLOCK, ["AAAUSDT", "BBBUSDT"])
        market_store.set_managed(self.db, "AAAUSDT", "Buy")
        main.run_dynamic(self.db, NOW, True, set())
        exit_order.assert_called_once()
        self.assertEqual(exit_order.call_args.args[0], "AAAUSDT")
        side.assert_called_once()
        self.assertEqual(len(market_store.members(self.db)), 2)
        self.assertFalse(any(row["eligible"] for row in market_store.members(self.db).values()))
        self.assertEqual(market_store.overview(scanner.DB_PATH)[1]["message"], "Sin red")

    @patch("main.get_global_parameters", return_value=SETTINGS)
    @patch("main.check_symbol")
    @patch("market.refresh")
    def test_hourly_only_watches(self, refresh, check, _):
        self.publish(NOW, ["AAAUSDT", "BBBUSDT"])
        with self.db:
            self.db.execute("INSERT INTO patterns VALUES (?, ?, ?, ?, NULL, 'watch', ?)",
                            ("AAAUSDT", NOW - BLOCK, "alcista", NOW, NOW))
        main.run_dynamic(self.db, NOW + 3600, False, set())
        refresh.assert_not_called()
        check.assert_called_once()
        self.assertEqual(check.call_args.args[1], "AAAUSDT")

    @patch("trade_conditions.open_usdt_positions", return_value=set())
    @patch("trade_conditions.entry_market_valid", return_value=False)
    @patch("trade_conditions.send_order_to_bybit")
    @patch("trade_conditions.write_messages")
    def test_no_order_with_poor_liquidity(self, log, order, *_):
        self.publish(NOW, ["AAAUSDT"])
        p = params.get_parameters("AAAUSDT")
        p.status = 1
        self.assertFalse(enter_position("AAAUSDT", "alcista", p, SETTINGS, set()))
        order.assert_not_called()

    @patch("market_data.MarketFeed")
    @patch("market_data.time.time", return_value=NOW + 90)
    def test_pair_filter_applies_again_at_entry(self, _, factory):
        factory.return_value.get.side_effect = self.feed.get
        self.assertTrue(market_data.entry_market_valid("AAAUSDT", SETTINGS, set()))
        self.assertFalse(market_data.entry_market_valid("AAAUSDT", SETTINGS, {("BBBUSDT", "Buy")}))
        self.assertFalse(market_data.entry_market_valid("CCCUSDT", SETTINGS, set()))

    @patch("main.get_parameters")
    @patch("main.is_position_open", return_value=False)
    @patch("main.evaluate", return_value=scanner.Signal("alcista", True, False))
    @patch("main.enter_position", return_value=True)
    @patch("main.disable_asset")
    def test_orders_require_fresh_selection_and_mark_managed(self, disable, enter, evaluate, side, config):
        self.publish(NOW, ["AAAUSDT"])
        member = market_store.members(self.db)["AAAUSDT"]
        p = params.get_parameters("AAAUSDT")
        p.status = 1
        config.return_value = p
        main.check_symbol(self.db, p.symbol, NOW + BLOCK, SETTINGS, True, set(),
                          member=member, data=candles(NOW + BLOCK, 1))
        enter.assert_not_called()
        main.check_symbol(self.db, p.symbol, NOW, SETTINGS, True, set(),
                          member=member, data=candles(NOW, 1))
        enter.assert_called_once()
        disable.assert_called_once_with(p.symbol)
        self.assertEqual(market_store.members(self.db)[p.symbol]["managed_side"], "Buy")

    @patch("market_data.MarketFeed")
    @patch("market_data.time.time", return_value=NOW + 90)
    def test_permanent_and_dynamic_share_position_checks(self, _, factory):
        factory.return_value.get.side_effect = self.feed.get
        validate = market_data.entry_market_valid
        self.assertTrue(validate("BTCUSDT", SETTINGS, set()))
        self.assertTrue(validate("CLUSDT", SETTINGS, {("BTCUSDT", "Buy")}))
        self.assertFalse(validate("CLUSDT", SETTINGS, {("TSLAUSDT", "Sell")}))
        self.assertFalse(validate("AAAUSDT", SETTINGS, {("CLUSDT", "Buy")}))
        self.assertFalse(validate("BTCUSDT", SETTINGS, {("CCCUSDT", "Sell")}))
        factory.return_value.get.side_effect = None
        factory.return_value.get.return_value = {"b": [[100, 1]], "a": [[100.01, 1]]}
        self.assertFalse(validate("BTCUSDT", SETTINGS, set()))

    @patch("trade_conditions.open_usdt_positions", return_value=set())
    @patch("trade_conditions.entry_market_valid", return_value=False)
    @patch("trade_conditions.send_order_to_bybit")
    @patch("trade_conditions.write_messages")
    def test_permanent_order_blocked(self, log, order, validate, positions):
        p = params.get_parameters("BTCUSDT")
        self.assertFalse(enter_position("BTCUSDT", "alcista", p, SETTINGS, set()))
        validate.assert_called_once_with("BTCUSDT", SETTINGS, set())
        order.assert_not_called()
