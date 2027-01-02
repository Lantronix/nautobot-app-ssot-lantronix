"""Focused sync, sync requests, the change watch and the events URL. Runs under
nautobot-server test."""

import json
from dataclasses import replace
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from nautobot.core.testing import TransactionTestCase, create_job_result_and_run_job
from nautobot.extras.choices import JobResultStatusChoices

from ..jobs import (
    FOCUS_DELAY,
    REQUEUE_DELAY,
    TIME_LIMIT_MARGIN,
    PercepxionDataSource,
    other_sync_running,
    request_sync,
    sync_requests,
)
from ..percepxion.client import PercepxionUnavailable
from ..percepxion.events import sign
from ..percepxion.telemetry import PxPortState
from .fakes import ORG, RULES, FakeClient, cfg, device, port

MODULE = "nautobot_ssot_lantronix.jobs"
A, B = "dev-0001", "dev-0002"
SECRET = "w" * 40


def build_world():
    from django.contrib.contenttypes.models import ContentType
    from nautobot.dcim.models import (
        ConsoleServerPortTemplate,
        Device,
        DeviceType,
        Location,
        LocationType,
        Manufacturer,
    )
    from nautobot.extras.models import Status

    lantronix = Manufacturer.objects.create(name="Lantronix")
    dt = DeviceType.objects.create(manufacturer=lantronix, model="SLC9016-16E")
    for n in range(1, 17):
        ConsoleServerPortTemplate.objects.create(device_type=dt, name=f"Port-{n:02d}")
    site = LocationType.objects.create(name="Site")
    site.content_types.add(ContentType.objects.get_for_model(Device))
    active = Status.objects.get(name="Active")
    active.content_types.add(ContentType.objects.get_for_model(Device))
    Location.objects.create(name="Lab", location_type=site, status=active)


def enable_focused_job(enabled=True):
    from nautobot.extras.models import Job as JobModel

    JobModel.objects.filter(module_name=MODULE, job_class_name="PercepxionFocusedSync").update(
        enabled=enabled
    )


def state(number, attached=True, hostname="sw1"):
    if not attached:
        return PxPortState(number, "Disconnected", False)
    return PxPortState(number, "Managed", True, "Cisco", "IOS", "", "C9300", "S1", hostname)


class TwoUnits(FakeClient):
    def __init__(self, names=("a1", "b1"), states=None):
        super().__init__(
            [device(), device(B, "SLC-B", serial="000000000002")],
            [port(1, name=names[0]), port(1, name=names[1], pxid=B)],
            states=states or {A: {1: state(1)}, B: {1: state(1)}},
        )
        self.state_calls = []
        self.logins = 0

    def login(self):
        self.logins += 1

    def port_states(self, pxid, org=None):
        self.state_calls.append(pxid)
        return super().port_states(pxid, org)

    search_error = None
    searches = 0

    def iter_ports(self):
        self.searches += 1
        if self.search_error:
            raise self.search_error
        return super().iter_ports()


def watched(a_state="Managed", b_state="Managed"):
    """A client whose port search shows each unit's port 1 in the given state."""
    client = TwoUnits()
    client.ports = [
        replace(port(1, name="a1", hostname="sw1", model="C9300"), state=a_state),
        replace(port(1, name="b1", pxid=B, hostname="sw1", model="C9300"), state=b_state),
    ]
    return client


def patched(client):
    config = mock.patch.object(
        PercepxionDataSource,
        "source_config",
        new_callable=mock.PropertyMock,
        return_value=cfg(RULES),
    )
    return config, mock.patch(f"{MODULE}.PercepxionClient", return_value=client)


def run(job_class, client, **kwargs):
    config, cls = patched(client)
    with config, cls:
        return create_job_result_and_run_job(MODULE, job_class, **kwargs)


def label(device_name):
    from nautobot.dcim.models import ConsoleServerPort

    return ConsoleServerPort.objects.get(device__name=device_name, name="Port-01").label


class FocusedSyncTests(TransactionTestCase):
    databases = ("default", "job_logs")

    def setUp(self):
        super().setUp()
        cache.clear()
        build_world()
        result = run("PercepxionDataSource", TwoUnits(), dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)

    def test_only_the_requested_unit_is_read_and_changed(self):
        sync_requests().add([B])
        client = TwoUnits(names=("a1-new", "b1-new"))
        result = run("PercepxionFocusedSync", client, dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(client.state_calls, [B])
        self.assertEqual((label("SLC-A"), label("SLC-B")), ("a1", "b1-new"))
        self.assertEqual(sync_requests().take(), set())

    def test_nothing_waiting_means_no_percepxion_call(self):
        client = TwoUnits()
        result = run("PercepxionFocusedSync", client, dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(client.logins, 0)

    def test_running_sync_puts_the_request_back_for_later(self):
        from nautobot.extras.models import Job as JobModel
        from nautobot.extras.models import JobResult

        JobResult.objects.create(
            name="running",
            job_model=JobModel.objects.get(
                module_name=MODULE, job_class_name="PercepxionDataSource"
            ),
            status=JobResultStatusChoices.STATUS_STARTED,
        )
        sync_requests().add([B])
        client = TwoUnits()
        with mock.patch(f"{MODULE}.request_sync") as req:
            result = run("PercepxionFocusedSync", client, dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(client.state_calls, [])
        self.assertEqual(req.call_args.args[0], {B})
        self.assertEqual(req.call_args.kwargs["delay"], REQUEUE_DELAY)

    def test_interrupted_sync_blocks_only_until_its_time_limit(self):
        from nautobot.extras.models import Job as JobModel
        from nautobot.extras.models import JobResult

        job_model = JobModel.objects.get(module_name=MODULE, job_class_name="PercepxionDataSource")
        other = JobResult.objects.create(
            name="interrupted", job_model=job_model, status=JobResultStatusChoices.STATUS_STARTED
        )

        def blocks(age):
            other.date_started = timezone.now() - timedelta(seconds=age)
            other.save()
            return other_sync_running(None)

        self.assertEqual(job_model.time_limit, 7500)
        self.assertTrue(blocks(7500))
        self.assertFalse(blocks(7500 + 2 * TIME_LIMIT_MARGIN))
        # The limit set on the job's edit page counts; 0 there means Nautobot's default.
        for limit, effective in ((20000, 20000), (0, settings.CELERY_TASK_TIME_LIMIT)):
            JobModel.objects.filter(pk=job_model.pk).update(time_limit=limit)
            self.assertTrue(blocks(effective))
            self.assertFalse(blocks(effective + 2 * TIME_LIMIT_MARGIN))

        sync_requests().add([B])  # the interrupted run is still "started" here
        client = TwoUnits()
        result = run("PercepxionFocusedSync", client, dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(client.state_calls, [B])


class _WatchWorld(TransactionTestCase):
    databases = ("default", "job_logs")

    def setUp(self):
        super().setUp()
        cache.clear()
        build_world()
        result = run("PercepxionDataSource", TwoUnits(), dryrun=False)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)

    def watch(self, client):
        with (
            mock.patch(f"{MODULE}.app_settings.load", return_value=cfg(RULES)),
            mock.patch(f"{MODULE}.PercepxionClient", return_value=client),
            mock.patch(f"{MODULE}.request_sync") as req,
        ):
            result = create_job_result_and_run_job(MODULE, "PercepxionChangeWatch")
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        return result, req


class ChangeWatchTests(_WatchWorld):
    def test_first_check_is_a_baseline_then_a_change_requests_that_unit(self):
        result, req = self.watch(watched())
        req.assert_not_called()
        self.assertEqual(result.result, {"watched": 2, "changed": 0, "unread": 0})
        # Port search keeps the old hostname on a Disconnected port: the state decides.
        result, req = self.watch(watched(b_state="Disconnected"))
        self.assertEqual(req.call_args.args[0], {B})
        self.assertEqual(result.result["changed"], 1)

    def test_one_port_search_and_no_per_unit_reads(self):
        client = watched()
        self.watch(client)
        self.assertEqual((client.searches, client.state_calls), (1, []))

    def test_unit_missing_from_port_search_is_no_change(self):
        self.watch(watched())
        client = watched()
        client.ports = client.ports[:1]
        result, req = self.watch(client)
        req.assert_not_called()
        self.assertEqual(result.result["unread"], 1)

    def test_failed_port_search_fails_the_check_and_changes_nothing(self):
        from nautobot.extras.choices import JobResultStatusChoices as Status

        self.watch(watched())
        failing = watched()
        failing.search_error = PercepxionUnavailable("POST /v3/port/search returned HTTP 500")
        with (
            mock.patch(f"{MODULE}.app_settings.load", return_value=cfg(RULES)),
            mock.patch(f"{MODULE}.PercepxionClient", return_value=failing),
        ):
            result = create_job_result_and_run_job(MODULE, "PercepxionChangeWatch")
        self.assertEqual(result.status, Status.STATUS_FAILURE)
        result, req = self.watch(watched())
        req.assert_not_called()  # fingerprints survived the failed check

    def test_only_units_in_nautobot_are_watched(self):
        from nautobot.dcim.models import Device

        Device.objects.filter(name="SLC-B").delete()
        self.watch(watched())
        result, req = self.watch(watched(b_state="Disconnected"))
        req.assert_not_called()
        self.assertEqual(result.result["watched"], 1)


class WatchMetricsTests(_WatchWorld):
    """The snapshot the change watch stores and the metrics Nautobot serves from it."""

    def families(self):
        from django.conf import settings

        from ..metrics import metric_lantronix

        with mock.patch.object(settings, "METRICS_AUTHENTICATED", True):
            return {f.name: f for f in metric_lantronix()}

    def value(self, family, **labels):
        for sample in self.families()[family].samples:
            if all(sample.labels.get(k) == v for k, v in labels.items()):
                return sample.value
        return None

    def test_watch_snapshot_is_served_without_calling_percepxion(self):
        client = watched(b_state="Disconnected")
        self.watch(client)
        logins = client.logins
        self.assertEqual(self.value("percepxion_exporter_up"), 1)
        self.assertEqual(self.value("percepxion_port_attached", device_id=A, port="1"), 1)
        self.assertEqual(self.value("percepxion_port_attached", device_id=B, port="1"), 0)
        self.assertEqual(
            self.value("percepxion_port_state", device_id=A, port="1", state="Managed"), 1
        )
        self.assertEqual(client.logins, logins)

    def test_no_snapshot_reports_down(self):
        self.assertEqual(self.value("percepxion_exporter_up"), 0)

    def test_failed_watch_counts_an_error_and_keeps_the_last_read(self):
        self.watch(watched())
        failing = watched()
        failing.search_error = PercepxionUnavailable("POST /v3/port/search returned HTTP 500")
        with (
            mock.patch(f"{MODULE}.app_settings.load", return_value=cfg(RULES)),
            mock.patch(f"{MODULE}.PercepxionClient", return_value=failing),
        ):
            create_job_result_and_run_job(MODULE, "PercepxionChangeWatch")
        self.assertEqual(self.value("percepxion_exporter_errors", stage="port_search"), 1)
        self.assertIsNotNone(self.value("percepxion_device_up", device_id=A))

    def test_open_drift_is_a_metric(self):
        from nautobot.dcim.models import ConsoleServerPort

        self.watch(watched())
        csp = ConsoleServerPort.objects.get(device__name="SLC-A", name="Port-01")
        csp._custom_field_data["lx_drift"] = "disconnected"
        csp.save()
        self.assertEqual(
            self.value("lantronix_cable_drift", device_id=A, port="1", kind="disconnected"), 1
        )
        csp._custom_field_data["lx_drift"] = None
        csp.save()
        self.assertIsNone(self.value("lantronix_cable_drift", device_id=A))


class ChatSyncTests(_WatchWorld):
    """Chat posts from real job runs. No network: the sender is patched."""

    def setUp(self):
        super().setUp()
        from ..percepxion.chat import Target

        self.posts = []
        for patcher in (
            mock.patch(
                f"{MODULE}.chat_targets",
                return_value=[Target("slack", "https://hooks.example.com/services/x")],
            ),
            mock.patch(
                "nautobot_ssot_lantronix.percepxion.chat.requests_sender",
                side_effect=lambda url, body: self.posts.append(body) or 200,
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def titles(self):
        return [p["blocks"][0]["text"]["text"] for p in self.posts]

    def sync(self, states, dryrun=False):
        result = run("PercepxionDataSource", TwoUnits(states=states), dryrun=dryrun)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)

    def test_detach_posts_once_and_no_change_posts_nothing(self):
        self.sync({A: {1: state(1)}, B: {1: state(1)}})
        self.assertEqual(self.posts, [])
        self.sync({A: {1: state(1, attached=False)}, B: {1: state(1)}})
        self.assertEqual(self.titles(), ["Device removed from port 1"])
        self.assertIn("via Nautobot", self.posts[0]["blocks"][2]["elements"][0]["text"])

    def test_a_dry_run_posts_nothing(self):
        self.sync({A: {1: state(1, attached=False)}, B: {1: state(1)}}, dryrun=True)
        self.assertEqual(self.posts, [])


class ChatTargetsTests(TestCase):
    def test_webhook_url_from_a_nautobot_secret(self):
        from nautobot.extras.models import Secret

        from ..jobs import chat_targets

        Secret.objects.create(
            name="Chat hook", provider="environment-variable", parameters={"variable": "LX_HOOK"}
        )
        hooks = [{"format": "teams", "secret": "Chat hook"}]
        conf = {"nautobot_ssot_lantronix": {"chat_webhooks": hooks}}
        with (
            mock.patch.dict("os.environ", {"LX_HOOK": "https://hooks.example.com/abc"}),
            mock.patch.object(settings, "PLUGINS_CONFIG", conf),
        ):
            (target,) = chat_targets()
        self.assertEqual((target.format, target.url), ("teams", "https://hooks.example.com/abc"))

    def test_a_missing_secret_turns_chat_off_without_naming_a_url(self):
        from ..jobs import chat_targets

        logger = mock.Mock()
        hooks = [{"format": "slack", "secret": "nope"}]
        conf = {"nautobot_ssot_lantronix": {"chat_webhooks": hooks}}
        with mock.patch.object(settings, "PLUGINS_CONFIG", conf):
            self.assertEqual(chat_targets(logger), [])
        self.assertIn("no Secret by that name", logger.error.call_args.args[0])


class RequestSyncTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create(username="px-sync")
        enable_focused_job()

    def test_requests_join_one_waiting_job(self):
        from nautobot.extras.models import JobResult

        with mock.patch.object(JobResult, "enqueue_job") as enqueue:
            self.assertTrue(request_sync([A], self.user))
            self.assertFalse(request_sync([B, A], self.user))
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.args[1], self.user)
        self.assertEqual(enqueue.call_args.kwargs["celery_kwargs"], {"countdown": FOCUS_DELAY})
        self.assertFalse(enqueue.call_args.kwargs["job_kwargs"]["dryrun"])
        self.assertEqual(sync_requests().take(), {A, B})

    def test_disabled_job_refuses_and_keeps_the_devices_for_later(self):
        from nautobot.extras.models import JobResult

        enable_focused_job(False)
        with self.assertRaises(RuntimeError):
            request_sync([A], self.user)
        enable_focused_job(True)
        with mock.patch.object(JobResult, "enqueue_job") as enqueue:
            self.assertTrue(request_sync([B], self.user))
        enqueue.assert_called_once()
        self.assertEqual(sync_requests().take(), {A, B})


APP = {
    "url": "https://px.example/api",
    "username": "u",
    "password": "p",
    "organization_id": ORG,
    "default_location": "Lab",
    "webhook_secrets": [SECRET],
    "sync_user": "px-sync",
}


def plugins(**app):
    return {**settings.PLUGINS_CONFIG, "nautobot_ssot_lantronix": {**APP, **app}}


def event(event_id="evt-1", event_type="percepxion.port.attached_changed", org=ORG, pxid=A):
    return json.dumps(
        {
            "spec_version": "1",
            "id": event_id,
            "type": event_type,
            "source": "test",
            "occurred_at": "2026-11-24T00:00:00Z",
            "tenant_id": org,
            "device": {"id": pxid, "name": "SLC-A", "serial": "1", "model": "SLC9016"},
            "data": {"port": 3, "change": "detached"},
        }
    ).encode()


class EventsViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create(username="px-sync")
        enable_focused_job()
        self.url = reverse("plugins-api:nautobot_ssot_lantronix-api:events")

    def post(self, body, secret=SECRET, headers=None):
        h = sign(secret, body) if headers is None else headers
        extra = {f"HTTP_{k.upper().replace('-', '_')}": v for k, v in h.items()}
        return self.client.post(self.url, body, content_type="application/json", **extra)

    def test_signed_event_requests_a_focused_sync_as_the_sync_user(self):
        with (
            override_settings(PLUGINS_CONFIG=plugins()),
            mock.patch("nautobot_ssot_lantronix.api.views.request_sync") as req,
        ):
            self.assertEqual(self.post(event()).status_code, 202)
            self.assertEqual(self.post(event()).status_code, 204)  # same event ID
        req.assert_called_once_with([A], self.user)

    def test_other_event_types_are_ignored(self):
        with (
            override_settings(PLUGINS_CONFIG=plugins()),
            mock.patch("nautobot_ssot_lantronix.api.views.request_sync") as req,
        ):
            r = self.post(event(event_type="percepxion.rule.triggered"))
        self.assertEqual(r.status_code, 204)
        req.assert_not_called()

    def test_refusals(self):
        body = event()
        with (
            override_settings(PLUGINS_CONFIG=plugins()),
            mock.patch("nautobot_ssot_lantronix.api.views.request_sync") as req,
        ):
            self.assertEqual(self.post(body, secret="x" * 40).status_code, 401)
            self.assertEqual(self.post(body, headers={}).status_code, 401)
            self.assertEqual(self.post(body, headers=sign(SECRET, body, 1)).status_code, 401)
            self.assertEqual(self.post(event(org="org-other")).status_code, 400)
            self.assertEqual(self.post(b"{}").status_code, 400)
            self.assertEqual(self.post(b"").status_code, 400)
            self.assertEqual(self.post(event(pxid="bad id!")).status_code, 400)
            self.assertEqual(self.client.get(self.url).status_code, 405)
        req.assert_not_called()

    def test_not_found_until_events_are_fully_set_up(self):
        with mock.patch("nautobot_ssot_lantronix.api.views.request_sync") as req:
            for app in ({"webhook_secrets": []}, {"sync_user": ""}, {"sync_user": "nobody"}):
                with override_settings(PLUGINS_CONFIG=plugins(**app)):
                    self.assertEqual(self.post(event()).status_code, 404, app)
            enable_focused_job(False)
            with override_settings(PLUGINS_CONFIG=plugins()):
                self.assertEqual(self.post(event()).status_code, 404)
        req.assert_not_called()
