import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import requests

import activity
from miscelaneos import send_telegram_notification


class ActivityTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "activity.log"
        redirect = patch.object(activity, "LOG_PATH", self.path)
        redirect.start()
        self.addCleanup(redirect.stop)

    def test_context_and_permissions(self):
        with activity.context(simbolo="BTCUSDT"):
            activity.event("entrada", mensaje="uno\ndos")
        activity.event("fin")
        first, last = map(json.loads, self.path.read_text().splitlines())
        self.assertEqual(first["simbolo"], "BTCUSDT")
        self.assertNotIn("simbolo", last)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    @patch.object(activity, "MAX_BYTES", 1)
    def test_rotation(self):
        for i in range(8):
            activity.event("ciclo", ciclo=i)
        self.assertEqual(json.loads(self.path.read_text())["ciclo"], 7)
        self.assertEqual(json.loads(Path(f"{self.path}.5").read_text())["ciclo"], 2)
        self.assertFalse(Path(f"{self.path}.6").exists())

    @patch("activity.sys.stdout", new_callable=StringIO)
    def test_same_filtered_line_in_both_destinations(self, stdout):
        activity.event("consulta", mensaje="https://example.org/privado")
        self.assertEqual(stdout.getvalue(), self.path.read_text())
        self.assertNotIn("privado", stdout.getvalue())
        self.assertEqual(json.loads(stdout.getvalue())["evento"], "consulta")

    @patch("activity.sys.stdout")
    def test_broken_pipe_preserves_file(self, stdout):
        stdout.write.side_effect = BrokenPipeError()
        activity.event("orden")
        self.assertEqual(json.loads(self.path.read_text())["evento"], "orden")

    @patch("activity.sys.stdout", new_callable=StringIO)
    @patch("activity.sys.stderr")
    def test_unavailable_directory(self, stderr, stdout):
        with patch.object(activity, "LOG_PATH", self.path / "missing"):
            activity.event("orden")
        stderr.write.assert_called()
        self.assertEqual(json.loads(stdout.getvalue())["evento"], "orden")

    @patch("miscelaneos.requests.post", side_effect=requests.Timeout("TOKEN_PRIVADO"))
    def test_telegram_failure_omits_secrets(self, post):
        self.assertFalse(send_telegram_notification("MENSAJE", "TOKEN_PRIVADO", "CHAT_ID"))
        line = self.path.read_text()
        self.assertEqual(json.loads(line)["evento"], "telegram.sin_confirmar")
        self.assertNotRegex(line, "TOKEN_PRIVADO|MENSAJE|CHAT_ID")
