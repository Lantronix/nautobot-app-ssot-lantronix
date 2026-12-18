"""Direct SLC checks run by the change watch. Runs under nautobot-server test. No network: the
SLC read, the certificate read and the chat sender are patched."""

import os
from dataclasses import replace
from unittest import mock

from ..percepxion.chat import Target
from ..percepxion.slccheck import SlcError, SlcPort, SlcRead
from .test_event_sync import A, _WatchWorld, watched

PIN = "ab" * 32
OFFERED = "cd" * 32
CHECKS = "nautobot_ssot_lantronix.slc_checks.slccheck"


class SlcCheckTests(_WatchWorld):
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
        self.slc.secrets_group = group
        self.slc._custom_field_data.update(lx_slc_check=True, lx_slc_cert_sha256=PIN)
        self.slc.validated_save()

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

    def titles(self):
        return [p["blocks"][0]["text"]["text"] for p in self.posts]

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
        self.slc._custom_field_data["lx_slc_cert_sha256"] = ""
        self.slc.validated_save()
        self.check()
        self.assertEqual(self.reads, [])
        self.assertEqual(self.cf("lx_slc_check_status"), "awaiting_pin")
        self.assertTrue(self.cf("lx_slc_cert_offered").startswith("CD:CD:"))

    def test_a_changed_address_sends_no_login_until_accepted(self):
        from nautobot.dcim.models import Device

        self.check()
        self.assertEqual(len(self.reads), 1)
        bound = self.cf("lx_slc_pin_bound")
        self.assertTrue(bound.startswith(PIN + "@"))
        cf = dict(Device.objects.get(pk=self.slc.pk)._custom_field_data)
        cf["lx_mgmt_ip"] = "192.0.2.99"
        Device.objects.filter(pk=self.slc.pk).update(_custom_field_data=cf)
        self.check()
        self.assertEqual(len(self.reads), 1)
        self.assertEqual(self.offers, ["192.0.2.99"])
        self.assertEqual(self.cf("lx_slc_check_status"), "address_changed")
        self.assertTrue(self.cf("lx_slc_cert_offered").endswith("from 192.0.2.99"))
        # An administrator who can edit the device accepts the new address.
        self.slc._custom_field_data["lx_slc_pin_bound"] = ""
        self.slc.validated_save()
        self.check()
        self.assertEqual(self.reads[-1][0], "192.0.2.99")
        self.assertEqual(self.cf("lx_slc_pin_bound"), f"{PIN}@192.0.2.99")

    def test_pin_mismatch_records_the_offered_certificate(self):
        self.read_error = SlcError("pin_mismatch", "The SLC's certificate doesn't match the pin")
        self.check()
        self.assertEqual(self.cf("lx_slc_check_status"), "pin_mismatch")
        self.assertTrue(self.cf("lx_slc_cert_offered").startswith("CD:CD:"))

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
        self.slc.secrets_group = None
        self.slc.validated_save()
        self.check()
        self.assertEqual((self.reads, self.cf("lx_slc_check_status")), ([], "no_login"))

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
