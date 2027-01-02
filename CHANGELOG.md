# Changelog

Versions follow [Semantic Versioning](https://semver.org/). Add each user-visible change under **Unreleased** as it merges, under the heading that sets the next version: **Breaking** (a change users must act on) for a major, **Added** or **Removed** for a minor, **Changed**, **Fixed**, **Deprecated** or **Security** for a patch. Dependabot updates are listed at release time. Each release is a `vX.Y.Z` tag with a GitHub Release built from its section below.

## [Unreleased]

## [0.10.0] - 2027-01-02

### Added

- **Exact SLC 9000 and SLC 8000 models without model rules**: when a unit's model fits several device types, a full sync has Percepxion run `show sysconfig` on it and creates the device with its exact type in the same run. The job log now says what an ambiguous unit is waiting for. It's the only command the app can start, it changes nothing on the unit, and each unit is asked at most once a day. On by default; turn it off with the new `identify_models` setting.
- **SLC 8000 device types**: SLC 8000 units, which were skipped, now get their exact type from `show sysconfig` the way SLC 9000 units do, so the next full sync creates the connected ones. Model rules accept SLC 8000 types. Nothing on the unit says it's the TAA version: the `taa_models` setting (`PERCEPXION_TAA_MODELS`) picks those types.
- **Monitoring package** (`monitoring/`): Prometheus and Grafana in one compose file with pinned official images, a Lantronix console servers dashboard, 11 alert rules with tests, and the scrape configuration for the plugin's metrics. Set the host and a token, start it, and your console servers show within two minutes. Grafana and Prometheus listen on 127.0.0.1 by default and read the token and password from files.
- **Direct SLC check**: for SLCs with the new `lx_slc_check` device field on, the change watch reads the port list from the SLC itself and compares it with Percepxion's. A difference seen on two checks in a row is recorded in four new port custom fields (`lx_px_drift` and its Percepxion, SLC and since fields) with a note on the SLC, posts to chat, and shows in the new `lantronix_percepxion_drift`, `lantronix_slc_check_up` and `lantronix_slc_check_last_success_timestamp_seconds` metrics. Off by default. Each check sends its login only to an SLC with an SLC certificate pin (a new app model with its own permissions and change log, in the UI and REST API; the app's first database migration) at the pinned address, signs in once with the REST login from the pin's Secrets Group, signs out, and warns when that login has more rights than reading ports needs. New settings `slc_check_secrets_groups` (the only Secrets Groups a pin may use), `slc_check_networks` (required: the only networks a check contacts) and `slc_check_interval_minutes` (optional).
- **Chat**: syncs post console port changes (device attached, changed, removed) and cable drift opening or resolving to Slack or Microsoft Teams incoming webhooks, set with the new `chat_webhooks` setting; each webhook URL comes from a Nautobot Secret. Device-reported values are escaped, a run posts at most 20 messages, and a failed post is retried once and never fails the sync.
- **Metrics** on Nautobot's `/metrics/` URL: Prometheus metrics for your console servers and ports (state, attached device, health, firmware) and open cable drift, served from what the change watch last read, with stable metric names for dashboards and alert rules. The metrics that name a console server or an attached device need `METRICS_AUTHENTICATED` on in Nautobot, or the new `metrics_without_login` setting. The change watch now also makes one device search per check. New optional settings `firmware_targets` and `metrics_stale_minutes`.
- **Cable drift**: every run records, on each SLC console server port, where Nautobot's console cable and the SLC's report disagree (cabled but Disconnected, device reported but no cable, cabled to a different device), in four new port custom fields (`lx_drift` and its recorded, reported and since fields), with a note on the SLC when drift opens or resolves and how long it lasted. Works with cable management on or off.

### Changed

- The change watch reads every console server's ports with one Percepxion port search, up to 1,000 ports a request, instead of one telemetry read per console server: a few requests per check for any fleet size. Measured on a lab SLC, a moved console cable shows in port search within 20 seconds of the per-server read. The first check after upgrading is a new baseline and syncs nothing. Full syncs also read ports 1,000 a page instead of 50.

### Fixed

- An EMG 8500 with a Wi-Fi module got the APAC LTE device type, or none. Wi-Fi, dial-up and Ethernet switch modules are add-ons and no longer change the type, modules in either bay give the same type, and an EMG 7500 with Wi-Fi and LTE gets its own. An EMG 7500 that doesn't detect its built-in cellular modem got no type and now gets its cellular one. Devices created earlier keep their type: check any EMG 8500 whose type ends in 20S.
- A `show sysconfig` job that ran on several units is used for the units that finished, even while another unit in the same job hasn't.

## [0.9.1] - 2027-01-01

### Fixed

- After a sync was cut off by a host restart, **Percepxion focused sync** waited for it for good, so port changes reached Nautobot only with the next full sync. It now waits no longer than that sync's time limit: about 2 hours for a full sync and half an hour for a focused one, unless you changed it on the job's edit page.

## [0.9.0] - 2027-01-01

### Added

- `cable_no_signal_after` (or `PERCEPXION_CABLE_NO_SIGNAL_AFTER`) sets how long `manage_cables` keeps a cable after its port loses signal: `"0"`, `"never"`, or days, hours and minutes such as `"2d"`, `"4h"`, `"15m"` or `"1d 6h"`. A device that is powered off looks the same to the SLC as a cable that was pulled, so a wait keeps cables through maintenance and power cuts. The default, `"0"`, removes the cable at the next run, as before. While a cable is kept, the job log lists the port as `cabled_no_signal` and the port's new **No signal since** custom field holds the time.

### Fixed

- The job log now warns when Percepxion has no port telemetry for a console server. Telemetry is off for a newly registered device, and the run left its port states and cables unchanged without saying why.
- A port the SLC can't identify, which is normal for servers and PDUs, alternates between `Identifying` and `Unidentified` for as long as it stays cabled. Both are now stored as `Unidentified`, so it no longer fills the change log or makes the change watch sync the SLC over and over.
- A device matched on name only that moves to a free port is updated in one run instead of two, when its serial in Nautobot doesn't contradict the one it reports.

### Changed
- Dependency updates (Dependabot): networktocode/nautobot 3.3.2-py3.12 (docker) (#46), networktocode/nautobot 3.3.2-py3.12 (dev) (#45), networktocode/nautobot 3.3.0-py3.12 (docker) (#42), networktocode/nautobot 3.3.0-py3.12 (dev) (#41), actions/setup-node 7.2.0 (the) (#40).

## [0.8.0] - 2026-11-24

### Added

- **Events URL**, `POST /api/plugins/ssot-lantronix/events/`, turned on by the new `webhook_secrets` and `sync_user` settings (`PERCEPXION_WEBHOOK_SECRETS`, `PERCEPXION_SYNC_USER`). A signed Percepxion event (webhook-payload v1) for a port attach, port state or device status change syncs that console server within seconds. No Nautobot token; the HMAC signature is the authentication.
- **Percepxion focused sync** job: the SSoT sync for only the console servers that events or the change watch reported, leaving every other device, port and cable alone. Requests made while one waits to start join it. Enable it under **Jobs > Jobs**.
- **Percepxion change watch** job: schedule it to check each linked console server's port state and sync the ones whose ports changed. For sites where nothing can reach Nautobot.

## [0.7.0] - 2026-11-18

### Added

- Console cable management: with the new `manage_cables` setting on (off by default; `PERCEPXION_MANAGE_CABLES` in the environment), each sync makes the console cables on synced SLC ports match what the SLC reports, so Percepxion becomes the system of record for them. A cable is removed only when the port is Disconnected and created only on a unique serial or hostname match with one clear console port; cables ending on anything but a console port are never touched. New cables carry the tag `lantronix-discovered`, each change adds a note to the attached device, and a dry run only logs the plan. The job's **Manage console cables** input overrides the setting for one run. See **Console cables** in the README.

## [0.6.1] - 2026-11-15

### Fixed

- Golden Config backups of a console server with an NTP authentication key now succeed, with the key masked. Before, the masking guard refused the whole backup ("localserverkey has a value the masking rules don't cover"), so the key never reached a backup but the unit couldn't be backed up.

## [0.6.0] - 2026-11-15

### Added

- **Open console** on the page of the device you want to reach: any device whose console port is cabled in Nautobot to a synced console server port gets the button, without a visit to the console server port. A console server's own page now lists its ports in use, each with its button.
- The console coverage gate reports each port's own SSH port, and a device whose console server port has SSH turned off is not covered (reason `ssh_disabled`).
- The **Open console** link now uses each port's real SSH port, read from the console server's configuration in Percepxion on every run into a new **Console SSH port** custom field, so it follows a change to **Starting SSH Port** or to one port's `sshport`. A port with SSH turned off gets no link. Before, the port was always `ssh_base_port` plus the port number, which is wrong on a unit whose ports were renumbered. Units Percepxion holds no configuration for keep using the base port.
- Setting `read_port_config` (on by default; `PERCEPXION_READ_PORT_CONFIG` in the environment) turns that read off. The read returns the unit's whole configuration; the app keeps two settings per port and drops the rest. See **Open console** in the README.

### Changed
- Dependency updates (Dependabot): networktocode/nautobot 3.2.9-py3.12 (docker) (#26), networktocode/nautobot 3.2.9-py3.12 (dev) (#25), actions/setup-python 7.1.0 (the) (#21).

## [0.5.0] - 2026-11-11

### Added

- **AOOB console coverage gate** job, which reports which devices have a ready console path through a synced SLC port, with a reason for each device that doesn't, and fails when any device in scope isn't covered. Enable it under **Jobs**; the lantronix.oob `oob_coverage_gate` role runs it before a change.

## [0.4.1] - 2026-11-11

### Security
- A Golden Config backup is refused when it holds a secret in a format the masking rules don't know: a value on the same line as a setting named like a secret, part of a value left after masking, or key material. Before, only prompted secrets were checked and other formats were saved as they were.
- Each run now revokes its Percepxion refresh token and closes the connection when it has finished reading.
- The job log warns on every run when TLS certificate checking is off.
- Zero-width and other invisible characters are removed from names, labels and attached-device details read from Percepxion.
- Port details are written only to ports of Lantronix devices.

### Changed
- The Open console link appears only on the unit's numbered ports and puts brackets around an IPv6 address. A sync corrects the link's text and URL when they differ and no longer resets its weight or button style, or rewrites it on every run.

### Fixed
- A console server that reports an IPv6 management address now syncs. Before, it was skipped on every run. The address itself isn't stored, because the Open console link takes IPv4.
- Stored `show sysconfig` output that can't be read no longer stops the sync. The device type falls back to the model rules and the job log names the device.

## [0.4.0] - 2026-11-11

### Security
- The Percepxion client no longer follows HTTP redirects. A redirect from the endpoint could carry the session token, and on a 307 or 308 the login request, to another host. A redirect now fails the sync with "was redirected".
- An existing Nautobot device is now adopted only when it's in `default_location` or a location under it. Before, a device in any location or tenant could be linked and renamed on a serial or name match. Use the new `adoption_locations` setting to adopt elsewhere.
- A device-reported model can no longer put a Markdown image or link in the job log.

### Added
- Setting `adoption_locations`: the location names where existing devices may be adopted, or `["*"]` for any location.

### Changed
- The job sets a soft time limit of 2 hours and a hard limit 5 minutes later, in place of Nautobot's defaults of 5 and 10 minutes, which could stop a sync of a few hundred console servers partway through its writes.

### Fixed
- A port that Nautobot validation rejects is skipped with a warning. Before, it stopped the sync partway, with earlier devices already written.
- A refused Percepxion call after a good login is reported as a read failure, and a session that ends mid-sync logs in again once. Before, both were reported as a rejected login.
- The README no longer says every secret in a Golden Config backup is proven masked. The check covers prompted secrets; the README now says what is masked and what to review.

## [0.3.2] - 2026-11-11

### Fixed
- Syncs no longer fail with "POST /v1/telemetry/result/search returned HTTP 400" when the Percepxion account is a project administrator. Reading stored `show sysconfig` output now sends the organization ID, as the job search already did.
- A failed sync now logs its reason as a **Sync failed** line in the job log, and to the worker log under `nautobot_ssot_lantronix.sync`. Before, the reason was only in the job result's traceback. The README has a new Troubleshooting section.

## [0.3.1] - 2026-11-10

### Changed
- Published on PyPI. Install with `pip install nautobot-app-ssot-lantronix`.

## [0.3.0] - 2026-11-10

### Added
- Devices carry the running firmware Percepxion reports, in a new `lx_firmware_version` custom field.

### Fixed
- The package now requires Python 3.11 or later, matching Nautobot 3.x. It listed Python 3.10, where Nautobot 3 can't be installed.

## [0.2.0] - 2026-11-06

### Added
- A Docker quick start in `docker/` that runs Nautobot with nautobot-ssot and the app, built from this repository.
- SLC and EMG device type definitions in `docker/device-types`, with a setup script that imports them and creates the default location.

### Fixed
- The install steps now use a release archive, and the README's device type steps point to definitions in this repository.

## [0.1.1] - 2026-11-05

### Fixed
- A port whose status is Disconnected now reports nothing attached, even while the SLC still keeps the managed device record, so pulling a console cable shows up as a detach.

## [0.1.0] - 2026-10-31

### Added
- First release. Nautobot SSoT integration that syncs Lantronix console servers, console ports and attached devices from Percepxion, with ServiceNow console paths and Golden Config backups and compliance for SLC devices.

[Unreleased]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Lantronix/nautobot-app-ssot-lantronix/releases/tag/v0.1.0
