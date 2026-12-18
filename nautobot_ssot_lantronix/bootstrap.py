"""Create the Nautobot objects the sync relies on, reusing any that exist.

Runs on real syncs only, so a dry run writes nothing.
"""

from __future__ import annotations

from .constants import (
    CF_DEVICE_ID,
    CF_FIRMWARE,
    CF_MGMT_IP,
    CF_SLC_CHECK,
    CF_SLC_PIN,
    DRIFT_CF_LABELS,
    MANUFACTURER,
    NETWORK_DRIVER,
    PLATFORM_NAME,
    PORT_CF_LABELS,
    PX_DRIFT_CF_LABELS,
    SLC_CHECK_GROUP,
    SLC_CHECK_RESULT_CF,
    SLC_CHECK_SETTINGS_CF,
    SSH_PORT_OFF,
)

LINK_NAME = "Lantronix: Open console"
_OCTET = r"(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
IPV4_RE = rf"^({_OCTET}\.){{3}}{_OCTET}$"
# 64 hex digits, with or without colons between pairs; the app removes the colons.
PIN_RE = r"^([0-9A-Fa-f]{64}|([0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2})$"


def ensure_objects(config, logger) -> None:
    from django.contrib.contenttypes.models import ContentType
    from nautobot.dcim.models import ConsoleServerPort, Device, Manufacturer, Platform
    from nautobot.extras.choices import CustomFieldTypeChoices
    from nautobot.extras.models import CustomField, CustomLink, Role

    manufacturer, _ = Manufacturer.objects.get_or_create(name=MANUFACTURER)
    if not Platform.objects.filter(network_driver=NETWORK_DRIVER).exists():
        Platform.objects.get_or_create(
            name=PLATFORM_NAME,
            defaults={"manufacturer": manufacturer, "network_driver": NETWORK_DRIVER},
        )
        logger.info(f"Created platform {PLATFORM_NAME}")

    device_ct = ContentType.objects.get_for_model(Device)
    port_ct = ContentType.objects.get_for_model(ConsoleServerPort)
    role, created = Role.objects.get_or_create(name=config.default_role)
    role.content_types.add(device_ct)
    if created:
        logger.info(f"Created role {config.default_role}")

    fields = [
        (CF_DEVICE_ID, "Percepxion device ID", CustomFieldTypeChoices.TYPE_TEXT, device_ct),
        (CF_MGMT_IP, "Percepxion management IP", CustomFieldTypeChoices.TYPE_TEXT, device_ct),
        (CF_FIRMWARE, "Firmware version", CustomFieldTypeChoices.TYPE_TEXT, device_ct),
    ]
    for key, label in PORT_CF_LABELS.items():
        cf_type = (
            CustomFieldTypeChoices.TYPE_BOOLEAN
            if key == "lx_attached"
            else CustomFieldTypeChoices.TYPE_TEXT
        )
        fields.append((key, label, cf_type, port_ct))
    for key, label in {**DRIFT_CF_LABELS, **PX_DRIFT_CF_LABELS}.items():
        fields.append((key, label, CustomFieldTypeChoices.TYPE_TEXT, port_ct))
    grouping = {}
    for key, label in {**SLC_CHECK_SETTINGS_CF, **SLC_CHECK_RESULT_CF}.items():
        cf_type = (
            CustomFieldTypeChoices.TYPE_BOOLEAN
            if key == CF_SLC_CHECK
            else CustomFieldTypeChoices.TYPE_TEXT
        )
        fields.append((key, label, cf_type, device_ct))
        grouping[key] = SLC_CHECK_GROUP
    for key, label, cf_type, ct in fields:
        cf, created = CustomField.objects.get_or_create(
            key=key,
            defaults={
                "label": label,
                "type": cf_type,
                "grouping": grouping.get(key, "Lantronix"),
            },
        )
        cf.content_types.add(ct)
        if key == CF_MGMT_IP and cf.validation_regex != IPV4_RE:
            # The value goes into the Open console URL: only a dotted IPv4 address is allowed.
            cf.validation_regex = IPV4_RE
            cf.save()
        if key == CF_SLC_PIN and cf.validation_regex != PIN_RE:
            cf.validation_regex = PIN_RE
            cf.save()
        if created:
            logger.info(f"Created custom field {key}")

    # SSH to the SLC's console port from the port page. The text renders empty (so Nautobot
    # hides the button) unless the device is synced, the port is one of the unit's numbered
    # Port-NN ports and there is an address: the primary IP, else the Percepxion-reported one.
    text, target_url = console_link(config.ssh_base_port)
    link, created = CustomLink.objects.get_or_create(
        name=LINK_NAME,
        defaults={
            "content_type": port_ct,
            "text": text,
            "target_url": target_url,
            "button_class": "primary",
            "new_window": False,
            "weight": 100,
        },
    )
    # The app owns what the button opens. Weight, group and style are the admin's to change.
    if not created and (link.text, link.target_url, link.content_type) != (
        text,
        target_url,
        port_ct,
    ):
        link.text, link.target_url, link.content_type = text, target_url, port_ct
        link.validated_save()


def console_link(ssh_base_port: int) -> tuple[str, str]:
    """Jinja text and URL of the Open console custom link.

    The TCP port is the port's own SSH port, synced from the unit's configuration into
    ``lx_ssh_port``. With nothing synced it is the base port plus the port number, the unit's
    factory numbering. No button where the unit has SSH to the port turned off.
    """
    numbered = "obj.name[:5] == 'Port-' and (obj.name[5:] | int(-1)) > 0"
    address = "obj.device.primary_ip or obj.device.cf.lx_mgmt_ip"
    # .get(): a port made before the field existed, or by hand, has no such key.
    ssh_on = f"obj.cf.get('lx_ssh_port') != '{SSH_PORT_OFF}'"
    text = (
        "{% if obj.device.cf.percepxion_device_id and "
        f"{numbered} and ({address}) and {ssh_on} %}}Open console{{% endif %}}"
    )
    target_url = (
        "{% set host = (obj.device.primary_ip.host if obj.device.primary_ip "
        "else obj.device.cf.lx_mgmt_ip) | string %}"
        "{% set synced = obj.cf.get('lx_ssh_port') | int(0) %}"
        "ssh://{{ '[' ~ host ~ ']' if ':' in host else host }}:"
        f"{{{{ synced if 0 < synced < 65536 else {int(ssh_base_port)} + (obj.name[5:] | int) }}}}"
    )
    return text, target_url
