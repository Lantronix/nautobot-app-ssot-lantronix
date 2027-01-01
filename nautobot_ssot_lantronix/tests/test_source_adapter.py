"""Percepxion source adapter with a fake client."""

import dataclasses
import json
import logging

import pytest

from nautobot_ssot_lantronix.diffsync.models import LantronixConsolePort, LantronixDevice
from nautobot_ssot_lantronix.diffsync.percepxion import PercepxionAdapter
from nautobot_ssot_lantronix.percepxion.records import PxDevice
from nautobot_ssot_lantronix.percepxion.telemetry import PxPortState, parse_port_states
from nautobot_ssot_lantronix.tests.fakes import (
    FIXTURE,
    ORG,
    RULES,
    SYSCONFIG,
    FakeClient,
    Job,
    cfg,
    device,
    port,
)


def load(client, rules=None):
    adapter = PercepxionAdapter(job=Job(), config=cfg(rules), client=client)
    adapter.load()
    return adapter


def get_port(adapter, number, pxid="dev-0001"):
    return adapter.get(LantronixConsolePort, {"percepxion_device_id": pxid, "number": number})


def test_ambiguous_model_skipped_and_logged(caplog):
    with caplog.at_level(logging.WARNING):
        a = load(FakeClient([device()], []))
    assert a.get_all(LantronixDevice) == []
    assert "ambiguous model" in caplog.text and "add a model rule" in caplog.text


def test_model_in_the_job_log_cannot_carry_markdown(caplog):
    # Nautobot renders job log messages as Markdown; an image or link must not survive.
    hostile = device(model="![](https://evil.example/p)")
    with caplog.at_level(logging.WARNING):
        load(FakeClient([hostile], []))
    assert "no Lantronix device type for model" in caplog.text
    for char in "![]()":
        assert char not in caplog.text.split("for model", 1)[1]


def test_sysconfig_resolves_exact_type():
    client = FakeClient([device(model="SLC9032", usb=16)], [], sysconfig={"dev-0001": SYSCONFIG})
    dev = load(client).get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert dev.device_type_slug == "lantronix-slc9016-16u-16e"
    # project_admin sessions get HTTP 400 on these searches without tenant_id.
    assert client.tenant_ids == [("jobs", ORG), ("cli", ORG)]


def connected(**kwargs):
    from dataclasses import replace

    return replace(device(**kwargs), status="Connected")


def test_an_ambiguous_unit_is_asked_for_its_model_in_the_same_run():
    client = FakeClient([connected(model="SLC9032", usb=16)], [])
    client.answers = {"dev-0001": SYSCONFIG}
    dev = load(client).get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert client.asked == ["dev-0001"]
    assert dev.device_type_slug == "lantronix-slc9016-16u-16e"


@pytest.mark.parametrize(("taa", "version"), [(False, "s"), (True, "g")])
def test_a_connected_slc8000_is_asked_and_gets_its_exact_type(taa, version):
    from dataclasses import replace

    client = FakeClient([connected(model="SLC8032", rj45=32)], [])
    client.answers = {
        "dev-0001": "Model: SLC8032   Power Supply: AC, 2 power supplies\\n"
        "I/O Module Type(s): RJ45-16, RJ45-16, \\nNIC Board Type: N/A\\n"
    }
    adapter = PercepxionAdapter(job=Job(), config=replace(cfg(), taa_models=taa), client=client)
    adapter.load()
    dev = adapter.get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert client.asked == ["dev-0001"]
    assert dev.device_type_slug == f"lantronix-slc80322201{version}"


def test_settled_units_are_not_asked():
    client = FakeClient([connected()], [])
    load(client, RULES)
    assert list(client.asked) == []


def test_a_dry_run_a_focused_sync_and_the_setting_ask_nothing():
    from dataclasses import replace

    for job, config, focus in (
        (type("Dry", (Job,), {"dryrun": True})(), cfg(), None),
        (Job(), cfg(), {"dev-0001"}),
        (Job(), replace(cfg(), identify_models=False), None),
    ):
        client = FakeClient([connected()], [])
        client.answers = {"dev-0001": SYSCONFIG}
        adapter = PercepxionAdapter(job=job, config=config, client=client, focus=focus)
        adapter.load()
        assert list(client.asked) == []


@pytest.mark.parametrize("failing", ["sysconfig_jobs", "cli_output"])
def test_unreadable_sysconfig_falls_back_to_the_model_rule(failing, caplog):
    from nautobot_ssot_lantronix.percepxion.client import PercepxionUnavailable

    client = FakeClient([device()], [], sysconfig={"dev-0001": SYSCONFIG})

    def refuse(*args, **kwargs):
        raise PercepxionUnavailable("POST /v1/telemetry/result/search returned HTTP 400")

    setattr(client, failing, refuse)
    with caplog.at_level(logging.WARNING):
        dev = load(client, RULES).get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert dev.device_type_slug == "lantronix-slc9016-16e"
    assert "show sysconfig output unavailable for dev-0001" in caplog.text


def test_ipv6_management_address_is_left_out_so_the_device_still_syncs():
    from dataclasses import replace

    v6 = replace(device(), ip="2001:db8::10")
    dev = load(FakeClient([v6], []), RULES).get(
        LantronixDevice, {"percepxion_device_id": "dev-0001"}
    )
    assert dev.mgmt_ip == ""
    v4 = replace(device(), ip="192.0.2.10")
    dev = load(FakeClient([v4], []), RULES).get(
        LantronixDevice, {"percepxion_device_id": "dev-0001"}
    )
    assert dev.mgmt_ip == "192.0.2.10"


def test_model_rule_resolves_type():
    rules = {("SLC9016", 16, 0): "lantronix-slc9016-16e"}
    dev = load(FakeClient([device()], []), rules).get(
        LantronixDevice, {"percepxion_device_id": "dev-0001"}
    )
    assert dev.device_type_slug == "lantronix-slc9016-16e"


def test_device_carries_cleaned_firmware():
    rules = {("SLC9016", 16, 0): "lantronix-slc9016-16e"}
    dev = device()
    dev = type(dev)(**{**dev.__dict__, "firmware": "9.7.0.2R1\x1b[0m"})
    loaded = load(FakeClient([dev], []), rules).get(
        LantronixDevice, {"percepxion_device_id": "dev-0001"}
    )
    assert loaded.firmware.startswith("9.7.0.2R1")
    assert "\x1b" not in loaded.firmware


def test_emg_maps_to_sku():
    emg = device("dev-0002", "EMG-A", model="EMG851101", rj45=8)
    dev = load(FakeClient([emg], [])).get(LantronixDevice, {"percepxion_device_id": "dev-0002"})
    assert dev.device_type_slug == "lantronix-emg851110s"


def test_other_org_and_duplicate_names_skipped():
    other = PxDevice("dev-9", "SLC-X", "", "EMG851101", 8, 0, frozenset({"org-2"}), None, "")
    dup1 = device("dev-0002", "EMG-A", model="EMG851101", rj45=8)
    dup2 = device("dev-0003", "EMG-A", model="EMG851101", rj45=8)
    assert load(FakeClient([other, dup1, dup2], [])).get_all(LantronixDevice) == []


def fixture_slc(**kw):
    states = {"dev-0001": parse_port_states(json.loads(FIXTURE.read_text()))}
    ports = [port(1, name="console-a"), port(2, hostname="Switch", model="WS-C3560CG-8TC-S")]
    ports += [port(3), port(14, name="switch-01", hostname="switch-01")]
    return load(FakeClient([device()], ports, states=states, **kw), RULES)


def test_port_label_follows_device_name_and_default_is_empty():
    a = fixture_slc()
    assert get_port(a, 1).label == "console-a"
    assert get_port(a, 3).label == ""


def test_managed_port_carries_attached_device():
    p = get_port(fixture_slc(), 14)
    assert (p.state, p.attached, p.attached_type) == ("Managed", True, "Cisco IOS")
    assert (p.attached_model, p.attached_hostname, p.description) == (
        "WS-C3560CG-8TC-S",
        "switch-01",
        "switch-01",
    )
    assert p.attached_ip == "192.0.2.57"


def test_leftover_port_shows_nothing_attached_despite_port_search_facts():
    p = get_port(fixture_slc(), 2)
    assert (p.state, p.attached, p.attached_model, p.description) == ("Disconnected", False, "", "")


def test_identifying_port_has_state_only():
    p = get_port(fixture_slc(), 3)
    assert (p.state, p.attached, p.attached_model) == ("Unidentified", False, "")


def test_ports_are_children_of_their_device():
    a = fixture_slc()
    dev = a.get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert len(dev.console_ports) == 4


def test_only_ports_with_a_telemetry_state_are_observed():
    # Cable management changes only ports whose state the telemetry view reported this run.
    states = {"dev-0001": {1: PxPortState(1, "Disconnected", False)}}
    a = load(FakeClient([device()], [port(1), port(2, model="X")], states=states), RULES)
    assert (get_port(a, 1).observed, get_port(a, 2).observed) == (True, False)
    assert all(p.observed for p in fixture_slc().get_all(LantronixConsolePort))


def test_telemetry_failure_leaves_that_devices_ports_out(caplog):
    with caplog.at_level(logging.WARNING):
        a = fixture_slc(state_error={"dev-0001"})
    assert a.get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert a.get_all(LantronixConsolePort) == []
    assert "Port state unavailable for dev-0001" in caplog.text


def test_a_device_without_port_telemetry_is_named_in_the_log(caplog):
    with caplog.at_level(logging.WARNING):
        load(FakeClient([device()], [port(1)], states={}), RULES)
    assert "no port telemetry for dev-0001" in caplog.text
    assert "Turn on telemetry" in caplog.text


@pytest.mark.parametrize("bad", ["SLC A", "x" * 200, "<script>"])
def test_unsafe_device_names_skipped(bad):
    assert (
        load(FakeClient([device(name=bad, model="EMG851101")], [])).get_all(LantronixDevice) == []
    )


def test_unusable_serial_rejects_device_instead_of_blanking_it():
    bad = device(model="EMG851101", rj45=8, serial="0001<script>")
    assert load(FakeClient([bad], [])).get_all(LantronixDevice) == []


def test_absent_serial_still_loads():
    ok = device(model="EMG851101", rj45=8, serial="")
    dev = load(FakeClient([ok], [])).get(LantronixDevice, {"percepxion_device_id": "dev-0001"})
    assert dev.serial == ""


def test_device_with_no_organization_is_skipped_and_not_named(caplog):
    orphan = PxDevice("dev-7", "SECRET-NAME", "", "EMG851101", 8, 0, frozenset(), None, "")
    with caplog.at_level(logging.INFO):
        a = load(FakeClient([orphan], []))
    assert a.get_all(LantronixDevice) == []
    assert "SECRET-NAME" not in caplog.text and "1 device(s) outside" in caplog.text


# -- each port's SSH port, from the unit's configuration ------------------------------------------


def test_ports_carry_the_ssh_port_the_unit_reports():
    client = FakeClient([device()], [port(1), port(2), port(3)])
    client.ssh = {"dev-0001": {1: 3001, 2: 0, 3: 22003}}
    adapter = load(client, RULES)
    assert [get_port(adapter, n).ssh_port for n in (1, 2, 3)] == ["3001", "off", "22003"]
    assert client.ssh_calls == [("dev-0001", ORG)]


def test_a_port_the_configuration_does_not_list_has_no_ssh_port():
    client = FakeClient([device()], [port(1), port(2)])
    client.ssh = {"dev-0001": {1: 3001}}
    assert get_port(load(client, RULES), 2).ssh_port == ""


def test_the_configuration_read_can_be_turned_off():
    client = FakeClient([device()], [port(1)])
    adapter = PercepxionAdapter(
        job=Job(), config=dataclasses.replace(cfg(RULES), read_port_config=False), client=client
    )
    adapter.load()
    assert client.ssh_calls is None
    assert get_port(adapter, 1).ssh_port == ""


def test_an_unreadable_configuration_keeps_the_ssh_ports_nautobot_holds(caplog):
    client = FakeClient([device()], [port(1), port(2)])
    client.ssh_error = ("dev-0001",)
    with caplog.at_level(logging.INFO):
        adapter = load(client, RULES)  # the run goes on
    assert "Port SSH settings unavailable for 1 of 1 devices" in caplog.text
    assert get_port(adapter, 1).ssh_port == ""

    # What an earlier run stored in Nautobot: port 1 renumbered; port 2 not in Nautobot.
    earlier = FakeClient([device()], [port(1)])
    earlier.ssh = {"dev-0001": {1: 22001}}
    adapter.keep_unread_ssh_ports(load(earlier, RULES))
    assert get_port(adapter, 1).ssh_port == "22001"
    assert get_port(adapter, 2).ssh_port == ""


def test_a_readable_configuration_is_not_overridden_by_what_nautobot_holds():
    client = FakeClient([device()], [port(1)])
    client.ssh = {"dev-0001": {1: 3001}}
    adapter = load(client, RULES)
    earlier = FakeClient([device()], [port(1)])
    earlier.ssh = {"dev-0001": {1: 22001}}
    adapter.keep_unread_ssh_ports(load(earlier, RULES))
    assert get_port(adapter, 1).ssh_port == "3001"


class CountingClient(FakeClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.state_calls = []

    def port_states(self, pxid, org=None):
        self.state_calls.append(pxid)
        return super().port_states(pxid, org)


def two_units():
    states = {
        "dev-0001": {1: PxPortState(1, "Disconnected", False)},
        "dev-0002": {1: PxPortState(1, "Disconnected", False)},
    }
    return CountingClient(
        [device(), device("dev-0002", "SLC-B", serial="000000000002")],
        [port(1), port(1, pxid="dev-0002")],
        states=states,
    )


def test_focused_load_reads_and_loads_only_the_requested_units():
    client = two_units()
    a = PercepxionAdapter(job=Job(), config=cfg(RULES), client=client, focus={"dev-0002"})
    a.load()
    assert [d.percepxion_device_id for d in a.get_all(LantronixDevice)] == ["dev-0002"]
    assert [p.percepxion_device_id for p in a.get_all(LantronixConsolePort)] == ["dev-0002"]
    assert client.state_calls == ["dev-0002"]
    assert [c[0] for c in client.ssh_calls] == ["dev-0002"]


def test_focused_load_still_refuses_a_name_two_units_share(caplog):
    client = two_units()
    client.devices[1] = device("dev-0002", "SLC-A", serial="000000000002")
    a = PercepxionAdapter(job=Job(), config=cfg(RULES), client=client, focus={"dev-0002"})
    with caplog.at_level(logging.WARNING):
        a.load()
    assert a.get_all(LantronixDevice) == []
    assert "more than one Percepxion device has this name" in caplog.text


def test_no_focus_loads_every_unit():
    client = two_units()
    a = load(client, RULES)
    assert len(a.get_all(LantronixDevice)) == 2
    assert sorted(client.state_calls) == ["dev-0001", "dev-0002"]
