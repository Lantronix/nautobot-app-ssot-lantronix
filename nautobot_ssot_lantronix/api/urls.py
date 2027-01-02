"""API routes, mounted by Nautobot at /api/plugins/ssot-lantronix/."""

from django.urls import path
from nautobot.apps.api import OrderedDefaultRouter

from . import views

router = OrderedDefaultRouter()
router.register("slc-certificate-pins", views.SlcCertificatePinViewSet)

urlpatterns = [path("events/", views.EventsView.as_view(), name="events"), *router.urls]
