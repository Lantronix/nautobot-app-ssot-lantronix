"""Tables. Nautobot looks them up here by name."""

from __future__ import annotations

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, ToggleColumn

from .models import SlcCertificatePin


class SlcCertificatePinTable(BaseTable):
    pk = ToggleColumn()
    device = tables.Column(linkify=True)
    display_pin = tables.Column(verbose_name="Certificate SHA-256", orderable=False)
    address = tables.Column(linkify=lambda record: record.get_absolute_url())
    secrets_group = tables.Column(linkify=True)
    actions = ButtonsColumn(SlcCertificatePin)

    class Meta(BaseTable.Meta):
        model = SlcCertificatePin
        fields = ("pk", "device", "address", "display_pin", "secrets_group", "actions")
        default_columns = fields
