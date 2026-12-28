from django.apps import AppConfig


class PanelConfig(AppConfig):
    name = "panel"

    def ready(self):
        from axes.signals import user_locked_out
        from .security import notify_lockout

        user_locked_out.connect(notify_lockout, dispatch_uid="panel.notify_lockout")
