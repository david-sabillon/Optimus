from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone


@override_settings(
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class LockoutTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user("testuser", password="valid")
        self.alert = self.enterContext(patch("panel.security.send_telegram_notification"))
        self.enterContext(patch("panel.security.read_config", return_value={"bot_token": "fake", "chat_id": 1}))

    def login(self, password="invalid", ip="192.0.2.1", peer="127.0.0.1", username="testuser"):
        return self.client.post("/entrar/", {"username": username, "password": password},
                                HTTP_HOST="ras", REMOTE_ADDR=peer, HTTP_X_FORWARDED_FOR=ip,
                                HTTP_X_FORWARDED_PROTO="https")

    def test_block_and_expire(self):
        from axes.models import AccessFailureLog
        now = timezone.now()
        for i in range(4):
            self.assertEqual(self.login(username=f"user{i}").status_code, 200)
        self.assertContains(self.login(), "Acceso bloqueado", status_code=429)
        self.assertEqual(AccessFailureLog.objects.count(), 5)
        self.assertEqual(self.login("valid", ip="203.0.113.1, 192.0.2.1").status_code, 429)
        self.assertEqual(self.login("valid", ip="192.0.2.2").status_code, 302)
        self.client.logout()
        with patch("axes.handlers.proxy.now", return_value=now + timedelta(minutes=29)):
            self.assertEqual(self.login("valid").status_code, 429)
        self.alert.assert_called_once()
        self.assertIn("192.0.2.1", self.alert.call_args.args[0])
        with patch("axes.handlers.proxy.now", return_value=now + timedelta(minutes=31)):
            self.assertEqual(self.login("valid").status_code, 302)

    def test_success_resets_and_direct_peer_cannot_spoof(self):
        for i in range(4):
            self.login()
        self.assertEqual(self.login("valid").status_code, 302)
        self.client.logout()
        self.assertEqual(self.login().status_code, 200)
        for i in range(5):
            result = self.login(ip=f"192.0.2.{i}", peer="203.0.113.3")
        self.assertEqual(result.status_code, 429)
        self.alert.assert_called_once()
        self.assertIn("203.0.113.3", self.alert.call_args.args[0])
