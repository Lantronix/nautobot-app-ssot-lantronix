"""REST serializers for the app's models."""

from __future__ import annotations

from nautobot.apps.api import NautobotModelSerializer
from rest_framework import serializers

from ..models import SlcCertificatePin
from ..percepxion import slccheck


class SlcCertificatePinSerializer(NautobotModelSerializer):
    # Accepts the colon form; stored as 64 lowercase hex digits.
    cert_sha256 = serializers.CharField(max_length=200)

    class Meta:
        model = SlcCertificatePin
        fields = "__all__"

    def validate_cert_sha256(self, value):
        try:
            return slccheck.normalize_pin(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None
