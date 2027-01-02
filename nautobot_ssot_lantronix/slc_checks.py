"""Direct SLC checks, run by the change watch after its Percepxion port search.

An SLC is checked when its ``lx_slc_check`` custom field is on. A login is sent only to an SLC
with an SLC certificate pin (``models.SlcCertificatePin``), only at the pin's address, and only
after the SLC offers the pinned certificate. Each due SLC is read at most once per check
interval: one login, one port read, one logout (``percepxion.slccheck``). Its ports
are compared with the port search the watch just made, and a difference seen on two checks in a
row sets the port's Percepxion drift fields, with a note on the SLC.

The login is the Secrets Group named in the SLC's certificate pin: access type REST, secret types
Username and Password. Nothing about it is stored by the app.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from django.core.cache import cache

from .constants import (
    CF_DEVICE_ID,
    CF_MGMT_IP,
    CF_SLC_CHECK,
    MANUFACTURER,
    PX_DRIFT_CF_LABELS,
    PX_DRIFT_KINDS,
    PX_DRIFT_NOTE_PREFIX,
    SLC_CHECK_RESULT_CF,
)
from .percepxion import slccheck
from .percepxion.chat import drift_event, markdown_esc, port_number, short_duration
from .sanitize import clean_text

DEFAULT_INTERVAL = 15  # minutes
MIN_INTERVAL = 5
MAX_INTERVAL = 24 * 60
PENDING_KEY = "nautobot_ssot_lantronix:slccheck:pending:{pk}"
PENDING_TTL = 2 * 24 * 60 * 60
_PX_KEYS = tuple(PX_DRIFT_CF_LABELS)


def interval_minutes(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL
    return min(max(value, MIN_INTERVAL), MAX_INTERVAL)


def allowed_groups(raw, logger=None) -> tuple[str, ...]:
    """Secrets Group names from ``slc_check_secrets_groups``; () when unset or not a list."""
    if raw in (None, "", []):
        return ()
    if not isinstance(raw, list | tuple) or not all(isinstance(g, str) for g in raw):
        if logger is not None:
            logger.error("slc_check_secrets_groups must be a list of Secrets Group names")
        return ()
    return tuple(raw)


def allowed_networks(raw, logger=None):
    """Networks from ``slc_check_networks``; None when the setting isn't valid. Required: with
    none, no SLC is contacted."""
    try:
        return slccheck.parse_networks(raw)
    except ValueError as exc:
        if logger is not None:
            logger.error(f"slc_check_networks {exc}; no SLC is checked")
        return None


def address(device) -> str:
    """The SLC's address: the primary IP, else the one Percepxion reports."""
    if device.primary_ip:
        return str(device.primary_ip.host)
    return (device._custom_field_data or {}).get(CF_MGMT_IP) or ""


def pin_for(device):
    """The device's SLC certificate pin, or None."""
    from django.core.exceptions import ObjectDoesNotExist

    try:
        return device.lx_slc_pin
    except ObjectDoesNotExist:
        return None


def same_address(a: str, b: str) -> bool:
    import ipaddress

    try:
        return ipaddress.ip_address((a or "").strip()) == ipaddress.ip_address((b or "").strip())
    except ValueError:
        return False


def login_for(device, group, allowed_groups=()) -> tuple[str, str, float | None]:
    """Username, password and when the password Secret last changed, from ``group``, the Secrets
    Group of the SLC's certificate pin. The device's own Secrets Group isn't used: anyone who can
    edit a device can change it, and could have another site's login sent to an SLC of theirs.
    Only groups named in ``slc_check_secrets_groups`` are used, so the administrator decides
    which logins the check may send at all. Raises SlcError("no_login")."""
    from nautobot.extras.choices import SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices

    if group is None:
        raise slccheck.SlcError(
            "no_login",
            "Choose a Secrets Group with a REST username and password in the SLC's certificate pin",
        )
    if group.name not in allowed_groups:
        raise slccheck.SlcError(
            "no_login",
            f"The Secrets Group {group.name} isn't listed in slc_check_secrets_groups; "
            "no login sent",
        )
    rest = SecretsGroupAccessTypeChoices.TYPE_REST
    values = []
    for secret_type in (
        SecretsGroupSecretTypeChoices.TYPE_USERNAME,
        SecretsGroupSecretTypeChoices.TYPE_PASSWORD,
    ):
        try:
            values.append(
                group.get_secret_value(access_type=rest, secret_type=secret_type, obj=device)
            )
        except Exception:  # noqa: BLE001 - provider errors may quote values; report the group
            raise slccheck.SlcError(
                "no_login",
                f"The Secrets Group {group.name} has no readable REST {secret_type.lower()}",
            ) from None
    assoc = group.secrets_group_associations.filter(
        access_type=rest, secret_type=SecretsGroupSecretTypeChoices.TYPE_PASSWORD
    ).first()
    changed = assoc.secret.last_updated.timestamp() if assoc and assoc.secret.last_updated else None
    return values[0], values[1], changed


def _record(device, now, **values) -> None:
    """Write the check's result fields without a change record, keeping every other field as
    it is in the database now (an edit made during the check isn't lost)."""
    from django.db import transaction
    from nautobot.dcim.models import Device

    stamp = now.isoformat(timespec="seconds")
    fields = {"lx_slc_checked": stamp}
    for key, value in values.items():
        fields[f"lx_slc_{key}"] = value
    unknown = set(fields) - set(SLC_CHECK_RESULT_CF)
    if unknown:
        raise ValueError(f"Not a result field: {sorted(unknown)}")
    with transaction.atomic():
        cf = dict(
            Device.objects.select_for_update()
            .filter(pk=device.pk)
            .values_list("_custom_field_data", flat=True)
            .first()
            or {}
        )
        cf.update(fields)
        Device.objects.filter(pk=device.pk).update(_custom_field_data=cf)


def _offer(device, cert: str, host: str, now) -> None:
    """Keep the certificate the SLC offered at ``host``, or clear it (``cert`` empty) once the
    pinned certificate answered. Only the check writes offers."""
    from .models import SlcCertificateOffer

    if not cert:
        SlcCertificateOffer.objects.filter(device=device).delete()
        return
    SlcCertificateOffer.objects.update_or_create(
        device=device, defaults={"cert_sha256": cert, "address": host, "seen": now}
    )


def _clear_offers(devices) -> None:
    from .models import SlcCertificateOffer

    if devices:
        SlcCertificateOffer.objects.filter(device__in=devices).delete()


def offer_for(device):
    """The certificate the check last saw ``device`` offer, or None. None too when the device's
    address has changed since: that offer was read somewhere else."""
    from .models import SlcCertificateOffer

    offer = SlcCertificateOffer.objects.filter(device=device).first()
    if offer is None or not same_address(offer.address, address(device)):
        return None
    return offer


def run(
    states,
    devices,
    now,
    logger,
    user=None,
    interval=DEFAULT_INTERVAL,
    reader=None,
    offered=None,
    groups=(),
    networks=(),
):
    """Check the due SLCs. Returns (chat events, counts).

    ``states``: {Percepxion device ID: {port number: PxPortState}} from the watch's port
    search. ``devices``: the watch's PxDevice list. ``reader`` and ``offered`` replace the
    network calls in tests."""
    from nautobot.dcim.models import Device

    reader = reader or slccheck.read_ports
    offered = offered or slccheck.offered_fingerprint
    counts = {"checked": 0, "compared": 0, "opened": 0, "closed": 0}
    slcs = list(
        Device.objects.filter(
            device_type__manufacturer__name=MANUFACTURER,
            **{f"_custom_field_data__{CF_DEVICE_ID}__isnull": False},
        ).select_related("primary_ip4", "primary_ip6", "lx_slc_pin__secrets_group")
    )
    events: list = []
    on = [d for d in slcs if (d._custom_field_data or {}).get(CF_SLC_CHECK) is True]
    off = [d for d in slcs if d not in on]
    _close_all(off, now, logger, user, events, counts)
    _clear_offers(off)
    due = []
    for d in on:
        checked = _when((d._custom_field_data or {}).get("lx_slc_checked"), now)
        if checked is None or now - checked >= timedelta(minutes=interval):
            due.append(d)
    status_of = {p.device_id: p.status for p in devices}
    jobs, logins = {}, {}
    for d in due:
        cf = d._custom_field_data or {}
        pxid = cf.get(CF_DEVICE_ID)
        counts["checked"] += 1
        if status_of.get(pxid) != "Connected" or not states.get(pxid):
            _record(
                d,
                now,
                check_status="percepxion_offline",
                check_detail="Percepxion doesn't show this SLC connected with current ports; "
                "nothing to compare, so the SLC wasn't read",
            )
            continue
        pin_obj = pin_for(d)
        try:
            pin = slccheck.normalize_pin(pin_obj.cert_sha256) if pin_obj else ""
        except ValueError as exc:
            _record(d, now, check_status="awaiting_pin", check_detail=str(exc))
            continue
        host = address(d)
        if not networks:
            _record(
                d,
                now,
                check_status="no_address",
                check_detail="Set slc_check_networks in the app settings to the SLC management "
                "networks; nothing was contacted"
                if networks == ()
                else "slc_check_networks in the app settings isn't valid; nothing was contacted",
            )
            continue
        if not pin or not same_address(pin_obj.address, host):
            # No pin, or the device's address isn't the pin's: whoever changed the address may
            # hold the new one. Read only the certificate offered there; no login is sent.
            jobs[("offer", d.pk)] = slccheck.job(offered, host, networks=networks)
            continue
        try:
            logins[d.pk] = login_for(d, pin_obj.secrets_group, groups)
        except slccheck.SlcError as exc:
            _record(d, now, check_status=exc.status, check_detail=str(exc))
            continue
        username, password, _ = logins[d.pk]
        jobs[("read", d.pk)] = slccheck.job(
            reader, host, pin, username, password, networks=networks
        )
    results = slccheck.read_many(jobs)
    mismatched = {}
    for d in due:
        r = results.get(("read", d.pk))
        if isinstance(r, slccheck.SlcError) and r.status == "pin_mismatch":
            mismatched[("offer", d.pk)] = slccheck.job(offered, address(d), networks=networks)
    results.update(slccheck.read_many(mismatched))

    for d in due:
        read, offer = results.get(("read", d.pk)), results.get(("offer", d.pk))
        offered_pin = offer if isinstance(offer, str) else ""
        if not offered_pin:
            # An offer is only ever this run's: one from an earlier run, another address or
            # before a failed probe isn't kept for anyone to pin.
            _offer(d, "", "", now)
        if read is None and offer is None:
            continue  # recorded above
        host = address(d)
        if offered_pin:
            _offer(d, offered_pin, host, now)
        if read is None:
            pin_obj = pin_for(d)
            if pin_obj is not None:
                status = "address_changed"
                detail = (
                    f"The SLC's address is {host or 'unknown'}, not {pin_obj.address}, the "
                    "address in its certificate pin. No login sent. Compare the offered "
                    "certificate, then update the pin's address and certificate"
                )
            elif isinstance(offer, slccheck.SlcError):
                status, detail = offer.status, str(offer)
            else:
                status = "awaiting_pin"
                detail = (
                    slccheck.FACTORY_MESSAGE
                    if offered_pin in slccheck.FACTORY_PINS
                    else "Compare the offered certificate with the SLC's own, then add an SLC "
                    "certificate pin for it"
                )
            _record(d, now, check_status=status, check_detail=detail)
            log = logger.warning if status == "address_changed" else logger.info
            log(f"SLC check {d.name}: {detail}")
            continue
        if isinstance(read, slccheck.SlcError):
            _record(
                d,
                now,
                check_status=read.status,
                check_detail=str(read),
            )
            logger.warning(f"SLC check {d.name}: {read}")
            continue
        pxid = d._custom_field_data[CF_DEVICE_ID]
        comparison = slccheck.compare(states[pxid], read.ports, now.timestamp())
        key = PENDING_KEY.format(pk=d.pk)
        confirmed, pending = slccheck.confirm(cache.get(key), comparison.mismatches)
        cache.set(key, pending, PENDING_TTL)
        warnings = list(read.warnings)
        age = slccheck.password_warning(logins[d.pk][2], now.timestamp())
        if age:
            warnings.append(age)
        _drift(d, comparison, confirmed, now, logger, user, events, counts)
        counts["compared"] += 1
        detail = (
            f"Read {len(read.ports)} ports; {len(comparison.mismatches)} differ, "
            f"{len(comparison.unsettled)} changed too recently to compare"
        )
        _record(
            d,
            now,
            check_status="ok",
            check_detail=" ".join([detail + "."] + [w + "." for w in warnings])[:500],
            last_read=now.isoformat(timespec="seconds"),
        )
        _offer(d, "", host, now)
        logger.info(
            f"SLC check {d.name}: signed in with {pin_for(d).secrets_group.name}, "
            f"read {len(read.ports)} ports, signed out ({read.seconds} s)"
        )
        for w in warnings:
            logger.warning(f"SLC check {d.name}: {w}")
    return events, counts


def _when(value, now):
    """A time this app stored in a custom field, or None. A device editor can write the field too:
    a time without a zone is read as UTC, and one still to come isn't ours."""
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when if when <= now else None


def _ports(device):
    from nautobot.dcim.models import ConsoleServerPort

    return {p.name: p for p in ConsoleServerPort.objects.filter(device=device)}


def _event(device, number, is_open, cf, lasted, now):
    return drift_event(
        is_open,
        "Nautobot",
        device.name or "",
        number,
        "percepxion_" + (cf.get("lx_px_drift") or ""),
        cf.get("lx_px_drift_percepxion") or "",
        cf.get("lx_px_drift_slc") or "",
        lasted,
        now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _lasted(since, now) -> str:
    start = _when(since, now)
    return short_duration(now - start) if start else "an unknown time"


def _drift(device, comparison, confirmed, now, logger, user, events, counts) -> None:
    current = {m.port: m for m in comparison.mismatches}
    confirmed = {m.port: m for m in confirmed}
    notes, changed = [], []
    for name, csp in _ports(device).items():
        number = port_number(name)
        if not number:
            continue
        cf = csp._custom_field_data
        was = cf.get("lx_px_drift") or ""
        m = confirmed.get(number)
        if m is not None:
            values = {
                "lx_px_drift": m.kind,
                "lx_px_drift_percepxion": clean_text(m.percepxion, 100),
                "lx_px_drift_slc": clean_text(m.slc, 100),
            }
            if was:
                if any(cf.get(k) != v for k, v in values.items()):
                    cf.update(values)
                    changed.append(csp)
                continue
            cf.update(values, lx_px_drift_since=now.isoformat(timespec="seconds"))
            notes.append(
                f"{name}: {PX_DRIFT_KINDS[m.kind]} (Percepxion shows "
                f"{values['lx_px_drift_percepxion']}, the SLC shows {values['lx_px_drift_slc']})."
            )
            events.append(_event(device, number, True, cf, "", now))
            counts["opened"] += 1
            changed.append(csp)
        elif was and number not in current and number in comparison.compared:
            lasted = _lasted(cf.get("lx_px_drift_since"), now)
            notes.append(f"{name}: resolved after {lasted} ({PX_DRIFT_KINDS.get(was, was)}).")
            events.append(_event(device, number, False, cf, lasted, now))
            for key in _PX_KEYS:
                cf[key] = None
            counts["closed"] += 1
            changed.append(csp)
    _save(device, changed, notes, logger, user)


def _close_all(devices, now, logger, user, events, counts) -> None:
    """Clear Percepxion drift on SLCs whose check is off: nothing checks it any more."""
    from nautobot.dcim.models import ConsoleServerPort

    if not devices:
        return
    open_ports = ConsoleServerPort.objects.filter(
        device__in=devices, _custom_field_data__lx_px_drift__isnull=False
    ).select_related("device")
    by_device = defaultdict(list)
    for csp in open_ports:
        if csp._custom_field_data.get("lx_px_drift"):
            by_device[csp.device].append(csp)
    for device, ports in by_device.items():
        notes = []
        for csp in ports:
            cf = csp._custom_field_data
            notes.append(f"{csp.name}: no longer checked; Percepxion drift cleared.")
            lasted = _lasted(cf.get("lx_px_drift_since"), now)
            events.append(_event(device, port_number(csp.name) or 0, False, cf, lasted, now))
            for key in _PX_KEYS:
                cf[key] = None
            counts["closed"] += 1
        _save(device, ports, notes, logger, user)


def _save(device, ports, notes, logger, user) -> None:
    from django.db import transaction
    from nautobot.extras.models import Note

    for line in notes:
        log = logger.info if "resolved after" in line or "cleared" in line else logger.warning
        log(f"Percepxion drift on {device.name} {line}")
    if not ports:
        return
    with transaction.atomic():
        for csp in ports:
            csp.validated_save()
        if notes:
            body = "\n".join(f"- {markdown_esc(line)}" for line in notes)
            Note.objects.create(
                assigned_object=device, user=user, note=f"{PX_DRIFT_NOTE_PREFIX}:\n\n{body}"
            )
