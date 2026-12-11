from django.apps import AppConfig


class SignalProspectConfig(AppConfig):
    name = "signalprospect"
    # Keep the v0.1 table name, migration history, and Django permissions.
    label = "public_leads"
    verbose_name = "SignalProspect"
