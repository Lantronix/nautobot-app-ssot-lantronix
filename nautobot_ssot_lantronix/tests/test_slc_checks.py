"""Direct SLC checks run by the change watch. Runs under nautobot-server test. No network: the
SLC read, the certificate read and the chat sender are patched."""

import os
from dataclasses import replace
from unittest import mock

from ..percepxion.chat import Target
from ..percepxion.slccheck import FACTORY_PINS, SlcError, SlcPort, SlcRead
from .test_event_sync import A, _WatchWorld, watched

PIN = "ab" * 32
OFFERED = "cd" * 32
CHECKS = "nautobot_ssot_lantronix.slc_checks.slccheck"


class _SlcWorld(_WatchWorld):
    def setUp(self):
        super().setUp()
        from django.conf import settings
        from nautobot.dcim.models import Device
        from nautobot.extras.choices import (
            SecretsGroupAccessTypeChoices as Access,
        )
        from nautobot.extras.choices import (
            SecretsGroupSecretTypeChoices as Kind,
        )
        from nautobot.extras.models import Secret, SecretsGroup, SecretsGroupAssociation

        self.reads, self.offers, self.posts = [], [], []
        self.app = {
            "slc_check_secrets_groups": ["SLC check login"],
            "slc_check_networks": ["192.0.2.0/24"],
        }
        conf = {
            **settings.PLUGINS_CONFIG,
            "nautobot_ssot_lantronix": {
                **settings.PLUGINS_CONFIG.get("nautobot_ssot_lantronix", {}),
                **self.app,
            },
        }
        self.app = conf["nautobot_ssot_lantronix"]
        self.slc_ports = {1: SlcPort(1, "Managed", "sw1")}
        self.read_error = None
        for patcher in (
            mock.patch.dict(os.environ, {"LX_SLC_USER": "portcheck", "LX_SLC_PASS": "pw"}),
            mock.patch.object(settings, "PLUGINS_CONFIG", conf),
            mock.patch.object(settings, "METRICS_AUTHENTICATED", True),
            mock.patch(f"{CHECKS}.read_ports", side_effect=self.read),
            mock.patch(
                f"{CHECKS}.offered_fingerprint",
                side_effect=lambda host, **kw: self.offers.append(host) or OFFERED,
            ),
            mock.patch(
                "nautobot_ssot_lantronix.jobs.chat_targets",
                return_value=[Target("slack", "https://hooks.example.com/services/x")],
            ),
            mock.patch(
                "nautobot_ssot_lantronix.percepxion.chat.requests_sender",
                side_effect=lambda url, body: self.posts.append(body) or 200,
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        group = SecretsGroup.objects.create(name="SLC check login")
        for name, var, kind in (
            ("slc-user", "LX_SLC_USER", Kind.TYPE_USERNAME),
            ("slc-pass", "LX_SLC_PASS", Kind.TYPE_PASSWORD),
        ):
            secret = Secret.objects.create(
                name=name, provider="environment-variable", parameters={"variable": var}
            )
            SecretsGroupAssociation.objects.create(
                secrets_group=group, secret=secret, access_type=Access.TYPE_REST, secret_type=kind
            )
        self.slc = Device.objects.get(name="SLC-A")
        self.group = group
        self.slc._custom_field_data.update(lx_slc_check=True, lx_mgmt_ip="192.0.2.10")
        self.slc.validated_save()
        self.pin = self.make_pin(PIN)

    def make_pin(self, cert, host=None):
        from ..models import SlcCertificatePin
        from ..slc_checks import address

        pin = SlcCertificatePin(
            device=self.slc,
            cert_sha256=cert,
            address=host or address(self.slc),
            secrets_group=self.group,
        )
        pin.validated_save()
        return pin

    def read(self, host, pin, username, password, networks=()):
        self.reads.append((host, pin, username, password))
        self.networks = networks
        if self.read_error:
            raise self.read_error
        return SlcRead(dict(self.slc_ports), [], 3.1)

    def px_client(self, **kw):
        client = watched(**kw)
        client.devices = [replace(d, status="Connected") for d in client.devices]
        return client

    def check(self, due=True, **kw):
        from nautobot.dcim.models import Device

        if due:
            cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
            cf["lx_slc_checked"] = "2000-01-01T00:00:00+00:00"
            Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
        result, _ = self.watch(self.px_client(**kw))
        self.slc.refresh_from_db()
        return result

    def cf(self, key):
        return self.slc._custom_field_data.get(key)

    def port_cf(self):
        from nautobot.dcim.models import ConsoleServerPort

        return ConsoleServerPort.objects.get(device=self.slc, name="Port-01")._custom_field_data

    def offer(self):
        from ..slc_checks import offer_for

        return offer_for(self.slc)

    def titles(self):
        return [p["blocks"][0]["text"]["text"] for p in self.posts]


class SlcCheckTests(_SlcWorld):
    def test_agreement_reads_once_with_the_secrets_group_login(self):
        from nautobot.extras.models import ObjectChange

        changes = ObjectChange.objects.count()
        result = self.check()
        self.assertEqual([r[1:] for r in self.reads], [(PIN, "portcheck", "pw")])
        self.assertEqual(self.cf("lx_slc_check_status"), "ok")
        self.assertTrue(self.cf("lx_slc_last_read"))
        self.assertEqual(result.result["slc_checks"]["compared"], 1)
        # Results are written without a change record.
        self.assertEqual(ObjectChange.objects.count(), changes)

    def test_drift_needs_two_checks_then_clears_on_agreement(self):
        from nautobot.extras.models import Note

        self.slc_ports = {1: SlcPort(1, "Disconnected")}
        self.check()
        self.assertIsNone(self.port_cf().get("lx_px_drift"))
        self.check()
        cf = self.port_cf()
        self.assertEqual(
            (cf["lx_px_drift"], cf["lx_px_drift_percepxion"], cf["lx_px_drift_slc"]),
            ("state", "Managed", "Disconnected"),
        )
        self.assertTrue(Note.objects.filter(note__startswith="Lantronix SSoT, Percepxion drift"))
        self.assertEqual(self.titles(), ["Percepxion out of step on port 1"])
        self.check(a_state="Disconnected")
        self.assertIsNone(self.port_cf().get("lx_px_drift"))
        self.assertEqual(self.titles()[-1], "Percepxion back in step on port 1")

    def test_not_due_means_no_read(self):
        self.check()
        self.check(due=False)
        self.assertEqual(len(self.reads), 1)

    def test_no_pin_reads_only_the_certificate(self):
        self.pin.delete()
        self.check()
        self.assertEqual(self.reads, [])
        self.assertEqual(self.cf("lx_slc_check_status"), "awaiting_pin")
        self.assertEqual(self.offer().cert_sha256, OFFERED)

    def test_a_changed_address_sends_no_login_until_accepted(self):
        from nautobot.dcim.models import Device

        self.check()
        self.assertEqual(len(self.reads), 1)
        # Someone who can edit the device, but not pins, changes its address.
        cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
        cf["lx_mgmt_ip"] = "192.0.2.99"
        Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
        self.check()
        self.assertEqual(len(self.reads), 1)
        self.assertEqual(self.offers, ["192.0.2.99"])
        self.assertEqual(self.cf("lx_slc_check_status"), "address_changed")
        self.assertEqual(self.offer().address, "192.0.2.99")
        # Someone allowed to change pins accepts the new address.
        self.pin.address = "192.0.2.99"
        self.pin.validated_save()
        self.check()
        self.assertEqual(self.reads[-1][0], "192.0.2.99")
        self.assertEqual(self.cf("lx_slc_check_status"), "ok")

    def test_the_offer_is_the_checks_own_and_clears_once_pinned(self):
        from django.contrib.auth import get_user_model

        from ..template_content import pin_button

        admin = get_user_model().objects.create(username="pin-admin", is_superuser=True)
        self.pin.delete()
        # A device editor's custom field can't suggest a pin: only the check's record can.
        self.slc._custom_field_data["lx_slc_cert_offered"] = "EE:EE from 192.0.2.66"
        self.slc.save()
        self.assertIsNone(pin_button(admin, self.slc))
        self.check()
        button = pin_button(admin, self.slc)
        self.assertIn("address=192.0.2.10", button["url"])
        self.assertTrue(button["cert"].startswith("CD:CD:"))
        self.pin = self.make_pin(OFFERED)
        self.check()
        self.assertIsNone(self.offer())
        self.assertIsNone(pin_button(admin, self.slc))

    def test_an_offer_lasts_only_while_it_is_current(self):
        from nautobot.dcim.models import Device

        from ..models import SlcCertificateOffer

        self.pin.delete()
        self.check()
        self.assertIsNotNone(self.offer())
        # The device's address changes: the old offer isn't shown for it.
        cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
        cf["lx_mgmt_ip"] = "192.0.2.99"
        Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
        self.slc.refresh_from_db()
        self.assertIsNone(self.offer())
        # A probe that gets no certificate clears it.
        with mock.patch(
            f"{CHECKS}.offered_fingerprint", side_effect=SlcError("unreachable", "No answer")
        ):
            self.check()
        self.assertFalse(SlcCertificateOffer.objects.filter(device=self.slc))
        # So does turning the check off.
        self.check()
        self.assertTrue(SlcCertificateOffer.objects.filter(device=self.slc))
        self.slc._custom_field_data["lx_slc_check"] = False
        self.slc.validated_save()
        self.check()
        self.assertFalse(SlcCertificateOffer.objects.filter(device=self.slc))

    def test_the_device_has_no_pin_field(self):
        from nautobot.extras.models import CustomField

        self.assertFalse(
            CustomField.objects.filter(key__in=["lx_slc_cert_sha256", "lx_slc_pin_bound"])
        )
        self.slc._custom_field_data["lx_slc_cert_sha256"] = OFFERED
        self.slc.validated_save()
        self.check()
        self.assertEqual(self.reads[-1][1], PIN)

    def test_pin_validation(self):
        from django.core.exceptions import ValidationError

        self.pin.delete()
        colon = ":".join(["AB"] * 32)
        self.assertEqual(self.make_pin(colon).cert_sha256, PIN)
        self.slc.lx_slc_pin.delete()
        self.slc.refresh_from_db()
        for cert, host, field in (
            ("abc", None, "cert_sha256"),
            (PIN, "127.0.0.1", "address"),
            (PIN, "198.51.100.7", "address"),  # outside slc_check_networks
            (PIN, "not-an-ip", "address"),
            (next(iter(FACTORY_PINS)), None, "cert_sha256"),
        ):
            with self.subTest(cert=cert, host=host), self.assertRaises(ValidationError) as ctx:
                self.make_pin(cert, host)
            self.assertIn(field, ctx.exception.message_dict)

    def test_pin_mismatch_records_the_offered_certificate(self):
        self.read_error = SlcError("pin_mismatch", "The SLC's certificate doesn't match the pin")
        self.check()
        self.assertEqual(self.cf("lx_slc_check_status"), "pin_mismatch")
        self.assertEqual(self.offer().cert_sha256, OFFERED)

    def test_a_secrets_group_not_allowed_sends_no_login(self):
        self.app["slc_check_secrets_groups"] = ["Some other group"]
        self.check()
        self.assertEqual((self.reads, self.cf("lx_slc_check_status")), ([], "no_login"))
        self.assertIn("isn't listed", self.cf("lx_slc_check_detail"))

    def test_allowed_networks_reach_the_reader(self):
        self.app["slc_check_networks"] = ["192.0.2.0/24"]
        self.check()
        self.assertEqual([str(n) for n in self.networks], ["192.0.2.0/24"])
        self.app["slc_check_networks"] = ["nope"]
        self.check()
        self.assertEqual((len(self.reads), self.cf("lx_slc_check_status")), (1, "no_address"))

    def test_no_secrets_group_means_no_read(self):
        # A group of the device's own changes nothing: its editors could pick another site's.
        self.slc.secrets_group = self.group
        self.slc.validated_save()
        self.pin.secrets_group = None
        self.pin.save()
        self.check()
        self.assertEqual((self.reads, self.cf("lx_slc_check_status")), ([], "no_login"))

    def test_the_login_is_the_pins_not_the_devices(self):
        from nautobot.extras.models import SecretsGroup

        other = SecretsGroup.objects.create(name="Another site")
        self.app["slc_check_secrets_groups"].append("Another site")
        self.slc.secrets_group = other
        self.slc.validated_save()
        self.check()
        self.assertEqual([r[2:] for r in self.reads], [("portcheck", "pw")])

    def test_dates_a_device_editor_wrote_dont_stop_the_checks(self):
        from nautobot.dcim.models import Device

        for value, reads in (("2000-01-01T00:00:00", 1), ("2999-01-01T00:00:00+00:00", 2)):
            cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
            cf["lx_slc_checked"] = value
            Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
            self.check(due=False)
            self.assertEqual(len(self.reads), reads, value)

    def test_a_hostname_cant_add_a_link_to_a_note(self):
        from nautobot.core.templatetags.helpers import render_markdown
        from nautobot.extras.models import Note

        self.slc_ports = {1: SlcPort(1, "Managed", "[sign in](https://evil.example)")}
        self.check()
        self.check()
        note = Note.objects.get(note__startswith="Lantronix SSoT, Percepxion drift")
        html = str(render_markdown(note.note))
        self.assertIn("evil.example", html)
        self.assertNotIn("<a ", html)

    def test_percepxion_offline_skips_the_read(self):
        from nautobot.dcim.models import Device

        cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
        cf["lx_slc_checked"] = "2000-01-01T00:00:00+00:00"
        Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
        self.watch(watched())  # device status not Connected
        self.slc.refresh_from_db()
        self.assertEqual((self.reads, self.cf("lx_slc_check_status")), ([], "percepxion_offline"))

    def test_turning_the_check_off_clears_drift(self):
        self.slc_ports = {1: SlcPort(1, "Disconnected")}
        self.check()
        self.check()
        self.slc._custom_field_data["lx_slc_check"] = False
        self.slc.validated_save()
        self.check()
        self.assertIsNone(self.port_cf().get("lx_px_drift"))
        self.assertEqual(len(self.reads), 2)

    def test_metrics(self):
        from ..metrics import metric_lantronix

        self.slc_ports = {1: SlcPort(1, "Disconnected")}
        self.check()
        self.check()
        fams = {f.name: f for f in metric_lantronix()}
        drift = [s for s in fams["lantronix_percepxion_drift"].samples]
        self.assertEqual(
            [(s.labels["device_id"], s.labels["port"], s.labels["kind"], s.value) for s in drift],
            [(A, "1", "state", 1.0)],
        )
        up = fams["lantronix_slc_check_up"].samples
        self.assertEqual([(s.labels["device_id"], s.value) for s in up], [(A, 1.0)])

    def test_metrics_without_a_login_name_no_device(self):
        from django.conf import settings

        from ..metrics import metric_lantronix

        self.slc_ports = {1: SlcPort(1, "Disconnected")}
        self.check()
        self.check()
        with mock.patch.object(settings, "METRICS_AUTHENTICATED", False):
            fams = list(metric_lantronix())
            self.assertEqual({f.name[:20] for f in fams}, {"percepxion_exporter_"})
            self.app["metrics_without_login"] = True
            self.assertIn("percepxion_device_up", {f.name for f in metric_lantronix()})


class SlcPinPermissionTests(_SlcWorld):
    """Editing a device doesn't let anyone pin, re-pin or move a pin: the model has its own
    permissions, applied by Nautobot's views and REST API."""

    URL = "/api/plugins/ssot-lantronix/slc-certificate-pins/"

    def make_user(self, name, actions_by_model):
        from django.contrib.auth import get_user_model
        from django.contrib.contenttypes.models import ContentType
        from nautobot.users.models import ObjectPermission

        user = get_user_model().objects.create(username=name)
        for model, actions in actions_by_model.items():
            perm = ObjectPermission.objects.create(name=f"{name} {model.__name__}", actions=actions)
            perm.object_types.add(ContentType.objects.get_for_model(model))
            perm.users.add(user)
        self.client.force_login(user)
        return {"HTTP_ACCEPT": "application/json"}

    def test_a_device_editor_cant_pin_or_move_a_pin(self):
        from nautobot.dcim.models import Device

        from ..models import SlcCertificatePin

        auth = self.make_user("editor", {Device: ["view", "change"]})
        body = {"device": str(self.slc.pk), "cert_sha256": OFFERED, "address": "192.0.2.99"}
        self.pin.delete()
        # The token works: the editor may change the device itself.
        r = self.client.patch(
            f"/api/dcim/devices/{self.slc.pk}/",
            {"comments": "edited"},
            content_type="application/json",
            **auth,
        )
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.post(self.URL, body, content_type="application/json", **auth)
        self.assertEqual(r.status_code, 403, r.content)
        self.pin = self.make_pin(PIN)
        r = self.client.patch(
            f"{self.URL}{self.pin.pk}/",
            {"address": "192.0.2.99"},
            content_type="application/json",
            **auth,
        )
        self.assertIn(r.status_code, (403, 404))
        r = self.client.get(
            f"/plugins/ssot-lantronix/slc-certificate-pins/{self.pin.pk}/edit/", **auth
        )
        self.assertIn(r.status_code, (302, 403, 404))
        self.pin.refresh_from_db()
        self.assertEqual((self.pin.cert_sha256, str(self.pin.address)), (PIN, self.pin.address))
        self.assertEqual(SlcCertificatePin.objects.count(), 1)

    def test_a_pin_admin_pins_in_the_colon_form_and_it_is_change_logged(self):
        from nautobot.dcim.models import Device
        from nautobot.extras.models import ObjectChange, SecretsGroup

        from ..models import SlcCertificatePin

        # Choosing the SLC and the login needs view on them, as for any related object.
        auth = self.make_user(
            "pinner",
            {
                SlcCertificatePin: ["view", "add", "change"],
                Device: ["view"],
                SecretsGroup: ["view"],
            },
        )
        self.pin.delete()
        colon = ":".join(["CD"] * 32)
        body = {
            "device": str(self.slc.pk),
            "cert_sha256": colon,
            "address": "192.0.2.99",
            "secrets_group": str(self.group.pk),
        }
        r = self.client.post(self.URL, body, content_type="application/json", **auth)
        self.assertEqual(r.status_code, 201, r.content)
        listed = self.client.get(self.URL, **auth)
        self.assertEqual(listed.json()["count"], 1)
        pin = SlcCertificatePin.objects.get(device=self.slc)
        self.assertEqual((pin.cert_sha256, pin.address), (OFFERED, "192.0.2.99"))
        self.assertEqual(pin.secrets_group, self.group)
        self.assertTrue(ObjectChange.objects.filter(changed_object_id=pin.pk))
        r = self.client.post(
            self.URL, {**body, "address": "127.0.0.1"}, content_type="application/json", **auth
        )
        self.assertEqual(r.status_code, 400)
        SecretsGroup.objects.create(name="Core routers")
        group = SecretsGroup.objects.get(name="Core routers")
        pin.delete()
        r = self.client.post(
            self.URL, {**body, "secrets_group": str(group.pk)}, content_type="application/json"
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("slc_check_secrets_groups", r.content.decode())

    def test_every_pin_page_renders(self):
        # The list page looks its filter set and forms up by module and name; a missing one is
        # a server error.
        from django.contrib.auth import get_user_model

        admin = get_user_model().objects.create(username="root", is_superuser=True, is_staff=True)
        self.client.force_login(admin)
        base = "/plugins/ssot-lantronix/slc-certificate-pins/"
        one = f"{base}{self.pin.pk}/"
        for url in (
            base,
            f"{base}?q=slc",
            f"{base}?device={self.slc.pk}",
            f"{base}add/",
            one,
            f"{one}edit/",
            f"{one}delete/",
            f"{one}changelog/",
            f"{one}notes/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_replacing_a_pin_shows_what_it_replaces(self):
        from django.contrib.auth import get_user_model

        self.read_error = SlcError("pin_mismatch", "The SLC's certificate doesn't match the pin")
        self.check()
        admin = get_user_model().objects.create(username="root", is_superuser=True, is_staff=True)
        self.client.force_login(admin)
        page = self.client.get(f"/dcim/devices/{self.slc.pk}/").content.decode()
        self.assertIn("Replace pinned certificate", page)
        self.assertIn(self.pin.display_pin, page)
        edit = f"/plugins/ssot-lantronix/slc-certificate-pins/{self.pin.pk}/edit/"
        new = ":".join(["CD"] * 32)
        form = self.client.get(edit, {"cert_sha256": new, "address": "192.0.2.99"})
        self.assertContains(form, f"Saving replaces the pinned certificate {self.pin.display_pin}")
        self.assertContains(form, "the pinned address 192.0.2.10")
        self.assertNotContains(self.client.get(edit), "Saving replaces")
