import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import django
from django.test import Client, TestCase

import main
import scanner
from calculations import CANDLE_SECONDS as BLOCK, Candle, heikin_ashi
from parameters_file import RISK_DEFAULTS, SPRINT_DEFAULTS
from trade_conditions import average_true_range, enter_position, sprint_direction

START = BLOCK * 100000
HOUR = 3600
SETTINGS = SimpleNamespace(system_on=True, **RISK_DEFAULTS, **SPRINT_DEFAULTS)


def data(*prices, invert=False, baseline=1, wick=120):
    rows = [(100, 100 + baseline, 100 - baseline, 100)] * 15
    rows.extend((p, p, p, p) for p in (102, 104, 106, 108))
    rows.append((108, wick, 108, 108))
    rows.extend((p, p, p, p) for p in prices)
    if invert:
        rows = [(200 - o, 200 - low, 200 - high, 200 - c) for o, high, low, c in rows]
    return [[(START + (i - 20) * BLOCK) * 1000, *row] for i, row in reversed(list(enumerate(rows)))]


def params(**overrides):
    defaults = dict(status=0, direccion="bajista", trade_now=False, url="orders",
                    url_position="positions", api_key_valeria="", api_secret_valeria="",
                    tg_bot_token="", tg_chat_id="")
    return SimpleNamespace(**(defaults | overrides))


class Conditions(unittest.TestCase):
    def test_both_directions_and_baseline(self):
        for invert, direction in [(False, "bajista"), (True, "alcista")]:
            bars = heikin_ashi(data(109, invert=invert), START)
            self.assertEqual(sprint_direction(bars[:-1], SETTINGS), direction)
            wide = heikin_ashi(data(109, invert=invert, baseline=3), START)
            self.assertIsNone(sprint_direction(wide[:-1], SETTINGS))

    def test_true_range_includes_gap(self):
        self.assertEqual(average_true_range([Candle(0, 98, 99, 97, 98),
                                             Candle(BLOCK, 103, 105, 101, 104)]), 7)

    def test_no_sprint_without_closed_tail_or_with_short_wick_or_broken_run(self):
        bars = heikin_ashi(data(100, wick=109), START)
        self.assertIsNone(sprint_direction(bars[:-1], SETTINGS))
        bars = heikin_ashi(data(100), START)
        self.assertIsNone(sprint_direction(bars[:-2], SETTINGS))
        bars[-4] = Candle(bars[-4].start, 105, 106, 102, 103)
        self.assertIsNone(sprint_direction(bars[:-1], SETTINGS))

    def test_stale_or_missing_bars_rejected(self):
        rows = data(100)
        for incomplete in [rows[1:], rows[:2] + rows[3:], [], rows + rows[-1:]]:
            with self.assertRaises(ValueError):
                heikin_ashi(incomplete, START)

    @patch("miscelaneos.requests.post")
    @patch("trade_conditions.write_messages")
    @patch("trade_conditions.send_order_to_bybit", return_value=True)
    @patch("trade_conditions.open_usdt_positions", return_value=set())
    @patch("trade_conditions.entry_market_valid", return_value=True)
    @patch("risk.time.time", return_value=START)
    @patch("risk.get_kline_data", return_value=[
        [(START - i * BLOCK) * 1000, 100, 125, 100, 100] for i in range(16)])
    @patch("risk.get_linear_instrument", return_value={"priceFilter": {"tickSize": 1}, "lotSizeFilter": {
        "qtyStep": 1, "minOrderQty": 1, "maxMktOrderQty": 100, "minNotionalValue": 5}})
    def test_protections(self, instrument, candles, clock, market, positions, order, log, post):
        settings = SimpleNamespace(**RISK_DEFAULTS)
        for direction, side, stop, target in [("alcista", "Buy", 50, 150), ("bajista", "Sell", 150, 50)]:
            p = params(status=1, direccion=direction)
            self.assertTrue(enter_position("A", direction, p, settings, set()))
            order.assert_called_with("A", side, "", "", qty="3", url="orders", stoploss=str(stop), takeprofit=str(target))
        post.assert_not_called()


class Cycles(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(scanner, "DB_PATH", Path(temp) / "sprint.sqlite3"))
        self.enterContext(patch.object(main, "get_global_parameters", return_value=SETTINGS))
        self.config = self.enterContext(patch.object(main, "get_parameters", return_value=params()))
        self.candles = self.enterContext(patch.object(main, "get_kline_data"))
        self.side = self.enterContext(patch.object(main, "is_position_open", return_value=False))
        self.notify = self.enterContext(patch.object(main, "send_telegram_notification"))
        self.exit = self.enterContext(patch.object(main, "send_close_to_bybit"))
        self.entry = self.enterContext(patch.object(main, "enter_position", return_value=True))
        self.disable = self.enterContext(patch.object(main, "disable_asset"))
        self.enterContext(patch.object(main, "get_position_pnl", return_value=10))
        self.enterContext(patch.object(main, "log"))

    def cycle(self, hours, *prices, symbols=("A",)):
        self.candles.return_value = data(*prices)
        now = START + hours * HOUR + 70
        # Cada ciclo reabre SQLite para simular reinicios del servicio.
        with scanner.database() as db:
            main.run_cycle(db, symbols, now)
        return scanner.snapshot(now, 1)

    def test_live_disappears_reappears_then_closes_one_notification(self):
        for hours, price, phase in [(0, 109, "watch"), (1, 100, "live"), (2, 109, "watch"), (3, 99, "live")]:
            signals, _, _ = self.cycle(hours, price)
            self.assertEqual(signals["A"]["phase"], phase)
        signals, history, _ = self.cycle(4, 99, 120)
        self.assertEqual(signals["A"]["phase"], "closed")
        self.assertEqual([e["kind"] for e in history], ["a,b,c", "a,b"])
        self.assertEqual(self.cycle(5, 99, 120)[0]["A"]["phase"], "closed")
        self.assertEqual(self.cycle(8, 99, 120, 110)[0], {})
        self.notify.assert_called_once()
        self.entry.assert_not_called()

    def test_hourly_only_monitored_and_closed_activation(self):
        self.cycle(0, 109)
        self.candles.reset_mock()
        self.side.reset_mock()
        self.cycle(1, 110, symbols=("A", "B"))
        self.candles.assert_called_once()
        self.assertEqual(self.candles.call_args.args[0], "A")
        self.side.assert_not_called()
        self.assertEqual(self.cycle(4, 110, 115)[0]["A"]["phase"], "watch")
        self.assertEqual(self.cycle(8, 110, 101, 120)[0]["A"]["phase"], "closed")
        self.notify.assert_called_once()

    def test_exits_only_on_closed_opposite(self):
        self.side.return_value = "Buy"
        self.cycle(0, 100)
        self.cycle(1, 100)
        self.exit.assert_not_called()
        self.cycle(4, 100, 120)
        self.exit.assert_called_once()
        self.exit.reset_mock()
        main.check_exit("A", "Buy", Candle(0, 100, 101, 99, 100), params())
        self.exit.assert_not_called()
        main.check_exit("A", "Sell", Candle(0, 100, 101, 99, 101), params())
        self.exit.assert_called_once()

    def test_hourly_cycle_ignores_legacy_requests(self):
        self.cycle(0, 109)
        self.config.return_value = params(status=1)
        self.cycle(1, 100)
        self.entry.assert_not_called()
        self.config.return_value = params(status=1, trade_now=True)
        self.cycle(2, 109)
        self.entry.assert_not_called()
        self.cycle(3, 100)
        self.entry.assert_not_called()
        self.disable.assert_not_called()

    def test_no_order_for_plain_color_change(self):
        self.config.return_value = params(status=1, trade_now=True)
        self.candles.return_value = data(100, wick=109)
        with scanner.database() as db:
            main.run_cycle(db, ["A"], START + 70)
        self.entry.assert_not_called()
        self.notify.assert_not_called()

    def test_automatic_entry_needs_closed_activation(self):
        self.config.return_value = params(status=1)
        self.cycle(0, 100)
        self.entry.assert_not_called()
        self.cycle(4, 100, 120)
        self.entry.assert_called_once_with("A", "bajista", self.config.return_value, SETTINGS, set())

    def test_missed_activation_after_downtime_is_not_traded(self):
        self.cycle(0, 109)
        self.config.return_value = params(status=1, trade_now=True)
        signals, _, _ = self.cycle(8, 100, 99, 98)
        self.assertEqual(signals, {})
        self.notify.assert_not_called()
        self.entry.assert_not_called()

    def test_disabled_system_and_unmonitored_hour_do_nothing(self):
        with patch.object(main, "get_global_parameters", return_value=SimpleNamespace(system_on=False)):
            self.cycle(0, 100)
        self.cycle(1, 100)
        self.candles.assert_not_called()
        self.side.assert_not_called()



os.environ.setdefault("DJANGO_SETTINGS_MODULE", "panel.settings")
django.setup()


class PanelTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.client = Client(HTTP_HOST="localhost")
        self.user = get_user_model().objects.create_user("test-panel", password="test-credentials-only")
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(scanner, "DB_PATH", Path(temp) / "sprint.sqlite3"))

    def test_authentication(self):
        for url in ("/", "/scanner/", "/solicitudes/"):
            self.assertTrue(self.client.get(url).url.startswith("/entrar/"))
        for url in ("/activos/a/estado/", "/activos/a/operar/", "/ajustes/"):
            self.assertTrue(self.client.post(url).url.startswith("/entrar/"))
        self.assertEqual(self.client.get("/static/panel.css").status_code, 200)
        self.assertContains(self.client.get("/entrar/"), "Iniciar sesión")
        self.assertEqual(self.client.post("/entrar/", {"username": "test-panel", "password": "bad"}).status_code, 200)
        self.assertEqual(self.client.get("/scanner/").status_code, 302)
        credentials = {"username": "test-panel", "password": "test-credentials-only"}
        self.assertEqual(self.client.post("/entrar/", credentials).url, "/")
        self.assertEqual(self.client.get("/scanner/").status_code, 200)
        self.assertEqual(self.client.post("/salir/").url, "/entrar/")
        self.assertEqual(self.client.get("/scanner/").status_code, 302)

    def test_django_history_and_panel(self):
        with scanner.database() as db:
            scanner.evaluate(db, "A", heikin_ashi(data(100), START), START + 70, SETTINGS, full_scan=True)
        client = self.client
        client.force_login(self.user)
        directory = scanner.DB_PATH.parent
        path = directory / "global_parameters.json"
        path.write_text('{"pnl_nr": -65, "max_threshold": 150}', encoding="utf-8")
        asset = directory / "parameters_a.json"
        asset.write_text('{"symbol": "A", "status": 0}', encoding="utf-8")
        with patch("panel.views.time.time", return_value=START + 80), patch("panel.views.JSON_DIR", directory):
            response = client.get("/scanner/?page=1").json()
            self.assertEqual(response["signals"]["A"]["phase"], "live")
            self.assertEqual([e["kind"] for e in response["history"]], ["a,b,c", "a,b"])
            self.assertIn("date", response["history"][0])
            html = client.get("/").content.decode()
            for title in ("Patrón Sprint", "Historial de señales", "Operar ahora", "sprint_atr_multiple"):
                self.assertIn(title, html)
            self.assertNotIn("Cambios HA 4H", html)
            self.assertIn("En formación · bajista", html)
            self.assertIn('href="https://es.tradingview.com/chart/E2jFEIh7/?symbol=BYBIT%3AA.P" target="_blank"', html)
            self.assertIn('href="#config-a"', html)
            post = {"pnl_nr": -65, **RISK_DEFAULTS, **SPRINT_DEFAULTS, "sprint_atr_period": 20}
            self.assertEqual(client.post("/ajustes/", post).status_code, 302)
            self.assertEqual(json.loads(path.read_text())["sprint_atr_period"], 20)
            self.assertEqual(client.post("/ajustes/", post | {"sprint_wick_pct": 101}).status_code, 400)
            client.post("/activos/a/estado/", {"status": "1"})
            client.post("/activos/a/direccion/", {"direccion": "bajista"})
            self.assertNotIn("Cancelar solicitud", html)
            self.assertEqual(json.loads(asset.read_text()), {
                "symbol": "A", "status": 1, "direccion": "bajista",
            })

    @patch("main.get_global_parameters", return_value=SETTINGS)
    @patch("main.is_position_open", return_value=False)
    @patch("main.get_kline_data", return_value=data(100))
    @patch("trade_conditions.open_usdt_positions", return_value=set())
    @patch("trade_conditions.entry_market_valid", return_value=True)
    @patch("trade_conditions.entry_prices", return_value=("3", "150", "50"))
    @patch("trade_conditions.send_order_to_bybit", return_value=True)
    @patch("miscelaneos.requests.post")
    def test_immediate_entry_on_live_signal(self, post, order, prices, market, positions, candles, side, settings):
        directory = scanner.DB_PATH.parent
        self.enterContext(patch("panel.views.JSON_DIR", directory))
        self.enterContext(patch("parameters_file.JSON_DIR", directory))
        self.enterContext(patch("main.time.time", return_value=START + 1234))
        asset = directory / "parameters_a.json"
        config = dict(symbol="A", status=1, direccion="bajista", asset="A", crypto="USDT",
                      software="test", api_key_valeria="", api_secret_valeria="", bot_token="",
                      chat_id="", url_demo="orders", url_position_demo="positions")
        asset.write_text(json.dumps(config))
        with scanner.database() as db:
            scanner.evaluate(db, "A", heikin_ashi(data(100), START), START + 70, SETTINGS, full_scan=True)
        self.client.force_login(self.user)

        def click(direction="bajista"):
            return self.client.post("/activos/a/operar/", {"trade_now": "true", "direccion": direction},
                                    HTTP_ACCEPT="application/json")

        settings.return_value = SimpleNamespace(system_on=False)
        self.assertEqual(click().status_code, 409)
        candles.assert_not_called()
        settings.return_value = SETTINGS
        self.assertEqual(click("alcista").status_code, 409)
        candles.return_value = data(109)
        self.assertEqual(click().status_code, 409)
        candles.return_value = data(100)
        side.return_value = "Buy"
        self.assertEqual(click().status_code, 409)
        side.return_value = False
        order.assert_not_called()
        self.assertEqual(json.loads(asset.read_text()), config)
        self.assertEqual(click().json(), {"accepted": True})
        self.assertEqual(json.loads(asset.read_text())["status"], 0)
        self.assertEqual(click().status_code, 409)
        order.assert_called_once_with("A", "Sell", "", "", qty="3", url="orders",
                                      stoploss="150", takeprofit="50")
        post.assert_not_called()
