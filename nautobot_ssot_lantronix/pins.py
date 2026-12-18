"""Filters, forms, table and views for SLC certificate pins (``models.SlcCertificatePin``).

Nautobot's generic views and API apply the model's own permissions: add, change and delete on
SLC certificate pins, separate from permission to edit devices.
"""

from __future__ import annotations

import django_filters
import django_tables2 as tables
from django import forms
from nautobot.apps.filters import NautobotFilterSet, SearchFilter
from nautobot.apps.forms import DynamicModelChoiceField, NautobotFilterForm, NautobotModelForm
from nautobot.apps.tables import BaseTable, ButtonsColumn, ToggleColumn
from nautobot.apps.ui import ObjectDetailContent, ObjectFieldsPanel, SectionChoices
from nautobot.apps.views import NautobotUIViewSet
from nautobot.dcim.models import Device

from .api.serializers import SlcCertificatePinSerializer
from .constants import MANUFACTURER
from .models import SlcCertificatePin
from .percepxion import slccheck


def slc_devices():
    return Device.objects.filter(device_type__manufacturer__name=MANUFACTURER)


class SlcCertificatePinFilterSet(NautobotFilterSet):
    q = SearchFilter(filter_predicates={"device__name": "icontains", "address": "icontains"})
    device = django_filters.ModelMultipleChoiceFilter(queryset=Device.objects.all())

    class Meta:
        model = SlcCertificatePin
        fields = ["id", "device", "address", "cert_sha256"]


class SlcCertificatePinFilterForm(NautobotFilterForm):
    model = SlcCertificatePin
    q = forms.CharField(required=False, label="Search")
    device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False)


def clean_pin(value: str) -> str:
    try:
        return slccheck.normalize_pin(value)
    except ValueError as exc:
        raise forms.ValidationError(str(exc)) from None


class SlcCertificatePinForm(NautobotModelForm):
    device = DynamicModelChoiceField(
        queryset=slc_devices(), query_params={"manufacturer": MANUFACTURER}
    )
    # Long enough for the colon form (95 characters); stored as 64 hex digits.
    cert_sha256 = forms.CharField(
        max_length=200,
        label="Certificate SHA-256",
        help_text="Compare it with the SLC's own certificate first, for example "
        "openssl x509 -noout -fingerprint -sha256 -in slc.pem.",
    )

    class Meta:
        model = SlcCertificatePin
        fields = ["device", "cert_sha256", "address", "tags"]

    def clean_cert_sha256(self):
        return clean_pin(self.cleaned_data.get("cert_sha256"))


class SlcCertificatePinTable(BaseTable):
    pk = ToggleColumn()
    device = tables.Column(linkify=True)
    display_pin = tables.Column(verbose_name="Certificate SHA-256", orderable=False)
    address = tables.Column(linkify=lambda record: record.get_absolute_url())
    actions = ButtonsColumn(SlcCertificatePin)

    class Meta(BaseTable.Meta):
        model = SlcCertificatePin
        fields = ("pk", "device", "address", "display_pin", "actions")
        default_columns = fields


class SlcCertificatePinUIViewSet(NautobotUIViewSet):
    queryset = SlcCertificatePin.objects.select_related("device")
    filterset_class = SlcCertificatePinFilterSet
    filterset_form_class = SlcCertificatePinFilterForm
    form_class = SlcCertificatePinForm
    table_class = SlcCertificatePinTable
    lookup_field = "pk"
    object_detail_content = ObjectDetailContent(
        panels=(
            ObjectFieldsPanel(
                section=SectionChoices.LEFT_HALF,
                weight=100,
                fields=["device", "address", "display_pin"],
                value_transforms={},
            ),
        )
    )
    serializer_class = SlcCertificatePinSerializer
