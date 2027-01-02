"""Prometheus metrics for Nautobot's ``/metrics/`` endpoint, from what the change watch stored.

A scrape never calls Percepxion. Nautobot serves app metrics on its own ``/metrics/`` URL,
behind a login only when ``METRICS_AUTHENTICATED`` is on. Without it, anything that names a
console server or an attached device is left out, unless ``metrics_without_login`` allows it.
"""

from __future__ import annotations

import re
import time

from .constants import CF_DEVICE_ID, MANUFACTURER

DEFAULT_STALE_MINUTES = 15
_PORT_NUMBER = re.compile(r"^Port-0*(\d{1,3})$")


def _settings() -> dict:
    from django.conf import settings

    return settings.PLUGINS_CONFIG.get("nautobot_ssot_lantronix", {}) or {}


def _may_name_devices(config: dict) -> bool:
    from django.conf import settings

    return bool(getattr(settings, "METRICS_AUTHENTICATED", False)) or (
        config.get("metrics_without_login") is True
    )


def _stale_seconds(raw) -> float:
    try:
        minutes = float(raw)
    except (TypeError, ValueError):
        minutes = DEFAULT_STALE_MINUTES
    return 60 * (minutes if minutes > 0 else DEFAULT_STALE_MINUTES)


def _drift(names: dict[str, str]):
    """Open cable drift on SLC console server ports, from their lx_drift custom field."""
    from nautobot.dcim.models import ConsoleServerPort

    from .percepxion.metrics import Drift

    out = []
    ports = ConsoleServerPort.objects.filter(
        device__device_type__manufacturer__name=MANUFACTURER,
        _custom_field_data__lx_drift__isnull=False,
    ).select_related("device")
    for csp in ports:
        kind = csp._custom_field_data.get("lx_drift")
        if not kind:
            continue
        device_id = (csp.device._custom_field_data or {}).get(CF_DEVICE_ID) or ""
        match = _PORT_NUMBER.match(csp.name)
        out.append(
            Drift(
                device_id,
                names.get(device_id) or csp.device.name or "",
                match.group(1) if match else csp.name,
                kind,
            )
        )
    return out


def _percepxion_drift(names: dict[str, str]):
    """Open Percepxion drift on SLC console server ports, from their lx_px_drift field."""
    from nautobot.dcim.models import ConsoleServerPort

    from .percepxion.metrics import Drift

    out = []
    ports = ConsoleServerPort.objects.filter(
        device__device_type__manufacturer__name=MANUFACTURER,
        _custom_field_data__lx_px_drift__isnull=False,
    ).select_related("device")
    for csp in ports:
        kind = csp._custom_field_data.get("lx_px_drift")
        match = _PORT_NUMBER.match(csp.name)
        if not kind or not match:
            continue
        device_id = (csp.device._custom_field_data or {}).get(CF_DEVICE_ID) or ""
        out.append(
            Drift(device_id, names.get(device_id) or csp.device.name or "", match.group(1), kind)
        )
    return out


def _slc_checks(names: dict[str, str]):
    """SLCs with the direct check on, from their lx_slc_* fields."""
    from datetime import datetime

    from nautobot.dcim.models import Device

    from .percepxion.metrics import SlcCheck

    out = []
    for d in Device.objects.filter(
        device_type__manufacturer__name=MANUFACTURER, _custom_field_data__lx_slc_check=True
    ):
        cf = d._custom_field_data or {}
        device_id = cf.get(CF_DEVICE_ID) or ""
        try:
            last = datetime.fromisoformat(cf.get("lx_slc_last_read")).timestamp()
        except (TypeError, ValueError, OverflowError, OSError):
            last = None
        out.append(
            SlcCheck(
                device_id,
                names.get(device_id) or d.name or "",
                cf.get("lx_slc_check_status") or "",
                last,
            )
        )
    return out


def metric_lantronix():
    """Yield the Lantronix metric families (prometheus_client objects)."""
    from django.core.cache import cache
    from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

    from . import __version__
    from .jobs import METRICS_KEY
    from .percepxion.metrics import families

    config = _settings()
    snap = cache.get(METRICS_KEY)
    names = {
        device_id: d.get("name") or device_id
        for device_id, d in ((snap or {}).get("devices") or {}).items()
    }
    named = _may_name_devices(config)
    targets = config.get("firmware_targets")
    fams = families(
        [(snap, _stale_seconds(config.get("metrics_stale_minutes")))],
        _drift(names) if named else [],
        now=time.time(),
        version=__version__,
        firmware_targets=targets if isinstance(targets, dict) else {},
        percepxion_drift=_percepxion_drift(names) if named else [],
        slc_checks=_slc_checks(names) if named else [],
    )
    for f in fams:
        if not named and not f.name.startswith("percepxion_exporter_"):
            continue
        cls = CounterMetricFamily if f.kind == "counter" else GaugeMetricFamily
        family = cls(f.name, f.help, labels=list(f.labels))
        for values, value in f.samples:
            family.add_metric(list(values), value)
        yield family


metrics = [metric_lantronix]
