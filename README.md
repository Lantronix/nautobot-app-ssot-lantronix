# nautobot-app-ssot-lantronix

A [Nautobot SSoT](https://github.com/nautobot/nautobot-app-ssot) integration that keeps Nautobot current with the Lantronix SLC 9000, SLC 8000 and EMG console servers managed by Percepxion. Nobody has to type console server inventory into Nautobot by hand.

The **Percepxion to Nautobot** job reads Percepxion and:

- creates each console server in Nautobot with the right device type, so its console server ports come from the device type
- labels each console server port with the name configured on the console server, and describes it with the hostname of the attached device
- records the port state and the attached device's type, model, OS version, serial, hostname and management IP in custom fields on the port, when the console server reports them
- adds an **Open console** link on each port that launches an SSH session through the console server (`ssh://<console server>:<the port's SSH port>`), kept in step with the console server's own settings

The job never writes to Percepxion or to a console server, and never deletes anything in Nautobot. Like every SSoT job, it can run as a dry run that shows the diff without writing.

The app also registers the **AOOB console coverage gate** job, and two optional modules build on the synced data:

- **ServiceNow console paths**: the stock nautobot-ssot ServiceNow job plus a "Connects to" relationship between each attached device and the console server port that reaches it.
- **Golden Config**: a Nornir dispatcher that backs up SLC configuration with every secret masked, for Nautobot Golden Config backup, intended and compliance jobs.

![The SSoT sync diff for a console server and its ports, read from Percepxion](https://raw.githubusercontent.com/Lantronix/nautobot-app-ssot-lantronix/main/docs/images/ssot-sync-diff.png)

![Console server ports labeled with the name set on the console server and described with the attached device's hostname](https://raw.githubusercontent.com/Lantronix/nautobot-app-ssot-lantronix/main/docs/images/console-server-ports.png)

![A console server port with the attached device's details in custom fields, and an Open console button](https://raw.githubusercontent.com/Lantronix/nautobot-app-ssot-lantronix/main/docs/images/port-attached-device.png)

## Requirements

| | |
|---|---|
| Nautobot | 3.1 or later, below 4.0 |
| nautobot-ssot | 4.8 or later, below 5 |
| Python | 3.11 to 3.14 |
| Percepxion | Percepxion cloud or on-premises, and a Percepxion user with the **tenant_user** role in the organization you sync. No administrator role is needed. Telemetry must be on for each console server, or its port states aren't reported. |
| Device types | Lantronix SLC and EMG device types, imported before the first sync. The definitions are in [`docker/device-types`](docker/device-types). |

### Compatibility

| nautobot-app-ssot-lantronix | Nautobot | nautobot-ssot | Python |
|---|---|---|---|
| 0.3.0 and later | 3.1 and later 3.x | 4.8 and later 4.x | 3.11 to 3.14 |
| 0.1.0 to 0.2.0 | 3.1 and later 3.x | 4.8 and later 4.x | 3.10 to 3.14 |

CI runs the tests against Nautobot 3.1, 3.2 and 3.3. Beyond nautobot-ssot, the core sync needs no other app or service. The optional ServiceNow module needs `nautobot-ssot[servicenow]`, and the optional Golden Config module needs Nautobot Golden Config and a Netmiko release that includes the `lantronix_itmgos` driver.

## Install

1. Install the package into the Nautobot environment:

   ```
   pip install nautobot-app-ssot-lantronix
   ```

   To pin a version, install `nautobot-app-ssot-lantronix==X.Y.Z` with a version from the [releases](https://github.com/Lantronix/nautobot-app-ssot-lantronix/releases). For the ServiceNow module, install `"nautobot-app-ssot-lantronix[servicenow]"`. For a Docker install, follow [Docker](#docker) instead of these steps.

2. Enable and configure the app in `nautobot_config.py` (see [Configuration](#configuration)).

3. Run `nautobot-server post_upgrade` and restart Nautobot and its Celery worker.

4. Import the device types for your hardware from [`docker/device-types`](docker/device-types) with **Devices > Device Types > Import**, and create the location set as `default_location`.

5. Run the job (see [First sync](#first-sync)).

On the first run the app creates the manufacturer `Lantronix`, the platform `Lantronix ITM OS` (network driver `lantronix_itmgos`), the device role you configure, the custom fields it writes and the **Lantronix: Open console** custom link, and reuses any that already exist.

## Docker

This runs Nautobot 3.3 with nautobot-ssot and the app in Docker, including its database and Redis. You need Docker with Compose and a Percepxion user with the **tenant_user** role.

1. Clone the repository and create your settings file:

   ```
   git clone https://github.com/Lantronix/nautobot-app-ssot-lantronix.git
   cd nautobot-app-ssot-lantronix/docker
   cp env.example .env
   ```

2. Fill in every value in `.env`. Generate the secret key and passwords with `openssl rand -hex 32`, and the API token with `openssl rand -hex 20`.

3. Build and start Nautobot. The first start runs the database migrations and can take several minutes.

   ```
   docker compose up -d --build
   ```

4. Import the device types and create the **Console Servers** location. Running this again changes nothing that already exists.

   ```
   docker compose exec nautobot nautobot-server nbshell --command "exec(open('/opt/nautobot-lantronix/setup.py').read())"
   ```

5. Open http://localhost:8080, sign in as `admin` with `NAUTOBOT_SUPERUSER_PASSWORD`, and follow [First sync](#first-sync).

To use another port, set `NAUTOBOT_PORT` in `.env`. The stack runs as Compose project `nautobot-lantronix`, so its containers and database stay separate from any other Nautobot on the host.

## First sync

1. Go to **Jobs > Jobs**, edit **Percepxion to Nautobot** and enable it.
2. Run it with **Dryrun** on to see the diff without writing anything.
3. Run it again with **Dryrun** off.

## Configuration

The Percepxion endpoint, organization and credentials come only from environment variables. They're never stored in the Nautobot database, job inputs or logs.

| Variable | |
|---|---|
| `PERCEPXION_URL` | API base, for example `https://api.percepxion.ai/api`. Must use `https://`. |
| `PERCEPXION_USERNAME`, `PERCEPXION_PASSWORD` | The Percepxion user the job signs in as |
| `PERCEPXION_ORG_ID` | The Percepxion organization to sync |
| `PERCEPXION_CA_BUNDLE` | Optional CA bundle for on-premises Percepxion |
| `PERCEPXION_VERIFY` | Optional. `false` turns TLS certificate checking off; the job log warns on every run. Prefer `PERCEPXION_CA_BUNDLE`. |
| `PERCEPXION_WEBHOOK_SECRETS` | Optional. Signing secrets for the events URL, comma-separated, each at least 32 characters. Two while rotating. See [Syncing on change](#syncing-on-change). |
| `PERCEPXION_SYNC_USER` | Optional. The Nautobot user that focused syncs started by events run as. Required for the events URL. |

```python
PLUGINS = ["nautobot_ssot", "nautobot_ssot_lantronix"]

PLUGINS_CONFIG = {
    "nautobot_ssot": {"hide_example_jobs": True},
    "nautobot_ssot_lantronix": {
        "default_location": "Main Site",   # location for new console servers (must exist)
        "default_role": "Console Server",
        "default_status": "Active",
        "ssh_base_port": 3000,             # used only for units whose port settings aren't read
        # "read_port_config": False,       # don't read each port's SSH port (see Open console)
        "model_rules": {},                 # see Device models
        # "identify_models": False,        # don't run show sysconfig (see Device models)
        # "taa_models": True,              # your SLC 8000 units are the TAA version
        # "adoption_locations": ["Main Site"],  # where existing devices may be adopted
        # "manage_cables": True,           # console cables follow the SLC (see Console cables)
        # "cable_no_signal_after": "2d",   # keep a cable this long after its port loses signal
        # "webhook_secrets": [...],        # or PERCEPXION_WEBHOOK_SECRETS (see Syncing on change)
        # "sync_user": "percepxion-sync",  # or PERCEPXION_SYNC_USER
        # Direct SLC check (see Direct SLC check):
        # "slc_check_interval_minutes": 15,             # 5 to 1440
        # "slc_check_secrets_groups": ["SLC check login"],  # the only groups a pin may use
        # "slc_check_networks": ["10.20.0.0/16"],       # required: the only networks it reaches
    },
}
```

A missing setting stops the job with an error that names the setting, never its value.

Each run logs in to Percepxion, reads, then revokes its refresh token and closes the connection. Percepxion keeps the access token it issued valid until that token expires, which the app can't shorten.

### Device models

Percepxion reports an SLC's model as its total number of serial ports. It doesn't report the power supplies, an SLC 9000's Ethernet switch module or whether an SLC 8000 has copper or SFP network ports, so several SLC 9000 and SLC 8000 SKUs look the same in Percepxion. The job picks the device type from `show sysconfig` output stored in Percepxion, which has the exact model of an SLC 9000, and the power supplies, modules and network ports of an SLC 8000, then from `model_rules`, then from a single device type that matches the port counts.

When none of these settles an SLC, a full sync has Percepxion run `show sysconfig` on it, waits up to 90 seconds and creates the device in the same run. An answer that comes later is used by the next sync. `show sysconfig` is a read-only command and the only one the app can start. It goes only to units that are Connected and not settled another way, at most once a day each, as one Percepxion job for all of them; a dry run or a focused sync never sends it. The **tenant_user** role is enough. To turn it off, set `"identify_models": False` (`PERCEPXION_IDENTIFY_MODELS=false`).

An **SLC 8000** doesn't report whether it's the standard or the TAA version, which are the same hardware. The job uses the standard type (ending in S). Set `"taa_models": True` (`PERCEPXION_TAA_MODELS=true`) if you buy TAA units (ending in G). An Ethernet switch module is an add-on and isn't part of the device type.

An **EMG**'s model number in Percepxion already names its port and radio modules, so its type needs no command. The type is the order code the unit was sold under: Wi-Fi and the dial-up modem on an EMG 8500, and an Ethernet switch module on any EMG, are add-ons that don't change it. Every EMG 7500 is a cellular model, also when the unit doesn't detect its modem. An APAC LTE module is reported like any other LTE module, so an APAC unit gets the standard LTE type; change it in Nautobot.

A rule maps `MODEL|RJ45|USB` to a device type, for fleets that buy one variant:

```python
"model_rules": {"SLC9016|16|0": "lantronix-slc9016-16e"}
```

A device the job can't resolve isn't created; the job log names it, what it's waiting for and the candidate types. A combination of modules that isn't sold as one model, such as 32 RJ45 and 16 USB ports on an SLC 8000, has no device type, so the job skips that unit and names it in the log.

### What the job changes in Nautobot

| Object | Job writes | Job never changes |
|---|---|---|
| Console server (device) | created with name, type, location, role, platform, serial and the Percepxion device ID; management IP in a custom field, never in IPAM | location, role or type of an existing device |
| Console server port | label (the port's name on the console server), description (attached device hostname), port state and attached-device custom fields | name, anything else |
| Console cable | only with `manage_cables` on, see [Console cables](#console-cables) | any cable that doesn't run between a synced console server port and a console port |

The console server is the source of truth for port labels and descriptions. A label edited by hand in Nautobot is overwritten on the next sync; rename the port on the console server instead. An existing Nautobot device is adopted only when it's a Lantronix device on the Lantronix platform (or none) whose serial matches, or that has no serial and the same name; anything else with the same name is reported and left alone. Adoption links the device and renames it to its Percepxion name, with no approval step, and the job log records the old name.

Adoption is limited to devices in `default_location` or a location under it. To adopt elsewhere, list the location names in `adoption_locations`, or set `["*"]` for any location. A matching device outside those locations is reported in the job log and left alone. Each name must match exactly one location; if two locations share a name, no device is adopted under that name until you rename one. Tenants aren't checked, so keep `adoption_locations` to locations whose devices this Percepxion organization should manage.

### Who can run the job

Anyone with permission to run **Percepxion to Nautobot** creates and updates console servers and their ports through it, whatever their own object permissions on devices. That is how Nautobot SSoT jobs work. Grant the run permission for this job only to people who should manage that inventory.

The job has a soft time limit of 2 hours and a hard limit 5 minutes later. Change either on the job's edit page under **Jobs > Jobs**.

## Console cables

With `"manage_cables": True` in the app's settings (or `PERCEPXION_MANAGE_CABLES=true` in the environment), each run makes the console cables on synced SLC ports match what the SLC reports, after it syncs devices and ports. Percepxion becomes the system of record for those cables: a cable drawn by hand on a synced SLC port is removed or replaced when the SLC reports something different. It's off by default.

The rules are narrow on purpose:

- A port's cable is removed when the SLC has reported the port **Disconnected** for the time in `cable_no_signal_after` (see below). A port that is Identifying, Unidentified or Authenticating keeps its cable.
- A cable is created only when the SLC reports an attached device whose serial matches exactly one Nautobot device in the SLCs' locations, narrowed by `adoption_locations` (or, with no serial match, whose name matches exactly one such device, ignoring case), and that device has one console port, or exactly one named Console. A name-only match never replaces another device's cable, and moves the device's own cable to a free port only when the serials don't contradict each other.
- A device that turns up on a different SLC port moves once its old port reports Disconnected: its old cable goes and a new one is drawn. The serial and hostname are the attached device's own claim, so a report alone never pulls a cable off a port that still has something plugged in.
- Cables that end on anything other than a console port, such as a patch panel's front port, are never touched, on either end. The job log reports them.
- Ports the telemetry view didn't report this run are left as they are.

`cable_no_signal_after` (or `PERCEPXION_CABLE_NO_SIGNAL_AFTER` in the environment) sets how long a cable stays in Nautobot after its port loses signal. A device that is powered off looks the same to the SLC as a cable that was pulled, so choose the wait that suits your site:

| Value | What happens |
|---|---|
| `"0"` (default) | The cable is removed at the next run. Nautobot always shows what is connected now, and a device that is powered off has no cable until it is back. |
| `"15m"`, `"4h"`, `"2d"`, `"1d 6h"` | The cable stays for that long. If the signal comes back first, nothing changes. |
| `"never"` | The cable stays until you delete it, or the SLC reports a different device on the port or the same device on another port. |

The wait starts at the first run that sees no signal, and the cable is removed at the first run after it ends, so the job's schedule sets how exact it is. While a cable is kept, the port's **No signal since** field holds the time and the job log lists the port as `cabled_no_signal`. A device that moves to another port doesn't wait: once the new port identifies it, the same run updates both ports.

New cables have status Connected, the label "Observed by SLC discovery" and the tag `lantronix-discovered`. Each change adds a note to the attached device naming the SLC port and the reason, and the job log lists every change and every port it left alone with why. All cable changes in a run are written in one transaction and appear in Nautobot's change log under the job. A dry run logs the plan and writes nothing; because the devices aren't written either, a dry run plans only for SLCs already in Nautobot.

The job's **Manage console cables** input turns it on or off for one run. Leave it at **App setting** for scheduled and API runs, which send no input.

### Cable drift

Every run, full or focused, with cable management on or off, compares Nautobot's console cables with what each SLC reports, port by port, and records each difference on the SLC's console server port in four custom fields: **Cable drift** (`lx_drift`), **Cable drift: recorded**, **Cable drift: reported** and **Cable drift since**.

| `lx_drift` | Meaning |
|---|---|
| `disconnected` | Nautobot has a cable on the port; the SLC reports it Disconnected |
| `not_recorded` | The SLC reports a device that matches one Nautobot device, and the port has no cable |
| `different_device` | The cable goes to another device than the one the SLC reports |

When drift opens or resolves, the run adds a note to the SLC naming the port, both sides and, on resolution, how long it lasted, and logs it. Filter console server ports on the **Cable drift** field to list current drift. With cable management on, the run fixes what it can first, so the drift left is what it wasn't allowed to fix (the job log says why). With `cable_no_signal_after` set, a cable kept through the wait counts as drift until the signal is back or the cable goes, so a device powered off for maintenance shows here, in chat and as `OOBCableDrift`. Ports with no telemetry state in a run keep their fields as they were. A port whose attached device isn't identified, or matches no Nautobot device, has no drift. A dry run logs drift and writes nothing.

## Syncing on change

**Percepxion to Nautobot** reads every console server. Two jobs keep Nautobot current between its runs by syncing only the units that changed, usually within seconds of the change:

- **Percepxion focused sync** runs the same sync for just the requested console servers, so every other device, port and cable is left alone. Requests that arrive while one waits to start join it, so a burst of changes across a few units becomes one run. If another Percepxion sync is running, it waits for that one and runs after it. Events and the change watch start it; run on its own with nothing waiting, it does nothing. Enable it under **Jobs > Jobs**.
- **Percepxion change watch** reads each linked console server's port state and requests a focused sync for the ones whose ports changed since its last check. Enable it and schedule it with a custom crontab such as `*/5 * * * *`. It needs no inbound connection and makes one Percepxion port search and one device search per check, a few requests for any fleet size. It also feeds the [metrics](#metrics). With events flowing, schedule it rarely or not at all.

**Events.** With `webhook_secrets` and `sync_user` set and the focused sync job enabled, the app takes signed Percepxion events at:

```
POST /api/plugins/ssot-lantronix/events/
```

Events use webhook-payload v1: an HMAC-SHA256 signature over `<timestamp>.<body>`, sent in the `X-Percepxion-Timestamp` and `X-Percepxion-Signature: v1=<hex>` headers. The URL needs no Nautobot token, because the signature is the authentication. A port attach, port state or device status event for `PERCEPXION_ORG_ID` requests a focused sync of that console server and answers 202. Other event types and repeated event IDs answer 204. A bad signature, or a timestamp more than 5 minutes off, answers 401. A malformed body, or another organization's event, answers 400. Until events are fully set up, the URL answers 404, and the worker log's `nautobot_ssot_lantronix.events` line says what's missing. Nothing from the event body is logged or stored beyond the device ID. Nautobot has to be reachable from whatever sends the events.

Focused syncs run as `sync_user`, or as the user who scheduled the change watch. They write through the same SSoT job, so the change log and the job results show each one.

## Direct SLC check

Percepxion's view of a port can differ from the SLC's own, for example after an interruption in the SLC's connection to Percepxion. Where Nautobot can reach an SLC over HTTPS, the **Percepxion change watch** can read the SLC's port list from the SLC itself and compare it with Percepxion's. This is for the SLC 9000: the SLC 8000 and EMG have no port list in their API. It's off until you turn on **SLC check** (`lx_slc_check`) on the SLC's device, in the **Lantronix SLC check** custom field group.

**The login.** The SLC has no read-only right. The least that can read ports is a local user with only the **Device Port Operations** (`do`) right and its data, listen and clear ports set to an unused port such as U1, so it can't open, watch or clear any device console. On each SLC's CLI:

```
set localusers add portcheck group default permissions do dataports U1 listenports U1 clearports U1
```

Put the login in a Secrets Group with access type **REST** and secret types **Username** and **Password**, name that group in `slc_check_secrets_groups`, and choose it in the SLC's certificate pin (below). The check sends no login from any group not named there, and never uses the Secrets Group on the device itself, because anyone who can edit the device can change that. If a Secret in the group builds its path or name from the device (`{{ obj.name }}`), whoever can edit that field of the device chooses which secret is read: use fixed parameters. Set `slc_check_networks` to your SLCs' management networks: a check never connects anywhere else, whatever a device's address is changed to, and with it unset no SLC is contacted. Loopback, link-local, multicast and reserved addresses are always refused. The app reads the Secrets at check time and stores nothing. After each read the check reports, as a warning, any right or device port the SLC says the login has beyond that, and warns once the password Secret was last changed more than 90 days ago (edit the Secret when you rotate the password). Use a local SLC user: directory logins (TACACS+, RADIUS, LDAP) aren't supported for this check yet.

**The certificate pin.** The check sends a login only to an SLC with an **SLC certificate pin** (**Apps > Lantronix SSoT > SLC certificate pins**, or `/api/plugins/ssot-lantronix/slc-certificate-pins/`). A pin holds the SHA-256 fingerprint of the SLC's certificate (64 hex digits, colons allowed), the one address the login may go to, and the Secrets Group with the login. The comparison happens in the TLS handshake: no login is sent to an SLC whose certificate doesn't match. Give each SLC a certificate of its own first: a fingerprint identifies one SLC only when no other SLC has that certificate, which isn't so for the one it ships with. A pin for that one is refused. Without a pin, a check reads only the certificate the SLC offers, sends nothing else, and records that fingerprint and its address, shown on the device page under **SLC check: certificate offered**. Only the check writes that record, so a device editor can't plant a fingerprint for someone to pin. Compare it with your own record of the certificate (for example `openssl x509 -noout -fingerprint -sha256 -in slc.pem`) before you pin it; the device page's **Pin offered certificate** button opens the pin form filled in with both. On an SLC that already has a pin the button says **Replace pinned certificate**, and the page shows the pinned values beside the offered ones. If the SLC's address changes (its primary IP or `lx_mgmt_ip`), the check sends no login, records what the new address offers, reports `address_changed` and waits until someone updates the pin. A replaced certificate stops the check the same way. Pin changes are in Nautobot's change log.

**Who can do what.** Pins have their own permissions (add, change and delete on SLC certificate pins), separate from devices. Someone who can edit an SLC's device can turn the check on and change the device's address, but can't send the login anywhere the pin doesn't name, or choose another login. Grant pin permissions only to people who may decide where the SLC login goes; the pin form also needs view permission on devices and Secrets Groups.

**What a check does.** At most once per `slc_check_interval_minutes` (15 by default), right after the change watch's port search, for each SLC Percepxion shows connected: it signs in, reads `GET /api/v2/ports` once, signs out, and compares each port's discovery state, and, when both sides show the same attached state, the attached device's hostname. Up to four SLCs are read at a time; a 16-port SLC takes about 4 seconds. Its address is the primary IP, else the management IP Percepxion reports. Loopback and link-local addresses are refused. A port the SLC changed in the last two minutes isn't compared yet. The result goes in the device's **SLC check: result**, **detail**, **checked** and **last read** fields, written without a change-log entry so a check every 15 minutes doesn't fill the change log.

**Percepxion drift.** A difference seen on two checks in a row, with the same values, is recorded on the SLC's console server port in **Percepxion drift** (`lx_px_drift`: `state` or `device`), **Percepxion drift: Percepxion shows**, **Percepxion drift: SLC shows** and **Percepxion drift since**, with a note on the SLC. A check that compares the port and finds agreement clears the fields and adds a note with how long it lasted. A check that can't read the SLC leaves them as they are. Turning the check off clears them. Each opened and resolved drift is posted to [chat](#chat).

Each check writes one line to the change watch's job log: the SLC, the Secrets Group used, how many ports it read and how long it took. The SLC's own audit log records each REST login.

## Chat

Every run of **Percepxion to Nautobot** and **Percepxion focused sync** can post console port changes and cable drift to Slack or Microsoft Teams through incoming webhooks. Keep each webhook URL in a Nautobot Secret (it's a credential) and list them in the app settings:

```python
"chat_webhooks": [
    {"format": "slack", "secret": "Lantronix Slack webhook"},
    {"format": "teams", "secret": "Lantronix Teams webhook"},
],
```

`format` is `slack` for a Slack incoming webhook or `teams` for a Teams Workflows webhook, which gets an Adaptive Card. The Secret's value must be an `https://` URL. A missing Secret or a bad entry turns chat off for that run with an error in the job log that names the entry, never the URL. A dry run posts nothing.

| Message | When |
|---|---|
| New device on port N | A port with no device now has one |
| Different device on port N | The attached device's model, serial or hostname changed |
| Device removed from port N | A port that had a device now has none (the message names the device that was there) |
| Cable drift on port N | Cable drift opened (see [Cable drift](#cable-drift)) |
| Cable drift resolved on port N | Cable drift closed, with how long it lasted |
| Percepxion out of step on port N | Percepxion drift opened, from the change watch (see [Direct SLC check](#direct-slc-check)) |
| Percepxion back in step on port N | Percepxion drift cleared, with how long it lasted |

Each message lists the console server, port, model, hostname and state (or, for drift, what's recorded and what's reported). State changes while a device stays attached, last-seen updates and label edits aren't posted, and neither is anything from a console server's first sync. A run posts at most 20 messages; the rest become one "N more console port changes" message. Values that attached devices report are cut to 100 characters and escaped, so a device can't add mentions, links or formatting. A failed post is logged with its HTTP status, never the URL, and retried once after 5 seconds; it never fails or holds up the sync. Messages are posted after the sync's writes are saved.

## Metrics

The app adds Prometheus metrics for your console servers to Nautobot's own `/metrics/` URL, built from what the **Percepxion change watch** last read, so schedule the change watch to keep them current. A scrape never calls Percepxion. Turn `METRICS_AUTHENTICATED` on in `nautobot_config.py` and scrape with a token. Without it Nautobot serves `/metrics/` to anyone who can reach it, so the app then leaves out every metric that names a console server or an attached device and serves only the `percepxion_exporter_` ones. To serve them all without a login, on a URL only your monitoring can reach, set `metrics_without_login` to `True` in the app settings. Any user's token reads all the metrics: Nautobot doesn't apply object permissions to them.

Each change watch run adds one Percepxion device search to its port search, for the health values. `percepxion_exporter_up` turns 0 once the last read is older than `metrics_stale_minutes` (15 by default; set it to three times your watch schedule), or nothing has been read yet.

| Metric | Labels | Value |
|---|---|---|
| `percepxion_exporter_up` | | 1 while the change watch has read Percepxion recently |
| `percepxion_exporter_last_success_timestamp_seconds` | | Time of the last successful read |
| `percepxion_exporter_errors_total` | `stage` | Failed reads: `login`, `port_search`, `device_search` |
| `percepxion_device_info` | `device_id`, `device`, `model`, `product_family`, `dev_type`, `serial` | 1 per console server |
| `percepxion_device_up` | `device_id`, `device` | 1 when Percepxion reports it Connected |
| `percepxion_device_status` | `device_id`, `device`, `status` | 1 for the current Percepxion status |
| `percepxion_device_firmware_info`, `percepxion_device_firmware_on_target` | `model`, `version`, and `target` | Running firmware; on target when `firmware_targets` names one for the model or product family |
| `percepxion_device_last_contact_timestamp_seconds`, `percepxion_device_temperature_celsius`, `percepxion_device_power_supply_ok` | `supply` for the last | Health from Percepxion's device record |
| `percepxion_port_state` | `device_id`, `device`, `port`, `state` | 1 for the port's discovery state, 0 for the others |
| `percepxion_port_attached` | `device_id`, `device`, `port` | 1 unless the port is Disconnected |
| `percepxion_managed_device_info` | plus `hostname`, `make`, `os`, `os_version`, `model` | 1 per attached device |
| `lantronix_cable_drift` | `device_id`, `device`, `port`, `kind` | 1 per open cable drift |
| `lantronix_percepxion_drift` | `device_id`, `device`, `port`, `kind` | 1 per open Percepxion drift (`state` or `device`) |
| `lantronix_slc_check_up` | `device_id`, `device` | 1 when the last direct check read the SLC, per SLC with the check on |
| `lantronix_slc_check_last_success_timestamp_seconds` | `device_id`, `device` | Time of the last direct check that read the SLC |

The names and labels are a stable contract, so dashboards and alert rules built on them keep working across releases. Port sessions and managed-device uptime, CPU, memory and onboarded time need per-unit telemetry reads, which the watch doesn't make, so they aren't served.

In the app settings, `firmware_targets` reports firmware drift: `{"SLC9016": "9.8.0.0R19", "SLC": "9.8.0.0R19"}`, keyed by model or product family. Nautobot's `METRICS_DISABLED_APPS` turns the app's metrics off.

### Monitoring package

The [`monitoring/`](monitoring/) folder runs Prometheus and Grafana, pinned official images, already set up for these metrics: a dashboard, alert rules and the scrape configuration. It needs a Linux host with Docker and Docker Compose 2.23.1 or later that can reach Nautobot. Turn `METRICS_AUTHENTICATED` on in `nautobot_config.py` and use the API token of a user made for this, with no permissions and write turned off on the token: `/metrics/` needs only a valid login. Schedule the **Percepxion change watch** first; it's what the metrics come from.

```sh
cd monitoring
cp env.example .env                  # set NAUTOBOT_HOST
mkdir -m 700 secrets
printf '%s' '<Nautobot API token>' > secrets/nautobot_token
printf '%s' '<a Grafana admin password>' > secrets/grafana_admin_password
chmod 644 secrets/*
docker compose up -d
```

Open Grafana at `http://127.0.0.1:3000` and sign in as `admin`; the **Lantronix console servers** dashboard is the home page. Your console servers show within two minutes of the first scrape. The dashboard has fleet counts, a table of console servers (connection, firmware and whether it's on target, temperature, power supplies, last contact, direct check), ports needing attention, attached devices, open cable drift and Percepxion drift, direct checks, and trends.

| Alert | Fires when |
|---|---|
| `OOBConsoleServerOffline` (critical) | A console server isn't Connected to Percepxion for 5 minutes |
| `OOBManagedDeviceLost` | A port that was Managed in the last 30 minutes no longer is |
| `OOBPortNeedsAttention` | A port stays in Error or Quarantine for 10 minutes |
| `OOBPowerSupplyFault` | A power supply doesn't report Ok for 10 minutes |
| `OOBCableDrift` | Cable drift stays open for 10 minutes |
| `OOBPercepxionDrift` | Percepxion drift opens |
| `OOBSlcCheckFailing` | A direct SLC check hasn't read its SLC for an hour |
| `OOBPercepxionLoginFailing` | The app's Percepxion login was refused in the last 30 minutes |
| `OOBMetricsStale` | The change watch's data is older than `metrics_stale_minutes` for 10 minutes |
| `OOBMetricsScrapeFailing` | Prometheus can't read `/metrics/` for 5 minutes |
| `OOBFirmwareOffTarget` (info) | A console server isn't on its `firmware_targets` version for an hour |

Each alert carries `severity` and an `oob_alert` key for routing. Prometheus evaluates them and shows them under **Alerts**; to send them anywhere, uncomment the `alerting` block in `compose.yaml` and point it at your Alertmanager. If you already run Prometheus and Grafana, take `prometheus/alerts.yml` and `grafana/dashboards/lantronix-console-servers.json` and the scrape job from `compose.yaml`; the dashboard expects a Prometheus data source with uid `lantronix-prometheus`.

Both web UIs listen on 127.0.0.1 only until you change `GRAFANA_BIND` or `PROMETHEUS_BIND`. To share Grafana, put an HTTPS proxy in front of it. Keep Prometheus on 127.0.0.1: it has no login. The token and password are read from files in `secrets/`, never from `.env` or the container settings. Grafana runs read-only with sign-up, anonymous access, usage reporting and update checks off; both containers drop every capability.

## Open console

The link opens `ssh://<address>:<SSH port>` with your SSH client, and you sign in to the console server as yourself. It appears only on the unit's numbered ports (`Port-01` and up). The app keeps the link's text and URL as shipped; its weight, group and button style are yours to change.

Console access is in three places:

- **The device you want to reach.** Any device whose console port is cabled in Nautobot to a synced console server port gets an **Open console** button on its own page, so you don't need to know which console server port it's on. The tooltip names the console server and port. With several console ports cabled, each gets a button labelled with its port name.
- **The console server port**, as the custom link described here.
- **The console server.** Its page lists the ports in use (cabled in Nautobot, or with a device attached according to Percepxion), each with its button.

A user sees a button only for a cable, console server port and console server they may view.

**Address.** The device's primary IP, or the IPv4 management address the console server reports to Percepxion.

**SSH port.** Each run reads every port's SSH port and whether SSH to the port is on from the console server's configuration in Percepxion (the Device Ports settings: **Starting SSH Port**, or `set deviceport port <n> sshport <tcp port>` for one port) into the port's **Console SSH port** custom field. When someone changes them on the console server, the link follows after the console server next uploads its configuration and the job next runs.

- A port with SSH turned off on the console server has `off` in the field and gets no link.
- A unit whose configuration Percepxion doesn't hold, or can't return, keeps the ports from the last run that read them. A port with nothing in the field uses `ssh_base_port` plus the port number, which is the factory numbering (3001 for port 1).

On the console server, direct SSH access is off by default on every port. Turn it on for the ports you want to reach, for example `set deviceport port 1-48 sshin enable` (answer `yes` to the confirmation).

### What the configuration read involves

Percepxion's port search doesn't report a port's SSH port, so the app reads it from the unit's stored configuration, one request per console server per run (`POST /v1/telemetry/config/edit`; despite the name it changes nothing, and the request that saves a configuration isn't on the app's list of allowed requests).

That response is the unit's whole settings tree. Percepxion masks its password fields, but SNMP community strings and similar detail are in it. The app reads two settings per port, the SSH port and whether SSH is on, and drops the rest before anything else sees it: nothing else is stored or logged. The account needs no extra rights for this; it can already read the configuration.

To turn the read off, set `"read_port_config": False` in the app's settings, or `PERCEPXION_READ_PORT_CONFIG=false` in the environment. Every link then uses `ssh_base_port` plus the port number.

## Console coverage gate

The **AOOB console coverage gate** job reports, for the devices you choose, which ones have a ready console path: a console cable in Nautobot to a port on a synced SLC, with that port in a ready state (Managed or Identified by default). Those states come from serial discovery, which needs SLC 9000 firmware 9.8.0.0 or later. Run it before a change, and stop the change when any device has no way back.

The `oob_coverage_gate` role in the [lantronix.oob](https://github.com/Lantronix/ansible-collection-oob) Ansible collection runs this job by name and fails the play when a device isn't covered.

The app registers the job; enable it under **Jobs** after you install or upgrade. It needs the console cables in Nautobot: each device's console port cabled to the SLC console server port that reaches it. The SSoT job doesn't create those cables.

The job is read only and reports only what the user running it may view; a cable whose SLC end the user can't see is reported as `peer_not_visible`, with no SLC details. It fails when any device in scope isn't covered, gives each one a reason (`no_console_port`, `no_console_cable`, `peer_not_visible`, `peer_not_console_server`, `slc_not_synced`, `port_name_unparsed`, `no_slc_host`, `port_state_unknown`, `port_state_not_ready` or `ssh_disabled`, meaning SSH to that console server port is turned off on the unit), and attaches the full report as `console-coverage.json` (schema `aoob.console-coverage/v1`).

## ServiceNow console paths (optional)

With nautobot-ssot's ServiceNow integration enabled (`"enable_servicenow": True` under `nautobot_ssot`, with its instance and credential settings), the app registers **Nautobot ⟹ ServiceNow (with console paths)**. It runs the stock device, interface, model and location sync, then adds a `cmdb_rel_ci` "Connects to::Connected by" relationship from each attached device to its console server, with the port number. Both CIs must already be in ServiceNow. The job never deletes records; links in ServiceNow with no Nautobot cable behind them are logged.

Set `"servicenow_console_link_parent": "console_server"` under `nautobot_ssot_lantronix` to make the console server the parent of each link instead.

## Golden Config (optional)

With Nautobot Golden Config installed, map the platform's network driver to the app's dispatcher:

```python
PLUGINS_CONFIG["nautobot_plugin_nornir"] = {
    "dispatcher_mapping": {
        "lantronix_itmgos": "nautobot_ssot_lantronix.golden_config.dispatcher.NetmikoLantronixItmgos",
    },
}
```

Backups use the console server's own configuration export and need a Netmiko release that includes the `lantronix_itmgos` driver. The dispatcher replaces the secrets it recognizes with `<secret hidden>`: prompted passwords, phrases and keys, SNMP communities, and local user password hashes. It then refuses to save the backup if anything still looks like a secret: a prompted secret that isn't masked, a value on the same line as a setting named like a secret, part of a value left behind, or key material. The error names the line and the setting, never the value. If a backup of yours is refused, open an issue with that error line so the format can be added.

## Troubleshooting

| Symptom | Check |
|---|---|
| Job isn't listed or can't run | **Jobs > Jobs**: enable **Percepxion to Nautobot** after installing or upgrading the app |
| Job stays pending | The Celery worker isn't running |
| Events URL answers 404 | Set `webhook_secrets` and `sync_user` (an existing, active user) and enable **Percepxion focused sync**. The worker log's `nautobot_ssot_lantronix.events` line names what's missing. |
| Job shows **Failed** and you need the reason | The **Sync failed** line in the job result's log, or the `nautobot_ssot_lantronix.sync` line in the worker log (`docker compose logs worker`). The job result's traceback has the full detail. |
| Job fails with a login error | `PERCEPXION_USERNAME` and `PERCEPXION_PASSWORD`. Fix them and restart Nautobot and the worker. |
| Job fails with "was redirected" | `PERCEPXION_URL` answers with a redirect. The job never follows redirects; use the final address. |
| Job is stopped partway on a large fleet | The job's time limit. Raise it on the job's edit page. |
| **Percepxion focused sync** keeps saying another Percepxion sync is running, and none is | The worker or its host restarted during a sync, and Nautobot still shows that run as started. Focused syncs go on once its time limit has passed. To go on at once, delete that job result under **Jobs > Job Results**. |
| An existing device isn't adopted | It's outside `adoption_locations`, or the job log gives another reason |
| Job fails with "Percepxion read failed" and an HTTP status | The account needs the **tenant_user** role in `PERCEPXION_ORG_ID`. Check the organization ID matches the one in Percepxion. |
| Port states stay empty or cables don't change for a console server, and the job log says Percepxion has no port telemetry for it | Telemetry is off for that device, which is how Percepxion registers a new one. In Percepxion, open the device's **Telemetry** tab and turn on its port items. |
| Device missing after a sync | The job log names each skipped device and why: ambiguous model, device type not imported, a duplicate name, or a conflict with an existing Nautobot device. Devices outside the configured organization are counted, not named. |

## Support

- Bugs and feature requests: [GitHub Issues](https://github.com/Lantronix/nautobot-app-ssot-lantronix/issues). Include the app, Nautobot and nautobot-ssot versions, and the job log.
- Questions about Percepxion or Lantronix console servers: [Lantronix Technical Support](https://www.lantronix.com/technical-support/).

## License

Apache-2.0
