"""Forms. Nautobot looks them up here by name, as it does the filter sets in ``filters``."""

from __future__ import annotations

from django import forms
from nautobot.apps.forms import DynamicModelChoiceField, NautobotFilterForm, NautobotModelForm
from nautobot.dcim.models import Device

from .constants import MANUFACTURER
from .models import SlcCertificatePin
from .percepxion import slccheck


def slc_devices():
    return Device.objects.filter(device_type__manufacturer__name=MANUFACTURER)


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
