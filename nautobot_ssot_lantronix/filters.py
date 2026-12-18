"""Filter sets. Nautobot finds it here by name for the list page's saved views and filters."""

from __future__ import annotations

import django_filters
from nautobot.apps.filters import NautobotFilterSet, SearchFilter
from nautobot.dcim.models import Device

from .models import SlcCertificatePin


class SlcCertificatePinFilterSet(NautobotFilterSet):
    q = SearchFilter(filter_predicates={"device__name": "icontains", "address": "icontains"})
    device = django_filters.ModelMultipleChoiceFilter(queryset=Device.objects.all())

    class Meta:
        model = SlcCertificatePin
        fields = ["id", "device", "address", "cert_sha256"]
