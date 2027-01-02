"""Nautobot SSoT app: Lantronix console servers from Percepxion."""

from importlib import metadata

from nautobot.apps import NautobotAppConfig

try:
    __version__ = metadata.version("nautobot-app-ssot-lantronix")
except metadata.PackageNotFoundError:  # source checkout on PYTHONPATH (dev stack)
    __version__ = "0.10.0"


class LantronixSSoTConfig(NautobotAppConfig):
    name = "nautobot_ssot_lantronix"
    verbose_name = "Lantronix SSoT"
    description = (
        "Sync Lantronix console servers, console ports and attached devices from Percepxion."
    )
    version = __version__
    author = "Lantronix"
    base_url = "ssot-lantronix"
    required_settings = []
    min_version = "3.1.0"
    max_version = "3.99"
    default_settings = {
        "default_location": "",
        "default_role": "Console Server",
        "default_status": "Active",
        "ssh_base_port": 3000,
        "model_rules": {},
        # Locations an existing device must be in to be adopted; empty = default_location.
        "adoption_locations": [],
        # Optional ServiceNow console paths: "attached_device" or "console_server".
        "servicenow_console_link_parent": "attached_device",
        # Metrics: firmware each model or product family should run, and how old the change
        # watch's last read may get before percepxion_exporter_up reports 0.
        "firmware_targets": {},
        "metrics_stale_minutes": 15,
        # True serves the metrics that name console servers and attached devices even where
        # Nautobot's METRICS_AUTHENTICATED is off and /metrics/ needs no login.
        "metrics_without_login": False,
        # Chat: [{"format": "slack" | "teams", "secret": "<Nautobot Secret name>"}]
        "chat_webhooks": [],
        # Direct SLC check: minutes between reads of each SLC with lx_slc_check on, the only
        # Secrets Groups whose login it may send, and optionally the only networks it may reach.
        "slc_check_interval_minutes": 15,
        "slc_check_secrets_groups": [],
        "slc_check_networks": [],
    }


config = LantronixSSoTConfig
