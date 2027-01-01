"""Source adapter: Lantronix devices, console ports and attached devices from Percepxion.

Framework-free apart from diffsync, so it runs under plain pytest with a fake client. Device
type resolution follows the NetBox plugin: EMG model mapping, a unique port-count match, stored
`show sysconfig` output, then a configured model rule. A unit none of these settles is asked for
its `show sysconfig` output through Percepxion. Anything still unresolved is logged and left out
of the diff.
"""

from __future__ import annotations

import re
from collections import Counter

from diffsync import Adapter
from diffsync.exceptions import ObjectAlreadyExists, ObjectNotFound

from ..constants import DESCRIPTION_MAX, FACT_MAX, LABEL_MAX, SSH_PORT_OFF
from ..percepxion.client import PercepxionUnavailable
from ..percepxion.identify import SysconfigReader
from ..percepxion.resolver import emg_sku, is_default_port_name, resolve_sku, slug_for
from ..sanitize import clean_text, safe_id, safe_ip, safe_name, safe_serial
from .models import LantronixConsolePort, LantronixDevice

STATE_MAX = 30
# Nautobot renders job log messages as Markdown, so a device-reported model is cut down to
# characters that can't form a link or an image.
_NOT_LOG_SAFE = re.compile(r"[^A-Za-z0-9 ._/+-]")


def _ipv4(value: object) -> str:
    """The management address if it's IPv4, else empty. The custom field that holds it, and
    the Open console link built from it, take IPv4 only; an IPv6 value would fail the save."""
    ip = safe_ip(value)
    return ip if ip and ":" not in ip else ""


def _model_text(model: object) -> str:
    return _NOT_LOG_SAFE.sub("", clean_text(model, 40))


class PercepxionAdapter(Adapter):
    device = LantronixDevice
    console_port = LantronixConsolePort
    top_level = ("device",)

    def __init__(self, *args, job, config, client, focus=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.job = job
        self.config = config
        self.client = client
        # Percepxion device IDs for a focused sync: only these units are loaded, so with
        # SKIP_UNMATCHED_DST every other device, port and cable in Nautobot is left alone.
        self.focus = None if focus is None else frozenset(focus)
        # Focused syncs stay quick and a dry run starts nothing: only a full sync asks units for
        # their model and waits for the answer.
        self._sysconfig = SysconfigReader(
            client,
            config.organization_id,
            job.logger,
            ask=config.identify_models and focus is None and not getattr(job, "dryrun", False),
            taa=config.taa_models,
        )

    # -- device type ---------------------------------------------------------------------------

    def resolve_type(self, dev) -> tuple[str | None, list[str]]:
        emg = emg_sku(dev.model)
        if emg:
            return slug_for(emg), [slug_for(emg)]
        candidates = resolve_sku(dev.model, dev.rj45_ports, dev.usb_ports)
        if len(candidates) == 1:
            return candidates[0], candidates
        if candidates:
            slug = self._sysconfig(dev.device_id)
            if slug:
                return slug, candidates
            rule = self.config.model_rules.get((dev.model.upper(), dev.rj45_ports, dev.usb_ports))
            if rule:
                return rule, candidates
        return None, candidates

    def _resolve_types(self, devices) -> dict[str, tuple[str | None, list[str]]]:
        """Device ID -> ``resolve_type`` for each device. Units whose model fits several types
        are asked for the exact one, together, and then resolved again."""
        types = {dev.device_id: self.resolve_type(dev) for dev in devices}
        unsettled = [d for d in devices if not types[d.device_id][0] and types[d.device_id][1]]
        if unsettled and self._sysconfig.ask(unsettled):
            types.update({d.device_id: self.resolve_type(d) for d in unsettled})
        return types

    # -- load ----------------------------------------------------------------------------------

    def load(self):
        log = self.job.logger
        org = self.config.organization_id
        devices = []
        outside = 0
        for dev in self.client.iter_devices():
            if org not in dev.org_ids:
                # Fail closed: a record with no organization counts as outside it. Only a count
                # is logged, so names from other tenants never reach the job log.
                outside += 1
                continue
            name, pxid = safe_name(dev.name), safe_id(dev.device_id)
            serial = safe_serial(dev.serial) if dev.serial else ""
            if not name or not pxid or serial is None:
                # An unusable serial is rejected, never treated as empty: empty relaxes the
                # identity guard.
                log.warning("Skipped a device with an unusable name, device ID or serial")
                continue
            devices.append((dev, name, pxid, serial))

        if outside:
            log.info(f"Skipped {outside} device(s) outside the configured organization")
        counts = Counter(name for _, name, _, _ in devices)
        loaded: dict[str, object] = {}
        types = self._resolve_types(
            [
                dev
                for dev, name, pxid, _ in devices
                if counts[name] == 1 and (self.focus is None or pxid in self.focus)
            ]
        )
        for dev, name, pxid, serial in devices:
            if self.focus is not None and pxid not in self.focus:
                continue
            if counts[name] > 1:
                log.warning(f"Skipped {name}: more than one Percepxion device has this name")
                continue
            slug, candidates = types[dev.device_id]
            if not slug:
                if candidates:
                    log.warning(
                        f"Skipped {name}: ambiguous model {_model_text(dev.model)} (could be "
                        f"{', '.join(candidates)}). {self._sysconfig.hint(dev)}"
                    )
                else:
                    log.warning(
                        f"Skipped {name}: no Lantronix device type for model "
                        f"{_model_text(dev.model)}"
                    )
                continue
            self.add(
                LantronixDevice(
                    percepxion_device_id=pxid,
                    name=name,
                    serial=serial,
                    mgmt_ip=_ipv4(dev.ip),
                    firmware=clean_text(dev.firmware, 32),
                    device_type_slug=slug,
                )
            )
            loaded[pxid] = dev

        states = {}
        for pxid in loaded:
            try:
                states[pxid] = self.client.port_states(pxid, org)
            except PercepxionUnavailable as exc:
                # The device's ports stay out of the diff, so Nautobot keeps what it has.
                log.warning(f"Port state unavailable for {pxid}, ports left as they are: {exc}")
                continue
            if not states[pxid]:
                log.warning(
                    f"Percepxion has no port telemetry for {pxid}, so its port states and cables "
                    "aren't updated. Turn on telemetry for it in Percepxion"
                )

        ssh_ports = self._ssh_ports(states, org)
        for port in self.client.iter_ports():
            pxid = safe_id(port.device_id)
            if pxid not in states or port.number <= 0 or org not in port.org_ids:
                continue
            ssh = ssh_ports.get(pxid, {}).get(port.number)
            ssh_port = "" if ssh is None else SSH_PORT_OFF if ssh == 0 else str(ssh)
            self._add_port(pxid, port, states[pxid].get(port.number), ssh_port)

    def _ssh_ports(self, device_ids, org) -> dict[str, dict[int, int]]:
        """Each unit's SSH TCP port per device port, from its configuration in Percepxion:
        one call per unit, and none when ``read_port_config`` is off.

        A unit whose configuration can't be read is remembered in ``ssh_unread``; its ports
        keep what Nautobot already holds (see ``keep_unread_ssh_ports``). Percepxion has no
        configuration for a unit that never uploaded one, so that is logged as a count.
        """
        self.ssh_unread: set[str] = set()
        if not self.config.read_port_config:
            return {}
        ssh_ports = {}
        for pxid in device_ids:
            try:
                ssh_ports[pxid] = self.client.port_ssh(pxid, org)
            except PercepxionUnavailable:
                self.ssh_unread.add(pxid)
        if self.ssh_unread:
            self.job.logger.info(
                f"Port SSH settings unavailable for {len(self.ssh_unread)} of {len(device_ids)} "
                "devices; their Open console links keep the last known ports, or the base port"
            )
        return ssh_ports

    def keep_unread_ssh_ports(self, target) -> None:
        """Give the ports of units whose configuration couldn't be read the SSH port the
        target already holds, so a failed read changes nothing. Call after the target loads."""
        for port in self.get_all(LantronixConsolePort):
            if port.percepxion_device_id not in self.ssh_unread:
                continue
            try:
                port.ssh_port = target.get(LantronixConsolePort, port.get_unique_id()).ssh_port
            except ObjectNotFound:
                continue
            self.update(port)

    def _add_port(self, pxid, port, state, ssh_port="") -> None:
        label = (
            "" if is_default_port_name(port.name, port.number) else clean_text(port.name, LABEL_MAX)
        )
        if state is not None and state.attached:
            hostname = clean_text(state.hostname, DESCRIPTION_MAX)
            attached = {
                "state": clean_text(state.state, STATE_MAX),
                "attached": True,
                "attached_type": clean_text(
                    " ".join(x for x in (state.make, state.os) if x), FACT_MAX
                ),
                "attached_model": clean_text(state.model, FACT_MAX),
                "attached_os_version": clean_text(state.os_version, FACT_MAX),
                "attached_serial": safe_serial(state.serial) or "",
                "attached_hostname": hostname,
                "attached_ip": safe_ip(state.ip) or "",
                "attached_last_seen": clean_text(state.last_seen, 40),
            }
        elif state is not None:
            hostname = ""
            attached = {"state": clean_text(state.state, STATE_MAX), "attached": False}
        else:
            # The view answered but didn't list this port: fall back to port search.
            hostname = clean_text(port.hostname, DESCRIPTION_MAX)
            facts = port.facts
            attached = {
                "attached": bool(facts.get("model")),
                "attached_type": clean_text(
                    " ".join(x for x in (facts.get("make", ""), facts.get("os", "")) if x), FACT_MAX
                ),
                "attached_model": clean_text(facts.get("model", ""), FACT_MAX),
                "attached_os_version": clean_text(facts.get("os_version", ""), FACT_MAX),
                "attached_serial": safe_serial(facts.get("serial", "")) or "",
                "attached_hostname": hostname,
            }
        model = LantronixConsolePort(
            percepxion_device_id=pxid,
            number=port.number,
            label=label,
            description=hostname,
            ssh_port=ssh_port,
            observed=state is not None,
            **attached,
        )
        try:
            self.add(model)
        except ObjectAlreadyExists:
            self.job.logger.warning(
                f"Duplicate record for port {port.number} on {pxid}; kept the first"
            )
            return
        self.get(LantronixDevice, {"percepxion_device_id": pxid}).add_child(model)
