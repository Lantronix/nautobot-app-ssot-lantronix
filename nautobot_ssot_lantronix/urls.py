"""UI routes, mounted by Nautobot at /plugins/ssot-lantronix/."""

from nautobot.apps.urls import NautobotUIViewSetRouter

from .pins import SlcCertificatePinUIViewSet

router = NautobotUIViewSetRouter()
router.register("slc-certificate-pins", SlcCertificatePinUIViewSet)

urlpatterns = router.urls
