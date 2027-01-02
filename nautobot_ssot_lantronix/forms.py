"""Forms. Nautobot looks them up here by name, as it does the filter sets in ``filters``."""

from __future__ import annotations

from django import forms
from nautobot.apps.forms import DynamicModelChoiceField, NautobotFilterForm, NautobotModelForm
from nautobot.dcim.models import Device
from nautobot.extras.models import SecretsGroup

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
        return slccheck.check_pin(value)
    except ValueError as exc:
        raise forms.ValidationError(str(exc)) from None


def offer_note(pin, initial) -> str:
    """What changes when the form was opened from an offered certificate for an SLC that has a
    pin: the values it replaces."""
    if not pin.present_in_database:
        return ""
    changes = []
    cert, address = initial.get("cert_sha256"), initial.get("address")
    if cert and str(cert) not in (pin.cert_sha256, pin.display_pin):
        changes.append(f"certificate {pin.display_pin}")
    if address and str(address) != pin.address:
        changes.append(f"address {pin.address}")
    if not changes:
        return ""
    return f"Saving replaces the pinned {' and the pinned '.join(changes)}."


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

    secrets_group = DynamicModelChoiceField(
        queryset=SecretsGroup.objects.all(),
        help_text="The login for this SLC: a group named in slc_check_secrets_groups, with a "
        "REST username and password.",
    )

    class Meta:
        model = SlcCertificatePin
        fields = ["device", "cert_sha256", "address", "secrets_group", "tags"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        note = offer_note(self.instance, self.initial)
        if note:
            self.fields["cert_sha256"].help_text += f" {note}"

    def clean_cert_sha256(self):
        return clean_pin(self.cleaned_data.get("cert_sha256"))
