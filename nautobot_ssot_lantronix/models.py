"""SLC certificate pins for the direct SLC check.

A pin is the only thing that lets the check send a login to an SLC: the certificate the SLC must
offer, the one address the login may go to, and the Secrets Group that holds the login. It's its
own object with its own permissions, so whoever may edit an SLC's device can turn the check on and
change the device's address but can't redirect the login or choose another. Grant add and change
on SLC certificate pins only to those who may decide where the check's login goes.

The certificate an unpinned SLC offers is kept in ``SlcCertificateOffer``, written only by the
check: it has no edit view or API, so a device editor can't plant a fingerprint for someone to pin.
"""

from __future__ import annotations

import ipaddress

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from nautobot.apps.models import BaseModel, PrimaryModel

from .constants import MANUFACTURER
from .percepxion import slccheck

_ANY = (ipaddress.ip_network("0.0.0.0/0"), ipaddress.ip_network("::/0"))


def configured_groups() -> tuple[str, ...]:
    """The Secrets Group names in ``slc_check_secrets_groups``."""
    from .slc_checks import allowed_groups

    config = settings.PLUGINS_CONFIG.get("nautobot_ssot_lantronix", {})
    return allowed_groups(config.get("slc_check_secrets_groups"))


def configured_networks():
    """``slc_check_networks``, or None when unset or not valid."""
    raw = settings.PLUGINS_CONFIG.get("nautobot_ssot_lantronix", {}).get("slc_check_networks")
    try:
        return slccheck.parse_networks(raw) or None
    except ValueError:
        return None


class SlcCertificatePin(PrimaryModel):
    """The certificate an SLC must offer, and the address the check's login may go to."""

    device = models.OneToOneField(
        to="dcim.Device",
        on_delete=models.CASCADE,
        related_name="lx_slc_pin",
        help_text="The SLC. Its SLC check custom field turns the check on.",
    )
    cert_sha256 = models.CharField(
        max_length=64,
        verbose_name="Certificate SHA-256",
        help_text="The SLC's certificate fingerprint. Colons and upper case are accepted.",
    )
    address = models.CharField(
        max_length=45,
        help_text="The only address the check sends this SLC's login to. When the device's "
        "address changes, the check sends no login until this matches it.",
    )
    # Here, not on the device: whoever can edit a device can change its Secrets Group.
    secrets_group = models.ForeignKey(
        to="extras.SecretsGroup",
        on_delete=models.SET_NULL,
        null=True,
        related_name="lx_slc_pins",
        help_text="The login for this SLC: a group named in slc_check_secrets_groups, with a REST "
        "username and password.",
    )

    class Meta:
        ordering = ("device",)
        verbose_name = "SLC certificate pin"

    def __str__(self):
        return f"{self.device} certificate pin" if self.device_id else "SLC certificate pin"

    @property
    def display_pin(self) -> str:
        return slccheck.pin_display(self.cert_sha256)

    def clean_fields(self, exclude=None):
        # The colon form is longer than the stored field: normalize before the length check.
        try:
            self.cert_sha256 = slccheck.normalize_pin(self.cert_sha256)
        except ValueError:
            pass  # clean() reports it
        super().clean_fields(exclude)

    def clean(self):
        super().clean()
        errors = {}
        try:
            self.cert_sha256 = slccheck.check_pin(self.cert_sha256)
        except ValueError as exc:
            errors["cert_sha256"] = str(exc)
        try:
            self.address = slccheck.check_address(self.address, configured_networks() or _ANY)
        except slccheck.SlcError as exc:
            errors["address"] = str(exc)
        if self.device_id and self.device.device_type.manufacturer.name != MANUFACTURER:
            errors["device"] = f"Pins are for {MANUFACTURER} SLCs"
        if self.secrets_group_id and self.secrets_group.name not in configured_groups():
            errors["secrets_group"] = (
                f"{self.secrets_group.name} isn't listed in slc_check_secrets_groups"
            )
        if errors:
            raise ValidationError(errors)


class SlcCertificateOffer(BaseModel):
    """The certificate the check last saw an SLC offer, where no pin let it sign in. Written only
    by the check (no form, view or API writes it); shown on the device page and used to fill in
    the pin form."""

    device = models.OneToOneField(
        to="dcim.Device", on_delete=models.CASCADE, related_name="lx_slc_offer"
    )
    cert_sha256 = models.CharField(max_length=64)
    address = models.CharField(max_length=45)
    seen = models.DateTimeField()

    class Meta:
        verbose_name = "SLC certificate offer"

    def __str__(self):
        return f"{self.device} certificate offer" if self.device_id else "SLC certificate offer"

    @property
    def display_pin(self) -> str:
        return slccheck.pin_display(self.cert_sha256)
