"""Views for SLC certificate pins (``models.SlcCertificatePin``).

Nautobot's generic views and API apply the model's own permissions: add, change and delete on
SLC certificate pins, separate from permission to edit devices.
"""

from __future__ import annotations

from nautobot.apps.ui import ObjectDetailContent, ObjectFieldsPanel, SectionChoices
from nautobot.apps.views import NautobotUIViewSet

from .api.serializers import SlcCertificatePinSerializer
from .filters import SlcCertificatePinFilterSet
from .forms import SlcCertificatePinFilterForm, SlcCertificatePinForm
from .models import SlcCertificatePin
from .tables import SlcCertificatePinTable


class SlcCertificatePinUIViewSet(NautobotUIViewSet):
    queryset = SlcCertificatePin.objects.select_related("device", "secrets_group")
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
                fields=["device", "address", "display_pin", "secrets_group"],
                value_transforms={},
            ),
        )
    )
    serializer_class = SlcCertificatePinSerializer
