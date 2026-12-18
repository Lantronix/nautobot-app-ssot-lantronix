"""Names shared by the adapters and bootstrap. No Nautobot imports."""

MANUFACTURER = "Lantronix"
PLATFORM_NAME = "Lantronix ITM OS"
NETWORK_DRIVER = "lantronix_itmgos"  # matches the Netmiko driver
CF_DEVICE_ID = "percepxion_device_id"
CF_FIRMWARE = "lx_firmware_version"  # running firmware Percepxion reports
CF_MGMT_IP = "lx_mgmt_ip"  # management IP Percepxion reports; never written to IPAM

# diffsync attribute -> console server port custom field key
PORT_CF = {
    "state": "lx_port_state",
    "attached": "lx_attached",
    "attached_type": "lx_attached_type",
    "attached_model": "lx_attached_model",
    "attached_os_version": "lx_attached_os_version",
    "attached_serial": "lx_attached_serial",
    "attached_hostname": "lx_attached_hostname",
    "attached_ip": "lx_attached_ip",
    "attached_last_seen": "lx_attached_last_seen",
    "ssh_port": "lx_ssh_port",
}

PORT_CF_LABELS = {
    "lx_port_state": "Port state",
    "lx_attached": "Device attached",
    "lx_attached_type": "Attached type",
    "lx_attached_model": "Attached model",
    "lx_attached_os_version": "Attached OS version",
    "lx_attached_serial": "Attached serial",
    "lx_attached_hostname": "Attached hostname",
    "lx_attached_ip": "Attached management IP",
    "lx_attached_last_seen": "Attached last seen",
    "lx_ssh_port": "Console SSH port",
}

# Cable drift on a console server port: what Nautobot's cable says against what the SLC reports.
# lx_drift holds the kind, so a port list filters on it; it is empty when the port agrees.
DRIFT_CF_LABELS = {
    "lx_drift": "Cable drift",
    "lx_drift_recorded": "Cable drift: recorded",
    "lx_drift_reported": "Cable drift: reported",
    "lx_drift_since": "Cable drift since",
}
DRIFT_KINDS = {
    "disconnected": "cabled, the SLC reports Disconnected",
    "not_recorded": "the SLC reports a device, no cable recorded",
    "different_device": "cabled to a different device than the SLC reports",
}
DRIFT_NOTE_PREFIX = "Lantronix SSoT, cable drift"

# Direct SLC check, per SLC (device). An administrator sets the first two; the change watch
# writes the rest. The login comes from the device's Secrets Group (REST username and password).
CF_SLC_CHECK = "lx_slc_check"
CF_SLC_PIN = "lx_slc_cert_sha256"
SLC_CHECK_SETTINGS_CF = {
    CF_SLC_CHECK: "SLC check",
    CF_SLC_PIN: "SLC check: certificate SHA-256",
}
SLC_CHECK_RESULT_CF = {
    "lx_slc_check_status": "SLC check: result",
    "lx_slc_check_detail": "SLC check: detail",
    "lx_slc_checked": "SLC check: checked",
    "lx_slc_last_read": "SLC check: last read",
    "lx_slc_cert_offered": "SLC check: certificate offered",
    # "<pin>@<address>": the address the pin was first read at. Clear it to accept a new one.
    "lx_slc_pin_bound": "SLC check: pinned for",
}
SLC_CHECK_GROUP = "Lantronix SLC check"
# Percepxion drift on a console server port: Percepxion's state against the SLC's own report.
PX_DRIFT_CF_LABELS = {
    "lx_px_drift": "Percepxion drift",
    "lx_px_drift_percepxion": "Percepxion drift: Percepxion shows",
    "lx_px_drift_slc": "Percepxion drift: SLC shows",
    "lx_px_drift_since": "Percepxion drift since",
}
PX_DRIFT_KINDS = {
    "state": "Percepxion and the SLC show different states",
    "device": "Percepxion and the SLC show different devices",
}
PX_DRIFT_NOTE_PREFIX = "Lantronix SSoT, Percepxion drift"

LABEL_MAX = 64
DESCRIPTION_MAX = 200
FACT_MAX = 100


def port_name(number: int) -> str:
    """Console server port name in the Lantronix device types: Port-01, Port-17, Port-48."""
    return f"Port-{number:02d}"


def slug_to_model(slug: str) -> str:
    """Device-type library slug to the Nautobot device type model: lantronix-slc9016 -> SLC9016."""
    return slug.removeprefix("lantronix-").upper()


# lx_ssh_port holds the port's SSH TCP port as text, this word when SSH to the port is turned
# off on the unit, or nothing when the unit's configuration hasn't been read.
SSH_PORT_OFF = "off"
