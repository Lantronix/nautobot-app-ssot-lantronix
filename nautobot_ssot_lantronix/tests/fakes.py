"""Fakes shared by the pytest and Nautobot-runner tests. No pytest import."""

import logging
from pathlib import Path

from ..percepxion.client import PercepxionUnavailable
from ..percepxion.records import PxDevice, PxPort
from ..settings import SourceConfig

ORG = "org-0001"
FIXTURE = Path(__file__).parent / "fixtures" / "stat_view_1.json"
SYSCONFIG = (
    "Model: SLC9016-16U-16E   Serial Number: 000000000002\n"
    "Power Supply: AC, 2 power supplies   Ethernet Switch: Installed/16 port\n"
)


def device(pxid="dev-0001", name="SLC-A", model="SLC9016", rj45=16, usb=0, serial="000000000001"):
    return PxDevice(pxid, name, serial, model, rj45, usb, frozenset({ORG}), None, "SLC")


def port(number, name=None, pxid="dev-0001", hostname="", **facts):
    return PxPort(pxid, number, name or f"Port-{number:02d}", hostname, facts, frozenset({ORG}))


class FakeClient:
    def __init__(self, devices, ports, states=None, state_error=None, sysconfig=None):
        self.devices, self.ports = devices, ports
        self.states = states or {}
        self.state_error = state_error
        self.sysconfig = sysconfig or {}
        self.tenant_ids = []
        self.logouts = 0

    def login(self):
        pass

    def logout(self):
        self.logouts += 1

    def iter_devices(self):
        return iter(self.devices)

    def iter_ports(self):
        return iter(self.ports)

    def port_states(self, pxid, org=None):
        if self.state_error and pxid in self.state_error:
            raise PercepxionUnavailable("POST /v1/telemetry/stat/view returned HTTP 500")
        return self.states.get(pxid, {})

    ssh = None  # pxid -> {port number: tcp port}; None: every unit reports ports 1-16 on 3001+
    ssh_error = ()
    ssh_calls = None

    def port_ssh(self, pxid, org=None):
        self.ssh_calls = [*(self.ssh_calls or []), (pxid, org)]
        if pxid in self.ssh_error:
            raise PercepxionUnavailable("POST /v1/telemetry/config/edit returned HTTP 400")
        if self.ssh is None:
            return {n: 3000 + n for n in range(1, 17)}
        return self.ssh.get(pxid, {})

    def sysconfig_jobs(self, tenant_id=None):
        self.tenant_ids.append(("jobs", tenant_id))
        return {pxid: [("job-1", "t", True)] for pxid in self.sysconfig}

    def cli_output(self, job, pxid, tenant_id=None):
        self.tenant_ids.append(("cli", tenant_id))
        return (self.answers if job == "asked" else self.sysconfig).get(pxid)

    answers = {}  # pxid -> show sysconfig output a unit returns when asked
    asked = ()

    def request_sysconfig(self, pxids, tenant_id=None):
        self.asked = [*self.asked, *pxids]
        return "asked"

    def cli_output_count(self, job, pxids, tenant_id=None):
        return sum(1 for p in pxids if p in self.answers)


class Job:
    logger = logging.getLogger("test")


def cfg(rules=None, adoption_locations=()):
    return SourceConfig(
        adoption_locations=adoption_locations,
        url="https://px.example",
        username="u",
        password="p",
        organization_id=ORG,
        default_location="Lab",
        default_role="Console Server",
        default_status="Active",
        model_rules=rules or {},
    )


RULES = {("SLC9016", 16, 0): "lantronix-slc9016-16e"}
