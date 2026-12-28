from django.apps import AppConfig


class PanelConfig(AppConfig):
    name = "panel"

    def ready(self):
        from axes.signals import user_locked_out
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
        from .security import notify_lockout, login_ok, logout, login_failed

        user_logged_in.connect(login_ok, dispatch_uid="panel.login")
        user_logged_out.connect(logout, dispatch_uid="panel.logout")
        user_login_failed.connect(login_failed, dispatch_uid="panel.failed")

        user_locked_out.connect(notify_lockout, dispatch_uid="panel.notify_lockout")
