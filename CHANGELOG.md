# Changelog

All notable changes to nuc-console, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Every configuration key named here is described in [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## [2.11.0] - 2026-12-08

A VMS card: the libvirt/KVM virtual machines of a Linux host.

### Added
- **A VMS card for libvirt/KVM virtual machines** (Linux, `[features] vms`, on by default): every VM of `qemu:///system` with its state, whether it starts with the host, its CPU (percent of its own vCPUs) and its memory, read by the root collector with two read-only `virsh` commands (5 s each, after every other network section). Two alarms, both mutable with `[alerts] mute`: `vm-down` (error: a VM with autostart is shut off or crashed) and `vm-paused` (warning: paused or suspended). Without `virsh` the card says it is not installed and nothing alarms; when libvirt does not answer the card is `?`. [INSTALL.md](docs/INSTALL.md#virtual-machines-optional), [CONFIGURATION.md](docs/CONFIGURATION.md).

## [2.10.2] - 2026-12-03

A patch release: the Hosts view can read other nuc-console machines.

### Fixed
- **A peer was reported `unreachable (connect)` although it answered.** The web view closes the connection after each reply, and the peer client then touched the closed socket once more: every successful reply was thrown away. The client now stops reading when the body is complete.

## [2.10.1] - 2026-12-03

A patch release: on Windows, a port that only the tailnet can reach is no longer reported on the LAN.

### Fixed
- **Windows: rules limited to Tailscale are understood.** An allow rule bound only to this machine's own Tailscale addresses (as `Tailscale-In`), or only to the interface named `Tailscale`, made the verdict of a port unreadable, so `over-exposed` could report a port reachable over the tailnet alone as reaching the LAN. Such a port is now in the tailnet group (LAN: blocked; Tailscale: open). Any other rule that opens, or might open, the port still wins, and an address in `100.64.0.0/10` counts only if the Tailscale interface has it. A port that moves from the LAN group to the tailnet group is reported as a new exposed port and a gone one until you accept the baseline. [DESIGN.md](docs/DESIGN.md).

## [2.10.0] - 2026-11-30

An Applications page in the web view: what runs on this machine, how to reach it, and a button to open it.

### Added
- **An Applications page in the web view** (tab `7`, `/?view=apps`, `[features] apps`, on by default): the applications of this machine, what each does, how it can be reached (Tailscale, Tailscale Serve, local network, this machine only) and, where the browser that is looking can reach it, an **Open** button in a new tab; **Open (unverified)** when that is not certain, and an SSH tunnel command for loopback-only apps. Descriptions come from an optional `apps.ini` beside `config.ini` (example: `config/apps.ini.example`); other web listeners are listed as "Detected, no description". The console contacts no app, and every link is composed by the console from a validated host, port and path. While the console asks for a token, no button leads to the host name you came in by (the browser would send the app the console's cookie; [SECURITY.md](SECURITY.md#the-applications-page)). The collector's `net.json` keeps `terminate_tls` for a TLS-terminated Serve TCP forward. The page is not refreshed in place, is not in the data API, and peer tokens cannot read it. [WEB.md](docs/WEB.md#applications), [CONFIGURATION.md](docs/CONFIGURATION.md#appsini--the-applications-page).

## [2.9.0] - 2026-10-28

An opt-in Execute button for five ATTENTION problems, through a polkit rule instead of a new root process. Nothing changes unless `[web] fix_actions = yes` and a `[web] token_file` are set.

### Added
- **An Execute button for five ATTENTION problems** (`collector-net`, `collector-boot`, `stale-containers`, `stale-net`, `fleet-poller-down`), off by default: `[web] fix_actions = yes` in `config.ini` (a lock: the settings page cannot change it). The web account runs `systemctl restart nuc-console-collector` or `systemctl start nuc-console-peers` itself, and a polkit rule (`systemd/50-nuc-console-fix.rules`, installed by `install.sh` only while the key is `yes` and removed otherwise) lets it do exactly that and nothing else; no new root process. `POST /fix/run` takes one field, the problem id, behind the token and CSRF checks; the problem must be active, and the same unit is run at most once a minute. The data API's ATTENTION items gain `run` (`{"label", "id"}` or `null`) and `problems.fix_note`. Linux installations only, and only with a `[web] token_file`; a peer token never sees `run`. [WEB.md](docs/WEB.md#the-execute-button), [INSTALL.md](docs/INSTALL.md#the-execute-button-optional), [SECURITY.md](SECURITY.md#the-execute-button). The overview and the script-free page draw it as a two-step control with no script of its own (an Execute disclosure, then a form whose button says `Confirm: <label>`; 44 px targets, hidden in the compact and wall densities) and one status line at the top of the ATTENTION card for the last result; a remote host's view never draws it.

## [2.8.3] - 2026-10-28

A patch release: the console starts even when the display driver is stuck.

### Fixed
- **Restarting the console no longer waits for a wedged display.** On a machine whose graphics driver had stopped answering (the kernel log shows `i915 ... flip_done timed out`), `nuc-console.service` stayed in "activating" for 85 seconds, 5 short of systemd's 90 s start timeout, while `ttyprep.py` waited for `setfont` on the tty: a child stuck in a driver call survives the kill, and the wait after the kill lasted as long as the driver did. `ttyprep.py` now has one deadline of 15 seconds for all its steps, gives up on a step that does not come back, skips the steps after it (a tty that did not answer once will not answer again) and does not touch the framebuffer then; the journal says which step it gave up on. The driver itself is a kernel matter: a stuck display usually needs a reboot.

## [2.8.2] - 2026-10-27

A finding's fix reads as steps: what each one does, and the exact command to copy.

### Changed
- **A Health finding's fix is split into steps, each with what it does and the exact command** (console, web and `/api/v1` `steps`). The one-line `fix` stays, built from the steps. A command with a `<placeholder>` is marked `template`: the name is never put into it. The web draws the steps as an ordered list, each command in its own block with a **Copy** button (it copies with the clipboard API, or the selection where the page is not a secure context, e.g. plain http on a LAN), and the ATTENTION list's "accept if known" command has the same button.

## [2.8.1] - 2026-10-25

A patch release: the AI service no longer restarts for ever when its port is taken.

### Fixed
- **`sudo nuc-console-ai serve --install-service` checks the port first.** After stopping the service's own instance, it looks for anything listening on the port and, if something does, says so before installing anything: usually the model server the web view started by itself, freed with the AI page's Stop button or with `[ai] autostart = no` and a restart of the web view. Before, the service was installed, failed at once with "address already in use" and was restarted every 10 seconds (hundreds of times a day, each a `Service failed` entry in the alarms).
- **The service's systemd unit gives up after ten failures in a row** (`StartLimitIntervalSec=600`, `StartLimitBurst=10`) and stays failed, in the open, instead of looping. A unit installed by 2.8.0 picks this up with `sudo nuc-console-ai serve --install-service` again.
- docs/AI.md says that `[ai] autostart = no` goes with running the model server as a service.

## [2.8.0] - 2026-10-25

One console can now watch other nuc-console machines. Nothing changes until `[hosts]` lists a peer: a host identity, per-watcher peer tokens, a poller that runs as a service on every OS, a Hosts tab in the web view and a Hosts screen on the console (key `6`) that shows a peer's full read-only views, and alarms for a peer that is down, insecure or replaced. Also opt-in posture alarms (Secure Boot, RDP without NLA, SMB1; FileVault, SIP, Gatekeeper) and a fix for the connection reset a refused form could cause on Windows.

### Fixed
- **A refused form no longer resets the connection**: a `POST` answered with an error before its body was read (`403`, `413`, `415`, `421`...) now swallows and drops at most 64 KB of the body (0.25 s at most, and not at all when nothing follows the headers) before closing, so the client reads the refusal instead of a TCP reset (seen as intermittent `ConnectionResetError` on Windows). The body is still never read into memory.

### Added
- **Fleet poller on installed macOS and Windows hosts; the desktop app has it too.** macOS: the LaunchDaemon `com.nuc-console.peers` (`launchd/com.nuc-console.peers.plist`) runs `peers.py serve` as its own hidden account `_nuc-console-peers` (tokens `0600` in a `0750 root:_nuc-console-peers` folder, state `0750`, cache `0755`; `KeepAlive` on failure, `ThrottleInterval` 30); Windows: the scheduled task `\nuc-console\peers` (NETWORK SERVICE, the notifier's settings, `pythonw -E -B peers.py serve --log ...\peers.log`) with `icacls` ACLs that keep the token folder to SYSTEM, Administrators and the poller. Both installers enable it only when `peers.py --needed` says `[hosts]` has a peer (0 start with the new code, 1 off and say so, else leave as it is), so `nuc-console-update` restarts it and an install without peers changes nothing visible; uninstalling removes the job and keeps the tokens. **macOS cache moved to `/var/lib/nuc-console-peers-cache`** (`/var/run` is root's and emptied at boot, so an unprivileged poller could not make its folder there); nothing had written to the old path yet. The desktop app starts the core through `run.sh`/`run.ps1`, which already start the poller (no Rust change); portable and desktop are observers only (they ignore `[web]`, so they cannot be polled). New CI steps check the folders and ACLs and run each installer a second time with a peer. See docs/INSTALL.md, "Fleet poller", and SECURITY.md.
- **The console's Hosts screen** (key `6`, only while `[hosts]` has a peer and `[features] fleet` is on; otherwise the key does nothing and is not in the help): the list of this machine (`this host`, named by `[host] name`) and the peers worst first, with the web page's own states, counts, age, version and token scope; `Enter` opens the peer's **own screens**, drawn read-only from the poller's cache: `1` overview, `2` map, `3` CPU, `4` health, `e` events (the ones its cached documents hold; the footer says why another is not available, e.g. its token has scope summary), `Tab` for the next, `↑↓ PgUp PgDn Home End` to scroll, `Esc` back. The first line of a remote screen is always `⇄ name (remote 12s)` in reverse magenta, followed by the stale / unreachable / untrusted / identity-changed / insecure banners; nothing of this machine is drawn under it. The renderer opens no socket and starts no thread: it reads the cache with the hardened readers, decodes a document once per change. The list and the remote screens are never part of the rotation, and after **`[console] remote_idle_seconds`** (default 60, `0` = never) without a key they return to the local screen they came from, exactly as left. `render.py --once --view hosts` and `--once --host NAME [--view ...]` draw them once; `--demo` makes peers when `[hosts]` is set and no poller wrote a cache. A local error is marked `! local problems` in the footer of the list and of a remote screen (fixed words, no names), so a display on another host never hides that this machine has a problem; a failure inside a key of these screens goes back to the local screen with the footer note `hosts view failed`. See "The Hosts screen" in docs/DESIGN.md.
- **Alarms about the peers** (only with `[hosts]`): `peer-down` (error; a peer with `alert=yes` that has not answered for 3 polls in a row and 60 seconds, counted by the poller's own clock; can be muted), `fleet-poller-down` (warning; peers are watched but the poller is not running, so `peer-down` is not raised; can be muted), `peer-insecure` (warning; a token sent in the clear to an `insecure=yes` peer; not mutable) and `peer-identity` (error; the `host_id` behind a peer changed; not mutable). All can be accepted with a reason; accepting `peer-down` is tied to every name, so a second host going down later is a new alarm. They are shown on the console and the web and sent to Telegram, built from the poller's cache by the unprivileged side and the notifier; the root collector does not read it, so they are not recorded in Events. The cache entries now carry `fails`, the failed polls in a row, and the poller rewrites `fleet.json` at least every 15 s as a heartbeat, so a poller whose peers are all down is not mistaken for a stopped one. These alarms never appear in `--demo`. `[hosts] alert=yes` is documented ([CONFIGURATION.md](docs/CONFIGURATION.md#alarms-about-the-peers)).
- **A remote host's screens can be drawn by the console** (foundation only: no Hosts screen, no key, no service, nothing changes without `[hosts]`). `src/remotedoc.py` reads the view documents of a peer (overview, cpu, health, map, events) back into the console's own components with an allowlist of 45 classes and fields, strict types and ranges, caps (2 MiB, 20 000 nodes, 1.5 M characters, 32 levels), text without escape sequences, bidi or wide characters, no link ever read, an `incompatible` document for a newer API and a visible `unsupported` line for anything else. `render.remote_view` draws it with the code of the local screens (a remote overview is the scrolling layout of the local one), `render.remote_header` is the always-visible `⇄ name (remote 12s)` line and `render.remote_banner` the stale / unreachable / untrusted / identity-changed / insecure lines. `webapi.data(x, console=True)` is a lossless console flavour used by the tests (the golden equality of all five views, three OS, three sizes); the API's documents are unchanged. See "Remote documents" in docs/DESIGN.md (what the web API's flavour cannot carry) and SECURITY.md.
- **Hosts tab in the web view** (`[features] fleet`, on by default; it appears only while `[hosts]` has entries, otherwise nothing changes): a sixth tab `6 Hosts`, the page `/?view=hosts` (one card per peer, worst first: the state as a symbol and a word, name, version, `err`/`warn` counts, the age of the data, the connection, the worst titles, **Open on NAME**; banners for a 2.5.x peer read with a full-access token, a clock more than 60 s off, a changed identity, plain http, a poller that is not running and two machines with one name), `host=<id>` for one in detail, and `GET /api/v1/hosts` (viewer token only; a peer token is `403`). **Open on NAME** is a navigation: `/?view=hosts&go=<id>` answers `302` to the address configured for that peer (the id is checked against `[hosts]`, any other is `404`; no URL comes from the request); the web view reads only the poller's cache folder and opens no connection, and CSP, CORS and cookies are unchanged. The host name in the top bar links to the page; the settings page lists the peers read-only. Mobile first (one column to about 480 px, controls at least 44 px high). See [docs/WEB.md](docs/WEB.md#hosts) and [SECURITY.md](SECURITY.md#the-hosts-page).
- **Fleet poller as a service** (Linux, and in a portable run): `peers.py serve` polls the peers of `[hosts]` in the background and keeps the cache fresh. `systemd/nuc-console-peers.service` runs it as its own account `nuc-console-peers` (created by the installer; `RestrictAddressFamilies=AF_INET AF_INET6`, `ProtectSystem=strict`, empty capability set, cache `/run/nuc-console-peers`, state `/var/lib/nuc-console-peers`, tokens `/etc/nuc-console/peers/NAME.token` 0600 owned by that account); it is enabled and started by `install.sh` / `nuc-console-update` only when `[hosts]` has a peer (otherwise installed and off), rereads `config.ini` when it changes (or on reload), and uninstalling removes the unit. `./run.sh` and `run.cmd` start it as a child only with a peer in `[hosts]`. The cache keeps each peer's documents in `NAME.views.json`, apart from `NAME.json` (summary and a small index), so a page's frequent read stays cheap (`peers.read_cache(views=False)`, `peers.read_views`); the poller holds no documents in memory. `peers.py --needed` answers 0 (a peer), 1 (none) or 2 (unknown): on 2 the installer leaves the service as it is and the launchers say so; an unreadable `config.ini` never empties the cache of a running poller. Use `sudo -u nuc-console-peers nuc-console-fleet test NAME`. macOS and Windows installed hosts do not have it as a service yet. See docs/INSTALL.md, "Fleet poller".
- **Opt-in posture alarms** (`[posture] enabled = no` by default, `checks =` empty = every check of the OS): one warning, `posture`, naming what is off. Windows: `secure-boot`, `rdp-nla` (RDP on without Network Level Authentication), `smb1`, read from the registry (no PowerShell). macOS: `filevault`, `sip`, `gatekeeper`, from Apple's `fdesetup`, `csrutil` and `spctl`. Linux: none yet. A check that cannot be read is unknown, never ok and never an alarm. It cannot be muted; accepting it is tied to the full list of failing checks. BitLocker is not checked (it cannot be read without PowerShell or localised text). Root-config only, applies after a collector restart. See [docs/CONFIGURATION.md](docs/CONFIGURATION.md#posture--security-posture-alarms-opt-in-off-by-default).
- **Fleet client** (first step of watching other nuc-console machines; no service and no screen yet): `[hosts]` in `config.ini` (`name = URL [token=PATH] [pin=sha256:HEX] [scope=summary|views|full] [alert=yes] [insecure=yes]`, spaces as separators, at most 16, never from the settings page), `src/peers.py` (one `GET` per peer: strict URL and address policy with the cloud metadata address and DNS rebinding closed, https with the system CAs or a certificate pin, plain http only to Tailscale ranges unless `insecure=yes`, no redirect, no proxy, 5 s and 256 KB limits, whitelisted and cleaned fields, `host_id` remembered, clock skew from `Date`) and the cache it writes (docs/WEB.md, "Fleet cache"; read it back with `peers.read_cache`). `nuc-console-fleet list | test NAME | once | forget NAME` (and `.cmd` on Windows) to try it; the `host_id` it remembers lives in its own persistent state folder. SECURITY.md, "The peer client", lists the rules.
- **Peer tokens** (`[web] peer_tokens_file`, empty by default = off): the server side of watching one host from another. A `label scope token` line per watching host (scope `summary` or `views`, 0600 file read as `token_file`, read again when it changes: delete a line to revoke it). A peer token is accepted only as `Authorization: Bearer`, only for `GET`/`HEAD` and only on `/api/v1`, `/api/v1/summary` (scope `summary`) and, with `views`, `overview`, `cpu`, `health`, `map`, `events`; anything else (pages, `ai`, `telegram`, `stream`, `/metrics`, `POST`) is `403` with no CSRF token and no cookie. The settings page lists each label and when it was last used. The viewer token is unchanged and is still not read-only. See [docs/WEB.md](docs/WEB.md#peer-tokens) and [SECURITY.md](SECURITY.md#peer-tokens).
- **Host identity (first step of the multi-host work; nothing changes without it)**: the collector makes a `host_id` once (`/var/lib/nuc-console/host_id`, 16 hex digits, world-readable, not a secret) and `GET /api/v1/summary` carries `host_id`, `version`, `os`, `counts` (`err`, `warn`, `unknown`) and `worst` (up to three catalog titles, never a problem text); `api` stays 1, an older server just lacks them. New optional `[host] name` labels this machine in the headers, Telegram and the summary (default: the host name; set in `config.ini` only, never from the settings page). `nuc-console-config migrate` keeps `[host]` and `[hosts]`. Restart the collector to create the id.

## [2.7.0] - 2026-10-25

The AI comes back by itself after a restart, and the first Windows and macOS checks. **The AI's model server is started again when the web service restarts** (`[ai] autostart = yes`), with an `ai-down` alarm when the AI is on and nothing answers; Windows gains `reboot-required` from the registry, a commit-charge `memory-pressure` and the disk, display and BugCheck event ids, all without a new PowerShell script; macOS gains kernel panics in the history, `memory-pressure` and `updates-pending` from the Software Update plist. A minor version: `config.ini` is kept and nothing needs doing after the update except what 2.6.0 already asked (`sudo nuc-console-accept` once). The Windows and macOS facts (registry paths, event ids, plist keys, panic file names) come from the vendors' documentation and have not yet been run on a real Windows or Mac: a wrong name shows "unknown", never a false green. Still Python 3.8+, standard library only.

### Added
- **macOS checks, first batch** (no new helper, no `log show`, no `smartctl`): kernel panics (`.panic` files and `Kernel*`/`panic*` `.ips` reports, `bug_type` 210, in the DiagnosticReports folders) are recorded in the event history as `unexpected_shutdown` / `kernel panic` (date only; the 4 KB head is read and nothing of the report is kept); `memory-pressure` follows macOS's own level (`kern.memorystatus_vm_pressure_level`: warning 2, critical 4 as a warning and an error); `updates-pending` reads `/Library/Preferences/com.apple.SoftwareUpdate.plist` (no network) and says when the update check has not run for over 14 days. The plist key names are from memory of macOS and still to be confirmed on a Mac.
- **Windows, no PowerShell needed**: `reboot-required` now works on Windows (registry: Windows Update `RebootRequired`, servicing `RebootPending`, non-empty `PendingFileRenameOperations`; the alarm names the signal), and `memory-pressure` is raised from the commit charge (`GetPerformanceInfo`) at or above the new `[thresholds] commit_pressure_pct` (default 90). The event history also recognises the display driver reset (`Display` 4101), disk and NTFS errors (`disk` 7/11/51/153, `Ntfs` 55/140), an unexpected shutdown (`EventLog` 6008) and a blue screen (`BugCheck` 1001), by source and number only. Both alarms can be muted. See docs/CONFIGURATION.md.
- **The AI's model server comes back after a restart.** It is a child of the web view, so every restart (an update, a reboot) ended it while `web.json` still said the AI was on: the page showed `ON` above `NOT RUNNING` and nothing noticed. Now the web view (service, desktop app, portable run; never the console) starts it again about 5 s after it starts, when the AI is on with a model chosen, with the page's own checks and never a second server if one answers; one attempt and one retry after 60 s, none after you turned the AI off in this run. New key `[ai] autostart` (default `yes`; applies at the next start). The page says `AI is on but the model server is not running` once instead of two contradictory badges.
- `ai-down` (warning, can be muted with `[alerts] mute`): the AI is on and nothing has answered at its endpoint for more than 2 minutes. The web view writes `ai-status.json` (in the AI folder) every 30 s; the unprivileged side reads it as untrusted data and never probes on a frame. `ai-down` is shown on the console and the web; it is not recorded in Events and not sent to Telegram (root does not trust a file the web account wrote). Its text follows the cause: server or model not installed, model refused, start failed, or just not running. See [docs/AI.md](docs/AI.md#after-a-restart).

## [2.6.0] - 2026-10-25

More things the monitor notices, and a way to read what happened. New ATTENTION alarms from the kernel log, the container restart policies, host hygiene (backups, pending updates, reboot, clock, inodes), expected services, the sshd settings, TLS certificate expiry and disk health; a wider integrity baseline (accounts, SSH keys, cron, enabled units); an **Events** timeline on the console and the web; `/metrics` for Prometheus; and a console that wakes itself when a new problem appears. A minor version: `config.ini` is kept and nothing breaks, but **after updating** do this once on an installation: `sudo nuc-console-accept` (it records the new baseline sections: look at the accounts, SSH keys, cron and units it lists first, because accepting blesses them as they are), `sudo apt install smartmontools` if you want disk health, and expect the collector unit to change (`ProtectHome=read-only`, see below; the installer reloads systemd itself). The collector must be restarted for the Events timeline to start recording (the update does it). Still Python 3.8+, standard library only.

### Added
- **EVENTS timeline**: what happened on the machine and when, newest first, from the history the collector keeps. On the console press `e` on the dashboard (`h` `d` `w` the last hour, 24 hours, 7 days; `f` one kind at a time; `Enter` the details); on the web, the **events** link in the bottom bar (`?view=events&age=&kind=`, also in the live app), with **download CSV** / **download JSON** (`&format=csv|json`; a CSV cell that starts with `=`, `+`, `-` or `@` is quoted so a spreadsheet never runs it) and a phone layout that stacks each event. The data API has `/api/v1/events?limit=&since=&age=&kind=` (at most 500 events; every parameter strictly checked, a bad one is a `400`). With `[features] health = no`, or before there is any history, the screen and the page say so instead of showing an empty list. See [docs/HEALTH.md](docs/HEALTH.md#events-the-timeline).
- The collector records when an alarm of the ATTENTION list opens or clears, as events of kind `problem` (the alarm's id and severity only, never its text; the same alarm flapping inside a minute is one event). Needs `sudo systemctl restart nuc-console-collector` after the update to start recording.
- The baseline (`sudo nuc-console-accept`) also covers, on Linux, the accounts that can log in or use sudo (with uid, shell and admin groups: a uid change, a new shell or joining sudo is named), the SSH `authorized_keys` of every account in `/etc/passwd`, the cron files (`/etc/crontab`, `anacrontab`, `cron.d`, `cron.hourly/daily/weekly/monthly`, both user spools) and the units enabled by hand (unit files, drop-ins, and the target path of a link): `users-changed`, `keys-changed` (errors), `cron-changed`, `units-changed` (warnings). They are read as root by the collector as names, counts and hashes only, and are cleared only by accepting the baseline. An existing baseline (ports only) raises no alarm after the update: a quiet warning, `baseline-incomplete`, says to run `sudo nuc-console-accept`.
- The collector unit now has `ProtectHome=read-only` (it was `yes`): the keys baseline must read each `~/.ssh/authorized_keys`, which `yes` hides even from root; homes stay unwritable. The installer replaces the unit and runs `systemctl daemon-reload` before it restarts the collector, so `sudo nuc-console-update` (or `./install.sh`) is all it takes. If no home can be read the `keys` section is reported as an error instead of being stored empty.
- A file the baseline cannot read safely (a link where `authorized_keys` should be, a link or non-folder in place of `~` or `~/.ssh`, another owner, not a regular file, over 4 MiB, unreadable) is recorded as a marker (`symlink`, `symlink-dir`, `foreign-owner`, `oversize:<bytes>`...) instead of being skipped, so any change against the baseline alarms. A list over 5000 entries records the overflow count under a reserved key (`::truncated`, which no account, unit or cron label can have), so the overflow is itself a change; a section the collector wrote in an unexpected shape raises its `*-changed` alarm ("could not be read this time") instead of being skipped. Files are read with a hard size bound even if their owner grows them while they are read.
- Disk health: the collector reads SMART (`smartctl -j`, else `nvme smart-log`) of each physical disk at most every 30 minutes and raises `disk-smart-failed`, `disk-wear` (warning from 80 %, error from 95 %) and `disk-media-errors`; the DISKS card shows one short health and wear line per device. Nothing is shown when neither tool is installed.
- `[services] must_run = docker, ssh, ...`: systemd units that must be active. A stopped, never started or missing one is the ATTENTION error `service-down` (`failed-units` only sees units that failed). Linux; off until you list units.
- sshd audit: the collector reads `sshd -T` and raises `ssh-root-login`, `ssh-password-auth` (an error when port 22 is reachable from the Internet or beyond `[expose]`) and `ssh-empty-passwords`. Security alarms: they cannot be muted, but can be accepted with a reason.
- `[tls] watch = name = host:port | /path/cert.pem` and `warn_days`: the end date of the certificates you list (private, loopback or Tailscale addresses and files only; no verification, nothing but the name and the date is kept) raises `cert-expiring`, `cert-expired` and `cert-unreadable`. `watch-config` says when an entry or unit name was skipped.
- Host hygiene alarms from the collector's boot data: `reboot-required` (`/run/reboot-required`, or a newer kernel installed than the running one), `updates-pending` (security upgrades, from `apt-get -s dist-upgrade` at most once an hour; counts only), `clock-unsynced` (`timedatectl`) and `disk-inodes` (90 % warning, 97 % error, on the DISKS card's filesystems). `reboot-required` and `disk-inodes` can be muted; `updates-pending` and `clock-unsynced` cannot.
- `[backups]` in `config.ini` (`name = /absolute/path-or-glob[, max_age_days]`, none by default): `backup-stale` when the newest match is older than allowed (default 2 days) and `backup-missing` when nothing matches. Only the newest match's date and size are read. The settings page does not edit it. The shipped `config.ini` carries it commented out. See docs/CONFIGURATION.md.
- Two alarms for containers that do not come back after a reboot, both mutable. `container-no-restart`: a running container whose restart policy is `no` will stay down after a reboot or a Docker restart (up to three names and the count; `[containers] restart_ignore = name, *-glob-*` skips the ones that are meant to). `containers-not-back`: in the first 20 minutes after a boot, containers that were running with a restart policy before it and are not running now. The collector remembers their names only, in `running.json` in its state folder.
- Kernel-log checks (Linux, shown in ATTENTION on the console and the web, from the BOOT card's section of the root collector, one bounded `journalctl -k` read of this boot): `display-stuck` (the graphics driver, i915/xe/amdgpu/nouveau/nvidia, timing out: `flip_done`, `vblank wait`, `pipe_off wait`, GPU hang; clears 30 min after the last line), `disk-io-errors` (nvme/ata/block/EXT4/XFS/BTRFS errors, last 24 h), `memory-errors` (EDAC/MCE/hardware errors, last 24 h), `nic-resets` (adapter reset or link down, only from 3 in 24 h) and `oom-killed` (the kernel killed a process for memory this boot; the process name only). The disk and memory ones cannot be muted or accepted. The same disk and memory lines now also feed the HEALTH screen's "hardware errors".
- `memory-pressure`: the kernel's memory pressure (PSI, `some avg60`) above `[thresholds] memory_pressure_pct` (default 10). No PSI (old kernel, macOS, Windows) is no problem.
- `[alerts] mute` takes `display-stuck`, `oom-killed`, `memory-pressure` and `nic-resets`.
- `[console] wake_on_problem` (default `yes`): a new or worse problem wakes a console screen blanked by `blank_minutes`, once per 30 s at most. `no` keeps the old behaviour (only a key wakes it).
- `GET /metrics` in the web view: the overview's figures as Prometheus text (`nuc_console_*`), under the very access rules of `/api/v1/*`. `[web] metrics = no` makes it a 404. See docs/WEB.md, "Metrics".

## [2.5.2] - 2026-10-23

A patch release: one flaky-test race fixed in the model setup, a count added to the web API, and two guides corrected. Nothing needs doing after the update except `sudo systemctl restart nuc-console` (the update does it).

### Fixed
- Adding a model: a model server that died while it loaded the model could be reported as "stopped answering" instead of with its exit status and last words, when the closed connection was noticed before the exit (a slow machine). The job now waits a few seconds for the exit when the connection broke.

### Changed
- The web API's `problems` also says how many alarms `[alerts] mute` silenced (`muted`) and which (`muted_known`).
- The install and configuration guides describe the full-screen window as the wall display it is (one screen, lists cut, scrolling), not as pages taking turns.

## [2.5.1] - 2026-10-16

A fix for the console blanking added in 2.4.0. A monitor put to sleep by `[console] blank_minutes` could stay black with no way to wake it from the service: setting `blank_minutes = 0` did not take the timer back, and the framebuffer stayed in power-down. A patch version: nothing needs doing after the update except `sudo systemctl restart nuc-console` (the update does it).

### Fixed
- `[console] blank_minutes = 0` after a number now takes the blanking back: the timer set by an earlier start stayed in the kernel until a reboot, so a monitor could stay black with no keyboard to wake it. The start that applies or clears blanking also wakes a screen that is already black, including a framebuffer left in power-down (`/sys/class/graphics/fbN/blank` back to 0).

## [2.5.0] - 2026-10-16

A lighter, easier-to-run configuration. A shorter shipped `config.ini` and `sudo nuc-console-config migrate` for the long one you already have; `[ui] kpis = none`
and `[alerts] mute` to switch more things off; an opt-in way to change presentation settings from the settings page of an installation; and a setup guide for new
users in the web view and the desktop app. **The classic web pages and `[ui] web = classic` are gone**: you get the shell, and a `config.ini` that still names
the key only logs one line. A minor version: `config.ini` is kept, nothing needs doing after the update, and the installed updater still needs `gh` logged in
(or `--allow-unattested`) as in 2.4.0. Still Python 3.8+, standard library only.

### Added
- **A setup guide for new users** (issue #56): `/setup?step=N` in the web view and the desktop app only (the text console has none), five short steps (what you see and how to read a state; the screens and
  their keys; what is on and off and what each piece costs or sends away; setting it up; where things live), each its own URL, no script needed, skippable at any step and
  repeatable from the settings page and the footer. Step 4 writes only through the settings page's own guarded actions (an installation without the overlay gets the lines for
  `config.ini` instead of a form). Until it is finished or skipped (the marker `setup.json`) the shell shows a dismissible banner. See [docs/WIZARD.md](docs/WIZARD.md).
- **The settings page of an installation can change settings**, without making `config.ini` writable and without any privileged helper: what it changes is kept in
  `settings.ini` in the AI folder (`/var/lib/nuc-console/ai`, the folder the web view's account already owns; the same on macOS and Windows) and laid over `config.ini`
  for the screens, the web view and the collector. Only presentation keys can be changed that way: the `[features]` switches (to **off** only: `config.ini` alone switches
  on), `[dashboard]`, `[ui]`, `[display] zoom`. `[web]`, `[telegram]`, `[ai]`, `[expose]`, `[webapps]`, `[console]` and every lock stay in `config.ini`, and the new key
  `[web] settings_actions` (default `no`: opt-in, and a value that is not yes/no counts as `no`) turns it on, **only together with `[web] token_file`**; switching `exposure`, `firewall`, `fail2ban`, `databases` or `tailscale` off from the page raises the ATTENTION problem `feature-hidden`, which cannot be accepted. Each value set from the page is marked, with a **Reset to config.ini** button; `rm` of the file resets all.
  See [docs/WEB.md](docs/WEB.md#an-installations-settings-overlay), [docs/CONFIGURATION.md](docs/CONFIGURATION.md) and [SECURITY.md](SECURITY.md#the-installations-settings-overlay).

- `sudo nuc-console-config migrate [--dry-run] [--yes]` ([#55](https://github.com/give-jd/nuc-console-oss/issues/55)) brings an installed, old-layout `config.ini` to the shipped one without losing a setting:
  values you changed and your `[ui]`, `[webapps]` and `[expose]` lines are kept, unknown keys stay under a `# legacy:` line, the configuration in force is checked to be the same before
  the file is replaced, and the old file is kept as `config.ini.bak-YYYYMMDD-HHMMSS`. `nuc-console-update` prints one line when your file is in the old layout; it never migrates by itself.
  See [Upgrading config.ini](docs/CONFIGURATION.md#upgrading-configini).

- `[ui] kpis = none` shows no KPI row, on the console and on the web, and the space goes to the cards (as `hidden = none` hides nothing).
- `[alerts] mute = id, id, ...` silences operational ATTENTION alarms from a closed list (`journal-errors`, `thermal`, `throttling`, `container-exited`,
  `unhealthy-container`, `collector-boot`: `nuc_config.MUTABLE_ALERTS`). A muted alarm leaves the list, the Problems figure and Telegram, ATTENTION
  counts it as `N muted`, `nuc-console-problems` lists it under `muted`, and the collectors still produce its data. Security alarms can never be muted: a security or
  unknown name is ignored, logged and raised as `mute-ignored`. It is not `nuc-console-accept` (a root command with a reason, kept in `accepted.json`); both are on the settings page.

### Changed
- The shipped `config/config.ini` is about 40% shorter (110 lines instead of 185): one line per key and the values it takes. The explanation of each key stays in
  [docs/CONFIGURATION.md](docs/CONFIGURATION.md) and on the settings page. An installed machine keeps its own `config.ini` untouched; `diff /etc/nuc-console/config.ini{,.dist}` shows the new reference.

### Removed
- The classic web pages (the console's text turned into HTML), announced as kept for one release, and the two switches that chose them: `[ui] web = classic` and `?app=0`.
  The shell (cards, key figures, the five screens) is the only web interface. A `config.ini` that still has `web = classic` or `web = app` under `[ui]` loads as before:
  you see the shell, the key is ignored and one line is written on stderr (`[ui] web is gone: the app shell is the only web interface`); there is nothing else to do, and
  `nuc-console-config migrate` keeps the line under a `# legacy:` marker (delete it when you like). `?app=0`, `?app=1` and the layout parameters of the classic pages
  (`cols=`, `rows=`, `fit=`, `full=`) in an old link are ignored, and `[web] columns` / `rows`, which only sized the classic pages' grid, now do nothing. The setting is no longer
  in the settings page's `[ui]` form or in the shipped `config/config.ini`; the full-screen window and `--open` open the shell (`/?ui=1.dw&kiosk=1`, `/`).

## [2.4.0] - 2026-10-09

The result of a security review of 2.3.0, and a console that stays on one screen when it fits. **An installed `nuc-console-update` now stops when it cannot
verify the release's provenance** (no `gh`, or `gh` not logged in): install `gh` and run `gh auth login`, or verify the archive by hand and run it again with
`--allow-unattested`; a portable folder is unchanged. A portable run and the desktop app ask for a token on their loopback view. The console font and the
screen blanking can be set from `config.ini` (off by default). A minor version: nothing is removed, `config.ini` is kept, and apart from that updater
behaviour nothing needs doing after the update. Still Python 3.8+, standard library only.

### Security

- **The page that carries the token (`open.html` of `run.sh`, `open-app.html` of the desktop app) is made anew every time**, not truncated: a file left there earlier
  with loose permissions would have kept them. On Windows the app narrows its page to the user with `icacls`, as `run.ps1` does, and removes it if that fails.
- **The `nuc_token` and `nuc_ui` cookies carry `Secure` when the browser came over HTTPS** (`X-Forwarded-Proto: https`, as `tailscale serve` sends), never over plain
  http, where a browser would drop them.
- **An installed `nuc-console-update` no longer goes on without a verified provenance.** The archive and `SHA256SUMS` come from the same release, so
  the hash proves nothing about who built it; without `gh` (or logged out) the update used to go on and run the new installer as root. It now stops with
  how to proceed: install `gh` and `gh auth login`, or verify the archive by hand and run again with `--allow-unattested` (`-AllowUnattested` on Windows),
  which warns. A failed verification still always stops; a portable folder is unchanged (it says the provenance was not checked).
- The updater checks, once the archive is unpacked, where every symbolic link really leads (`realpath`), and refuses writing through a link, also on
  Pythons without the tar `data` filter.
- **A named pipe left in the Telegram inbox no longer stalls the notifier.**
- **An archive of the AI engine can no longer write outside its folder through a chain of links.**
- **Every action of every workflow is pinned by commit** (`tests.yml` and `ai-pins.yml` were on `@v4`/`@v5` tags), and a test now checks all five.
- **The collector unit is hardened further**: `LockPersonality`, `RestrictRealtime`, `RestrictSUIDSGID`, `ProtectKernelModules`, `ProtectClock`,
  `ProtectHostname`, `SystemCallArchitectures=native`. Not added, because they would break what only root can do: a capability list, `ProtectKernelTunables`,
  `ProtectControlGroups`, `RestrictNamespaces` (`nsenter` into the containers), `ProtectSystem=strict`, `MemoryDenyWriteExecute`.
- **A portable run and the desktop app now ask for a token on 127.0.0.1.** The loopback view had none, so any other account of the machine could read the
  CSRF token from the page and post it to the AI and Telegram forms and, in these two modes, to the settings forms that write the user's `config.ini`. Each data
  folder now has its own: `data/web.token` (`secrets.token_urlsafe`, 0600; Windows: an ACL for the user), made at the first start, kept between starts, new if
  you delete it, never in `config.ini`, a log or a page. `run.sh`, `run.cmd` and the app read it and open the dashboard through a 0600 page (`data/open.html`,
  `open-app.html`) instead of putting it on a command line. `[web] token_file` now also applies to an installation's `--local` view when `[web] enabled = no`.
  **An installation on macOS or Windows without `token_file` still has none**: the browser is opened by the logged-in user, so a token it can read every other
  local user could read; this and what to set instead are in [SECURITY.md](SECURITY.md) and [docs/WEB.md](docs/WEB.md#the-loopback-view-and-the-other-accounts-of-the-machine).
- **The desktop app signals only the core.** Adopting a core an earlier run left, and stopping it, used the pid in `portable.pid` without checking it: a reused pid
  was sent SIGTERM, and a pid of 0 would have reached the app's own process group. A pid below 2 is never signalled, and the process must be running this app's
  own `run.sh` / `run.ps1` (checked by `/proc`, `ps` or `Get-CimInstance`) before it is adopted and again before it is stopped ([docs/DESKTOP.md](docs/DESKTOP.md#adopting-an-earlier-core)).
- **The desktop workflow no longer pipes `sh.rustup.rs` into a shell.** Where a runner has no Rust (the hosted ones do), it downloads `rustup-init` of one pinned
  rustup release (1.29.1) and checks it against the SHA-256 written in the workflow, on Linux, macOS and Windows (the hashes equal the ones `static.rust-lang.org` publishes).

### Added

- **Console font and screen blanking** (Linux), both off by default: `[console] font` (e.g. `Lat15-TerminusBold32x16`) and `blank_minutes` (the monitor sleeps after that many minutes without a key). `nuc-console.service` applies them as root before it starts (`src/ttyprep.py`, `setfont` and `setterm` on the dashboard's terminal); a missing tool or font is skipped, never an error. No bootloader or `console-setup` change, no reboot. [docs/CONFIGURATION.md](docs/CONFIGURATION.md#console--font-and-screen-blanking-of-the-linux-console-both-off-by-default)

### Fixed

- **With `[features] containers = no` the `containers` and `unhealthy` key figures no longer read a green "0/0" / "0".** They now show "-"
  ("switched off in config.ini"), like the firewall one; so does `health` when `[features] health = no`, which the console used to fill from
  an old history file.
- The console rotated to a second (Details) screen on a busy host although everything fit on the first. When a section was still cut ("+N
  more") the layout was retried without the blank line under each title, but not without the blank lines between sections; a column a
  couple of rows short pushed the firewall rules to a second screen. It now also retries without those separators before giving up, so
  the overview stays one screen and keeps every status.

## [2.3.0] - 2026-10-06

The AI page works in the desktop app and the live app: *Turn AI on* asks its question and goes on, a click no longer selects a model or
jumps to the top, and the question box always takes a question. It says whether the model is in memory and what it is doing, keeps the chat
across restarts and shows the whole prompt each answer was sent. A minor version: nothing is removed and nothing needs doing after the update
(`config.ini` is kept). Still Python 3.8+, standard library only.

### Added

- **The model's line on the AI page**, under the switch: whether the model is in memory and where (all in the GPU's memory, in RAM, or split),
  starting, loading or answering with how long so far and what it is doing (asking the model, reading the history), not loaded now (Ollama lets
  a model go after 5 minutes without a question) with **Load it now**, or not running. What the server does not say is `UNKNOWN`, never a
  reassuring `LOADED`. [docs/AI.md](docs/AI.md#from-the-browser-and-the-console)
- **The prompt it was sent**, under every answer of the chat: the whole request the model read, part by part (where it went and with what
  settings, the instructions, the tools offered, the question with the machine's state, each query and what came back). An answer that failed
  keeps it too. `?view=ai&prompt=<id>`, and `prompt=` in `/api/v1/ai`. [docs/WEB.md](docs/WEB.md)

### Changed

- **The chat is kept**: the last 50 questions and answers, with their prompts, are in `chat.json` in the AI folder (mode 0600), so a restart of the
  web view or of the desktop app no longer loses them; **Clear chat** asks first, then deletes them and the file.
- **Turn AI off works when `config.ini` turned it on**, in a portable run and the desktop app (whose `config.ini` is yours): it sets `[ai] enabled = no`
  there. An installation's `config.ini` stays the administrator's.
- The question box of the chat takes a question at any time; only its **Ask** button waits while the model is busy or the AI is off.
- A post of the live app's buttons is answered with where the page goes next (`{"to": ...}`, after the same checks) instead of a redirect.

### Fixed

- **The live app could not turn the AI on**: with no model chosen yet, *Turn AI on* asks first about the recommended model, and that question
  (like *delete its files*, *delete everything*) never showed in `/app`, so the button seemed to do nothing. The app now shows it.
- **A click in the live app no longer jumps to the top of the page**: selecting a model, opening a prompt or answering a question keeps the page
  where it was, and brings what it opened into sight; only another screen starts at its top.
- **A click anywhere could select a model** (and move the page, and miss the question box and the buttons) in a web engine that does not position
  what a table row holds against the row (the desktop app's window is the system's own engine): the rows of the AI, CPU and other tables were made
  clickable by a link stretched over the row, which such an engine stretches over the whole page. The keyboard script now follows a row's link on a
  click instead, and nothing is stretched.

## [2.2.0] - 2026-10-06

The settings page edits the desktop app's configuration: every key of `config.ini` with what it does, the screens and sections switched on
and off, and Telegram alerts set up and tried without a terminal. The AI chat knows the machine it runs on, scrolls in its own box and can
be cleared, with the model's CPU, GPU and memory beside it. A minor version: nothing is removed and nothing needs doing after the update
(`config.ini` is kept). Still Python 3.8+, standard library only.

### Added

- **Telegram alerts in the desktop app and a portable run.** The app (and `run.sh` / `run.cmd`) starts the Telegram notifier itself, beside the
  web view, as your account: the Telegram page pairs your own bot and sends a test, with no service to install and no terminal. The settings page
  has a **Phone alerts** block with the state of the alerts and a button to the Telegram page, which shows the four steps (create the bot, pair,
  press Start, send a test). The token stays in the data folder's `notify/`, readable only by you. [docs/TELEGRAM.md](docs/TELEGRAM.md#in-the-desktop-app-and-a-portable-run)
- **The AI chat knows the machine now.** A question asked on the AI page carries the machine as its pages show it at that moment (the status,
  the problems, the key figures, the busiest processes by name, the HEALTH findings) as compact JSON beside the question: the model can say why it
  is slow right now, and it answers even before there is any history. Each answer says what it was built from. [docs/AI.md](docs/AI.md)
- **Clear chat** on the AI page (`POST /ai/clear`, with the CSRF token like the other buttons).
- **Model usage** on the AI page, beside the chat: the models the server has loaded and where (GPU memory or RAM), the CPU and memory of the
  model server, and how busy each GPU is (`nvidia-smi`, `amdgpu`, `ioreg` on macOS). Measured every 3 s only while the page is open and the AI is on.
- **Screens and sections on the settings page.** In a portable run and the desktop app, each `[features]` switch (the Health screen, containers,
  firewall...) is turned on or off from the settings page: only that value of `config.ini` changes, the screens follow at once and the collector
  within 10 seconds. In an installation the section shows the switches and how to change them (`config.ini` stays the administrator's).
  [docs/WEB.md](docs/WEB.md#the-settings-pages-switches)
- The collector reads `[features]` again when `config.ini` changes: a section switched on or off applies without a restart.
- **Every key of `config.ini` on the settings page**, a section at a time, each with what it does, the values it takes, its default and when a change
  applies. In a portable run and the desktop app a **Save** per section writes the keys you changed (comments and the rest of the file stay), after
  checking each value the way the dashboard reads it: one it would not take is refused with the reason, and the file stays as it was. Most keys apply
  at once; the page says which wait for the next start. The locks (`[ai] web_actions`, `[ai] allow_remote`, `[telegram] web_actions`) and the keys only an
  installation reads stay for the file. In an installation the block shows the keys read-only. [docs/WEB.md](docs/WEB.md#the-settings-pages-configini)

### Changed

- Writing a key of `config.ini` (the installers, `nuc-console-ai`, the notifier, the settings page) keeps the comment after the old value and
  the file's permissions.

### Fixed

- **Theme and density could not be switched back** without a reload: after choosing *compact* (or *wall*, or a theme) in the footer or on
  the settings page, the option chosen before was plain text, not a link. Every option stays a link now, the chosen one marked.
- **Key figures at the limit**: with 8 chosen, the others looked clickable but did nothing. They are dimmed now, each says why, and the
  settings page says how to make room (untick one, then add another).
- **The AI chat no longer stretches the page**: its questions and answers are in a box of their own height that scrolls, the newest in sight.

## [2.1.0] - 2026-10-03

The desktop app, with packages for Windows, macOS and Linux built and tried on every release; the live app (`/app`) and a data API
for every screen; the local AI on Ollama, on the GPU of every system; Telegram set up from the web view. A minor version: nothing is
removed, but the AI's models are chosen again (see the upgrade notes). Still Python 3.8+, standard library only.

### Upgrade notes

- Models downloaded for llamafile are not used by Ollama: choose a model again on the AI page (or `sudo nuc-console-ai setup`), and delete the old files with
  *delete everything* (or `sudo nuc-console-ai remove`). A service installed by an older version needs `sudo nuc-console-ai serve --install-service` again.
- On Linux the Ollama build is a `.tar.zst`: Python 3.14 reads it, an older Python needs the `zstd` tool (`apt install zstd`).

### Added

- **The desktop app.** nuc-console in a window of its own, with an icon in the tray (the menu bar on macOS), *start at login* and one
  instance per user: closing the window hides it while the collector keeps running, quitting stops everything. Packages on every release,
  built and installed-and-started in CI on each system and processor: `.msi` and setup `.exe` (Windows x64), setup `.exe` (Windows arm64),
  `.dmg` (Apple silicon, Intel), `.deb` and `.rpm` (Linux x86-64 and arm64) and an AppImage (Linux x86-64), with `SHA256SUMS-desktop` and
  their build provenance. Each carries the core and its Python; it runs as you, with its data in your user folder. Not signed yet: the first
  start asks once. `run.sh` and `run.ps1` take `NUC_CONSOLE_DATA` (an absolute path) to keep their data outside their folder.
  [docs/DESKTOP.md](docs/DESKTOP.md)
- **The live app, `/app`.** The web view as an app: the overview, CPU, Health, Map and AI screens drawn in the browser from the data API and kept
  up to date by its stream, without a reload; the tabs, the column heads, the rows, the periods and the back button move inside the page, and the
  AI screen's buttons work in the background. It looks exactly like the shell (the same markup, checked screen by screen in a browser), with its
  themes, densities and keys; the shell's footer has a **live app** link. One first-party script, no framework, no build, no dependency, under
  the same strict CSP as the shell's scripts. [docs/WEB.md](docs/WEB.md#the-live-app)
- **A data API.** Everything the web view's screens show is also JSON: `GET /api/v1/<view>` (`overview`: the status, every key figure, every
  card in full, the layout and the problems with their fix; `cpu`, `health`, `map`, `ai`, `telegram`: the same parameters as their pages), built
  from the components the console and the pages draw, with an `ETag` per document; and `GET /api/v1/stream?view=<view>` sends the document again
  each time it changes (Server-Sent Events; one stream may carry a screen and `summary`, the top bar and key figures every page shows). Read-only,
  behind the same token and `Host` checks as the pages, refused to a page of another site;
  at most 8 streams at once, each ending after 5 minutes (the browser reconnects). The live app and the desktop app are built on it.
  [docs/WEB.md](docs/WEB.md#the-data-api)
- **Telegram from the web view.** A Telegram page (`/?view=telegram`, linked from the settings) pairs the notifier with your own bot without a terminal
  (paste the token and your @username, tap the link it shows, press Start), switches the alerts on and off and sends a test, with the notifier's last
  message and error. The token goes one way: the web view hands it to the notifier through a folder it can write into but never read
  (`/var/lib/nuc-console-notify/inbox`, 2730; Windows `notify\inbox`, create only) and forgets it. A new pairing and *off* are told to the chat paired
  until then. New key `[telegram] web_actions` (default `yes`; `no`: the page only shows). What the page chooses is kept in the notifier's `web.json`,
  laid over `config.ini`; `--setup`, `--on`, `--off` and `--forget` write it back into `config.ini`. [docs/TELEGRAM.md](docs/TELEGRAM.md#from-the-web-view)

### Changed

- With a web view on this machine and `[telegram] web_actions = yes`, the notifier service keeps running while it is off or not paired, to take the web
  page's requests (it looks at its inbox every 2 s and writes its status every 30 s); on Linux the web view's unit starts it (`Wants=`), and
  `install.sh` asks `notify.py --needed` (new; `--enabled` still says only whether the notifications are on). Run the installer again to get the
  inbox folder and the web unit's group.
- `nuc-console-telegram --status` says whether the alerts were switched on from the web page and whether the page may change them.
- **The local AI runs on Ollama.** The model server that the AI page, the AI screen and `nuc-console-ai` download and start is now
  [Ollama](https://github.com/ollama/ollama) 0.35.0 (MIT) instead of llamafile, which did not use the GPU on Windows and needed the Xcode Command Line Tools on
  Apple silicon. *Use this model* still does everything with one click: it downloads the Ollama build of this system and processor (pinned by SHA-256, the release's
  own `sha256sum.txt`), unpacks it into the AI folder, starts it on 127.0.0.1 as a child of nuc-console (no installer, no administrator, an Ollama you installed
  yourself is left alone), pulls the model from the Ollama library with a progress bar, loads it and turns the advisor on. Ollama finds the GPU by itself (NVIDIA,
  AMD and Intel through CUDA or Vulkan, Apple silicon through Metal) and falls back to the CPU. One server serves every installed model: choosing another model
  loads it without a restart, and `nuc-console-ai use` needs no new `serve --install-service`.
- `[ai] gpu = no` now hides the GPUs from the server (CPU only); `auto` lets Ollama decide how many layers fit. `nuc-console-ai serve` gets `--cpu`; `--threads`
  and `--gpu-layers` are only accepted from services installed by an older version.
- The models are pulled by their Ollama names (Qwen3, gpt-oss, Phi-4, Granite 3.3; SmolLM3 from its GGUF repository): Ollama checks every layer against the
  registry's SHA-256; the version of a model is the registry's, not a commit pinned by nuc-console. The server's archive stays pinned by size and SHA-256 and every
  member is checked before it is unpacked.

## [2.0.0] - 2026-10-02

A new web interface, the default from this release, built from the same model as the console; the console gets a tab bar, key figures and
`[ui]`. A major version because the web view and some keys change (see the upgrade notes and the keymap below). Still Python 3.8+,
standard library only.

### Upgrade notes

- The web view is the new shell by default (`[ui] web = app`). To keep the classic pages for this release put `web = classic` under `[ui]` in `config.ini`;
  they will be removed in the next one. The display opens the shell too.

### Added

**A new web interface (the default)**

- **The web view is now the shell.** `[ui] web` defaults to `app`: `/` serves the shell described below (the Map, CPU, Health and AI screens drawn natively,
  settings, a layout editor, partial refresh, a wall display), and the display (`render.py --kiosk`, `--open`) opens it (the full-screen window its wall
  display). The classic pages (the console's text turned into HTML) are **kept for one release as a fallback and will be removed**: `[ui] web = classic` in
  `config.ini` serves them for every page, `?app=0` for one URL (`?app=1` gives the shell back); their output is unchanged. Scripts on the default pages: see
  Security below.

- The shell (`[ui] web = app`, now the default; `?app=1` for one URL under `web = classic`) is: a top bar (host, status pill, the five screens with badges, clock, help, settings),
  a row of key figures, the overview as a grid of cards ordered by severity, and the Map, CPU, Health and AI pages in the same frame, in a dark, light,
  high-contrast or automatic theme and three densities. The classic pages stay available and unchanged (see above).
- The shell's pages have `style-src 'self'` and no `'unsafe-inline'`: no inline `<style>` or `style=` anywhere (the graph's size is a class); the classic pages are unchanged.
- `/?view=settings`: appearance (theme, density, preset, order, start view, key figures, each a link), an Export of the `[ui]` block, and a read-only
  **About this machine** (version, installed or portable, web access, display, Telegram, `[ai] web_actions`, config errors). `/?card=<id>` shows one card in full.
- The choices are kept in the `nuc_ui` cookie (`HttpOnly`, `SameSite=Strict`, validated, 256 bytes at most) by `/?set=`; `?ui=` sets them for one URL.
  The style sheet is served at `/s/app.<sha8>.css` (immutable). See [docs/WEB.md](docs/WEB.md#the-shell-the-default-web-interface).
- In the shell the CPU screen is real HTML, not a text screen: key figures, a meter per logical CPU, the temperatures and the process table, whose column
  heads are the sort links (the keys `p m t n u` work too) and whose rows select a process, with its details beside the table. The classic page and the
  console are unchanged.
- The shell has three small first-party scripts, inline and pinned by their hashes in each page's CSP (`script-src`, `connect-src 'self'`, Trusted Types):
  **partial refresh** (it polls the page's fragment, `&frag=1` with an `ETag` and `304`, and replaces only the cards that changed; the focus, the open
  details and the scroll stay; a stopped server shows *stale since HH:MM:SS*, never fresh numbers), **keys** (1-5, `Z`, `?`, arrows and `j`/`k` over lists, from the
  server's own keymap) and **preferences** (theme and density apply without a reload; a **Copy** button on the settings page). Without scripts everything
  works as before and the page reloads by `<meta refresh>` inside `<noscript>`. The classic pages are unchanged and still have no script.
  See [docs/WEB.md](docs/WEB.md#the-shells-scripts) and [SECURITY.md](SECURITY.md#the-new-web-shells-scripts).
- **Layout editor** (`/?app=1&edit=1`, from **Edit layout** in the overview's footer and in the settings): move cards earlier or later, make them
  narrower or wider (1 to 4 columns), hide them and show them again, **Reset layout**, **Done**. Without JavaScript every button is a link that makes one
  step on the server (`/?set=euat`, `/?set=ereset`, ...) and comes back to the editor; with JavaScript a fourth first-party script, pinned by its hash on
  that page only, adds dragging to move and resize with snapping to quarters of the grid, and a keyboard path (Space grabs a card, arrows move it, `+`
  and `-` resize, `x` hides, Esc puts it back, announced in a live region), and saves every change at once. Only the layout and the hidden cards of the
  `nuc_ui` cookie change (still 256 bytes at most). A hidden card keeps its width (`db3x` in the cookie, `hidden = databases:3` in `config.ini`) and comes back with it. A layout from any source (browser, link or
  `config.ini`) keeps its order instead of moving by severity, unless `order = severity` is set. The
  settings page's Export gives the `layout =` and `hidden =` lines for `config.ini`. See [docs/WEB.md](docs/WEB.md#edit-the-layout).
- In the shell the **Health screen** (`?app=1&view=health`) is drawn natively, with no preformatted text: the period as a segmented control of links
  (keys `d`, `w`, `m`), the findings as rows that open to their details and fix, the advisor's answer as a highlighted block, the top CPU and memory,
  events, logs, disks, thermal and boot sections as real tables with SVG bars and sparklines. The console draws the same model and looks exactly as before.
- The shell's overview grid packs densely (each card spans the rows its height needs: estimated by the server, measured and corrected by the page script, a later card fills the holes of an earlier one; the editor keeps strict order), and the wall hides what needs a mouse ("… the whole card", fixes, links) and keeps its scroll position across the ten-minute reload.
- The shell as a wall display: `/?app=1&ui=1.dw&kiosk=1` scrolls one screen every `[dashboard] rotate_seconds` seconds (`&rotate=N` for one URL), shifts the top bar
  every ten minutes against burn-in and keeps a footer with only the way to close the window. `render.py --kiosk` and `--open` open the shell
  (the full-screen window its wall display); `web = classic` opens the classic page as before.
- In the shell the **Map** (`?app=1&view=map`) is drawn natively too: the tree as a list whose rows are links (a symbol and a class for the state, an indent for
  the depth, a mark that opens or closes a branch), the details of the selected row beside it (below it in a narrow window), and expand all, collapse all and
  problems only as a segmented control of links with their keys (`e`, `c`, `p`), next to a link to the graph view. The console draws the same model and
  looks exactly as before.
- In the shell the **AI screen** (`?app=1&view=ai`) is drawn natively too: the switch and a download's progress bar, the chat, the hardware and the status as
  labelled values, the models as a table with the verdict as a pill and a button per row, the selected model's details, and the delete confirmations. The buttons are the
  same forms as on the classic page (same endpoints and CSRF token) and have keys (`e`, `c`, `u`, `x`, `X`, `y`, `n`); a locked page shows a notice and no form. The console
  draws the same model and looks exactly as before.

### Changed

- **The console has a tab bar, a KPI row, states on the sections and honours `[ui]`.** The first line of every console screen is now
  ` host │ [1 Overview]  2 Map  3 CPU  4 Health  5 AI │ 14:13:20 … ✖ N PROBLEMS` (the current screen in reverse video and brackets, a screen
  switched off left out, `[1·Ov] 2·Map 3·CPU 4·Hlth 5·AI` at 79 columns) instead of ` host │ <page> │ time`; from 30 rows up the second line is the KPI row (`[ui] kpis`
  or the preset's), and a section whose card is not fine says so in its title (`── ✖ EXPOSURE ──`). The body has one row less for it, so some screens show a line
  less or move a block. `[ui]` is used by the console now: `theme` (`light`, `high-contrast`; `NO_COLOR` turns the colours off), `density` (`compact`, `wall`),
  `layout` / `hidden` / `preset` / `order` for the overview's cards (without them the order is `[dashboard] sections`, as before; `order = severity` puts the worst
  state first and a card moves only when a state changes) and `start_view` (a console with a keyboard opens at that screen; an idle screen goes back to it).
- **One keymap for every console screen** (`ui.KEYMAP`: the key dispatch, every footer and the new `?` help are made from the one table; the
  README lists the keys). Breaking, compared with 1.5.0:
  - the Health periods are `d` / `w` / `m` (24 hours, 7 days, 30 days); `1` / `7` / `3` are no longer periods, the digits are the screens;
  - `1`-`5` open the Overview, Map, CPU, Health and AI screens from anywhere (a disabled feature has no digit); `Tab` / `Shift+Tab` go round
    the screens (`Tab` no longer opens the Map);
  - the page jumps `1`-`3` of `mode = rotate` are now `←` `→` (and `PgUp` `PgDn`) on the Overview, held for a minute as before; `m` `c` `h` `a`
    still open the Map, CPU, Health and AI screens, from the Overview only;
  - `Esc` closes the details pane, then goes back to the Overview; `q` does the same on a screen and, on the Overview, quits a portable console
    only; `m` / `c` / `h` / `a` no longer leave the screen they opened (they are that screen's letters: `c` collapses on the Map);
  - new: `?` (the keys of this screen), `r` (redraw now), `Z` (pause or resume the redraw; the header says *paused*);
  - the overview footer no longer says "keys 1-3: jump to page", and a monitor with no keyboard shows no keys at all.

### Security

- **The default web pages carry scripts.** Now that the shell is the default, `/` has three first-party inline scripts (partial refresh, keys,
  preferences; a fourth on the layout editor), each pinned by its SHA-256 in that page's Content-Security-Policy (`script-src` lists exactly those
  hashes, `connect-src 'self'`, Trusted Types for the fragment parser, `default-src 'none'`); the classic pages (`web = classic`, `app=0`) stay
  script-free except their MAP graph. See [SECURITY.md](SECURITY.md#the-new-web-shells-scripts).
- Every answer of the web view now carries `Cross-Origin-Resource-Policy: same-origin` and `Cross-Origin-Opener-Policy: same-origin`: no
  other site can load a page as a resource, and a page opened from another site gets a window of its own.

### Fixed

- `--demo` no longer shows the real machine's memory, disk, uptime and load. Neither does it show its CPU cores, temperatures or network
  traffic: the SYSTEM block, the System page and the header's problems used to read them from the host, so a screenshot or a test showed
  whoever ran it. The demo is now an invented machine per OS (`--demo-os windows|darwin`), the same everywhere and at every run but for the clock.
- A memory, disk, uptime or load figure that cannot be read is `?` in the SYSTEM block and the System page, not an error in the block.
- The `--demo` screens described one machine each (4 cores on the overview, 16 threads on the CPU screen, 32 GB on the AI screen, a 22 s boot in BOOT and a 58 s one in HEALTH). Each demo OS is now a single machine (cores, memory, uptime, load, temperatures, boot, disks) that every screen reads.
- The web view answers `HEAD` like `GET` (same status and headers, no body) instead of `405`: link checkers and monitors that probe
  with `HEAD` work. The token and `Host` checks are the same.
- `/?token=…&view=map` (any view) kept the token in the cookie but landed on the dashboard. The redirect now keeps the view, rebuilt from
  the parameters the page understands, checked; anything else is dropped and the token is never in the new address.
- `render.py --open` (`[display] mode = browser`) ignored `[web] token_file`: the browser got `401`. It now puts the token in the address when
  the logged-in user can read the file; when not (the usual case on macOS) it shows the dashboard from a page written to a file, as the
  full-screen window does, and `display.log` says why.
- Windows, `[display] mode = fullscreen` with neither Edge nor Chrome: nothing opened. Firefox is now found (it opens a window: **F11** for
  full screen), and with no supported browser at all the default one opens (**F11** again), with a line in `display.log`.

## [1.5.0] - 2026-10-02

nuc-console now runs on Linux, macOS and Windows, has three new screens (MAP, CPU, HEALTH) and an optional local AI advisor, and
is released as archives built by CI. Still Python 3.8+, standard library only.

### Upgrade notes

- 1.4.0 and older have no updater: upgrade once by hand (extract the new release or `git pull`, then `sudo ./install.sh`; Windows:
  `install-windows.cmd`). `config.ini` and the port baseline are kept. From 1.5.0 on, `nuc-console-update` does it.
- New keys are not written into your `config.ini`. Each install refreshes `config.ini.dist` next to it:
  `diff /etc/nuc-console/config.ini{,.dist}` lists them (Windows: in `%ProgramData%\nuc-console`).
- The new screens are on by default: `[features] map`, `cpu`, `health` and `ai` default to `yes`. The advisor is off (`[ai] enabled = no`).
  What that means for the root collector, each part off with its key (a disabled feature runs none of it):
  - `map`: `ss` inside the network namespace of **every** running container (1.4.0: the database containers only) and
    `systemctl show` for what depends on a failed unit.
  - `health`: it keeps a history database, see below.
  - `cpu`, macOS and Windows only: it reads the CPU temperature sensors (every 10 s on macOS, every 30 s on Windows).
  - `ai`: the unprivileged screen reads the RAM and the GPU. Nothing is downloaded or started until *you* choose a model on the AI page or
    the AI screen (or run `nuc-console-ai setup`).
- **The AI page of the web view and the AI screen can act** (choose a model, AI on / off, delete, chat), unless `[ai] web_actions = no`
  (default `yes`): see the AI folder below, Security, and [docs/AI.md](docs/AI.md#from-the-browser-and-the-console). The Linux units change:
  `/var/lib/nuc-console/ai` is `nuc-console`'s and both units may write there (`ReadWritePaths=-`); the web unit's limits go from
  256M / 64 tasks to `MemoryMax=85%` / `TasksMax=512`, because the model server it starts is a child in its cgroup (the rest of its
  sandbox is unchanged). Re-run the installer; an AI folder that `sudo nuc-console-ai setup` filled earlier stays root's and usable
  (`sudo chown -R nuc-console:nuc-console /var/lib/nuc-console/ai` lets the page delete it too).
- New files and permissions:
  - `history.db` (SQLite, with `-wal` and `-shm` beside it while the collector runs) in `/var/lib/nuc-console` (Windows:
    `%ProgramData%\nuc-console\lib`). Written only by the collector; **mode 0644, readable by every local user, like the other state
    files**. Names and counts only. A few MB (about 9 MB for 30 days of 200 apps an hour). Uninstalling leaves it; to start over, stop
    the collector, delete it, start the collector.
  - `sensors.json` in the runtime folder (macOS and Windows only). `net.json` gains the container links of the MAP and every state
    file an `os` field.
  - Downloads are kept for the next time: the installers' Python (Windows `%ProgramData%\nuc-console\cache`, macOS
    `/Library/Caches/nuc-console`) and the updater's archive. The AI runtime and models, if you download any, are large and are kept when
    you uninstall (`nuc-console-ai remove` deletes them).
  - The AI folder (the runtime and the models, 0.4 to 19 GB) is the one the page shows: Linux `/var/lib/nuc-console/ai` (owner `nuc-console`),
    macOS `/Library/Application Support/nuc-console/ai` (`_nuc-console`), Windows `%ProgramData%\nuc-console\ai` (LOCAL SERVICE may modify it,
    nothing else of the data), a portable run `data/ai`. It holds `web.json` (the page's choices: on/off, model, endpoint; 0644) and
    `job.lock`. It stays when you uninstall.
  - A portable run writes only to the `data/` folder next to `run.sh` / `run.cmd`.
- `[web] refresh_seconds` is still read while `[dashboard] refresh_seconds` is absent; use the latter.
- `install.sh` now clears `/opt/nuc-console/*.py` before it copies every module: do not keep files of your own there.

### Added

**Windows and macOS**

- One command each: `sudo ./install.sh` on macOS (it hands over to `install-macos.sh`), `install-windows.cmd` on Windows (double-click,
  it asks for administrator rights). Re-run to upgrade; `--uninstall` / `-Uninstall` removes. Linux is unchanged.
- The collector is a LaunchDaemon (root) on macOS and a scheduled task (SYSTEM) on Windows. Per-core CPU, memory, disks, traffic and
  sessions (including Remote Desktop and Screen Sharing) are read with each system's own APIs and tools.
- The dashboard is the read-only web view, served on `127.0.0.1` only. `[display] mode = browser` (default) opens it in a normal browser
  window at install and at every login; `fullscreen` (alias `kiosk`) opens a full-screen window that Alt+F4 / Cmd+Q closes; `none` never
  opens it. `[display] zoom` (50-200 %) and `browser` complete the section. The *nuc-console* shortcut (Start menu, Applications) opens it
  again. Choose at install: `install-windows.cmd -Display ...`, `sudo NUC_CONSOLE_DISPLAY=... ./install.sh`.
- Exposure is judged by the operating system's firewall, per program: Windows Firewall (inbound rules by protocol, port, program, service
  and network profile; a block rule wins; `LocalSubnet` = LAN) and the macOS Application Firewall. What cannot be read with certainty
  (Group Policy rules, port keywords, macOS `pf` rules) is `?` and counts as open.
- Windows: sockets with their owning process (IP Helper API), services and the System event log; macOS: `lsof`, `launchctl`. Docker
  Desktop and Tailscale are supported on both; "who connects" inside containers is not (they live in a VM).
- `nuc-console-problems.cmd` and `nuc-console-accept.cmd` on Windows; `render.py --demo-os windows|darwin` previews those screens anywhere.
- CI runs the tests and a real install and uninstall on Linux, macOS and Windows.

**Screens**

- **MAP** (console `m` or `Tab`, web **map** link, `/?view=map`): who reaches what, and what is behind it. From each zone (Internet/Funnel,
  LAN, tailnet, this machine) through an open port to the process or container behind it and what that one uses
  (`LAN → :8080 → shop-web → shop-api → shop-db`); plus IMPACT (what is down and what depends on it), STACKS (compose projects) and
  OUTBOUND. Every link says how it is known: *seen* (a live connection), *declared* (compose `depends_on`, a container named in another's
  environment, a service dependency) or *same network*. Open and close branches, expand all (`e` / `c`), problems only (`p`), details
  with the evidence of every link (`Enter`). The web page is plain HTML: the state is in the URL, so a view can be bookmarked.
  - Connections are collected from inside every container's network namespace and from the host, and remembered for 24 hours.
    On macOS and Windows container-to-container links are *declared* or *same network* only.
  - **Graph view** in the browser (`/?view=map&as=graph`, switch *tree | graph*): circles and lines coloured by state, solid for seen,
    dashed for declared, dotted for same network. Click to select; the local graph of one node (`local=1` / `local=2`). With the page's
    one script: drag, zoom, pan, and positions that survive the refresh. Without it every circle is still a link.
  - `[features] map`, `render.py --once --view map` (`--expand`, `--select`, `--details`, `--only`).
- **CPU, like htop** (console `c`, web **cpu** link, `/?view=cpu`): model, cores and P/E cores, caches; per-core load (user, system,
  iowait) with frequency and temperature; package temperature and throttling; load average, context switches; processes sortable by
  CPU, memory, time, PID or user, with a details pane. Process **names only**, never command lines. What cannot be read is `?`, never 0.
  - macOS and Windows temperatures come from the collector: `powermetrics` (Intel: die temperature; Apple silicon: thermal pressure and
    cluster frequencies; `smctemp` or `osx-cpu-temp` if installed, run as their owner) and WMI (LibreHardwareMonitor,
    OpenHardwareMonitor, else the ACPI thermal zones). Best effort: without a sensor the screen says `?`.
  - `[features] cpu`, `render.py --once --view cpu` (`--sort`, `--select`, `--details`).
- **HEALTH over time** (console `h`, web **health** link, `/?view=health`): what keeps going wrong over the last day, week or month
  (`1` / `7` / `3` or `period=`). Findings with a level, the numbers behind them and a fix for each, over a small history kept by the
  collector on every OS: CPU hogs, memory that keeps growing, memory pressure, crash and hang loops, out-of-memory kills, restart loops of
  services and containers, failed services, unexpected shutdowns, hardware errors, hot hours and throttling, disks that will be full in N
  days, noisy or new log messages, failed-login spikes, slower boots. The rules are plain thresholds, no AI ([docs/HEALTH.md](docs/HEALTH.md)).
  - Sources: Linux `journalctl` and Docker's restart and OOM data; Windows System and Application event logs; macOS crash reports in
    `DiagnosticReports`. Trends need about a day of history; crashes and OOM kills show from the first one.
  - `[features] health`, `render.py --once --view health` (`--period 1|7|30`, `--select`, `--details`).
- A monitor with no keyboard: `[dashboard] map_in_rotation`, `cpu_in_rotation` and `health_in_rotation` (all `no` by default) add that
  screen to the pages the monitor rotates through.
- The web view's bottom bar has the views (map, cpu, health, ai), the text size (**A− / A+**, `?zoom=`, default `[display] zoom`) and the
  refresh rate, and stays in sight while the page scrolls. Bigger text means fewer columns, laid out again: in a browser window
  (`?fit=1`) every section and item is shown and the page scrolls; a full-screen window (`?rotate=1`) fits one screen and rotates what does
  not fit onto Details pages.
- `[dashboard] refresh_seconds` (1-10, default 2): how often every screen is redrawn, console, full-screen window and browser pages
  (**−** / **+** links on the page, `?refresh=`).
- `render.py --open` (default browser) and `--kiosk` (full-screen window) for the logged-in user.

**Optional local AI advisor** (off by default; everything on this machine; it analyses and never acts)

- **AI screen** (console `a`, web **ai** link, `/?view=ai`, `render.py --once --view ai`): choose a model by what the machine can run. It
  reads the RAM and every GPU (NVIDIA, AMD, Apple silicon with unified memory, integrated Intel) on Linux, macOS and Windows; what it
  cannot read is listed, never guessed. Each model of a short list of open models (permissive licences) gets a verdict and an estimated
  speed (tokens per second, labelled as an estimate): **fits on the GPU**, **GPU+CPU** (some layers on the GPU, the rest in RAM),
  **fits in RAM**, **slows the PC** (it fits, but leaves little room) or **too big**. One model is recommended. The screen shows the exact
  commands to install, use or remove a model. It shows with `[ai] enabled = no`,
  because that is where you choose; `[features] ai = no` removes it and the hardware is never probed.
- **From the browser and the console, with no terminal.** You only choose a model: **use this model** (console `Enter`, `u`) downloads the
  runtime and the model with a progress bar (pinned size and SHA-256, resumed, never fetched twice, disk space checked first), starts the
  model server on `127.0.0.1` and turns the advisor on. A clear **AI on / off** switch at the top of the page (console `e`) starts the
  server with the chosen model (none chosen: the recommended one, after a confirmation that names it and its size) or stops it and turns
  the advisor off; the state is always visible (off, downloading 39%, starting, loading, on, error) and a **Cancel** stops a job. A **chat**
  sits right below it, usable as soon as the server answers, with **advice now** for the last day, week or month. Deleting a model, or
  everything, is secondary and asks first. The models folder, what is downloaded and what is free on that disk are shown on the page, on
  the screen and by `nuc-console-ai models` / `status`. The page needs no script: forms and a 2 s refresh while a job runs. `render.py`
  and `web.py --demo` simulate every action, so you can try it with nothing downloaded or started.
- `[ai] web_actions` (`yes`; `no` makes the page and the screen show the command to run instead). What the page chooses lives in
  `<AI folder>/web.json` and is laid over `[ai]` for the web view, the screens and the advisor; `config.ini` is never written, and root
  (the daily digest, `sudo nuc-console-ask`) never reads `web.json`. `serve --install-service` checks the runtime's and the model's SHA-256
  again before installing a service that runs them.
- `nuc-console-ai`: `models` (hardware and a verdict per model), `setup [MODEL ...]` (downloads the runtime and the models you name, or
  the recommended one, once; size and SHA-256 checked; refuses a *too big* model unless `--force`, warns on *slows the PC*), `use MODEL`,
  `serve` (on `127.0.0.1`, GPU layers chosen from the verdict), `status`, `remove`. Windows: from an administrator prompt.
- `nuc-console-ask "question"`, `--advise`, `--status`: advice on the HEALTH findings and answers about the machine's history. The advice
  also appears on the HEALTH screen, marked "AI, check before acting", from a stored answer (a page never starts a generation).
- Any OpenAI-compatible server on this machine works instead (Ollama, llama.cpp, LM Studio, llamafile): set `[ai] endpoint` and `model`.
- New `[ai]` section: `enabled` (`no`), `endpoint` (`http://127.0.0.1:11434/v1`), `model`, `gpu` (`auto` | `no`), `allow_remote` (`no`),
  `timeout_s` (`120`), `daily` (`no`: one digest a day). New `[features] ai`. Documentation: [docs/AI.md](docs/AI.md).

**Expected vs actual exposure**

- New `[expose]` section: the widest reach you intend for a service (`local`, `tailnet`, `lan`, `internet`), by name (container,
  compose service or project, process, unit, database name or kind, `[webapps]` name) or by port (`8080`, `8080/udp`). ATTENTION raises
  `over-exposed` when the real reach is wider (unknown counts as open; a Funnel is followed to its backend; the most restrictive key wins)
  and `expose-unmatched` for a name that matches nothing. The EXPOSURE matrix marks each declared row `expected: …` or
  `beyond config.ini: …`; the MAP shows the declared reach on the port nodes. It never silences another alarm.

**Telegram alerts** (optional, off by default)

- `nuc-console-telegram --setup` pairs a Telegram bot of your own (free, made with @BotFather) with your **@username**: you tap the link it
  prints and press Start, no number to type. New and resolved ATTENTION problems then reach your phone: titles only unless
  `detail = full`, two checks in a row before a message, at most 20 an hour, a summary on the first run. `--on`, `--off`, `--test`,
  `--status`, `--preview`, `--forget`. New `[telegram]` section: `enabled`, `username`, `detail`, `resolved`. Documentation:
  [docs/TELEGRAM.md](docs/TELEGRAM.md). A portable run does not start it.

**Releases**

- Archives per system **and processor**, built by CI on a version tag and attested: `nuc-console-X.Y.Z-linux-x86_64.tar.gz`,
  `-linux-arm64.tar.gz`, `-macos-arm64.tar.gz`, `-macos-x86_64.tar.gz`, `-windows-x64.zip`, `-windows-arm64.zip`, and `SHA256SUMS`.
  **Every archive carries the Python it runs with**, so that downloading, unpacking and using it needs no Python on the machine and no
  network. Windows: the official embeddable Python (SHA-256 pinned in `install-windows.ps1`). Linux and macOS: a python-build-standalone CPython
  (`install_only_stripped`), already unpacked in `python/`, pinned by version, release, file, SHA-256 and size in `tools/python-pins.json` and
  checked by the release workflow and by the build, which refuses to build while a pin is missing. The updater picks the archive by system and
  processor, and says clearly when there is none (32-bit, RISC-V). The version is `VERSION` in `src/nuc_config.py`; the workflow refuses a tag
  that does not match. Before it publishes anything, the workflow unpacks every archive on a runner of its own system and processor (Linux
  x86-64 and ARM, macOS Apple silicon and Intel, Windows x64 and ARM64) with no Python set up, and runs it (`run.sh --which-python` /
  `run.cmd -WhichPython` must name the Python inside the archive, `--problems`, a `--once --demo` render): a broken archive is never released.
- Nothing is downloaded twice: what the installer of a clone fetches (the python.org package on macOS, the Python zip on Windows) is kept and
  checked again before use. An installer run from a release archive downloads nothing.
- **Portable run**: `run.sh [--console|--web] [--port N]` (Linux: the terminal screen; macOS: the browser) and `run.cmd` / `run.ps1`
  (Windows) run the dashboard from the extracted folder without installing it, with the Python of the archive (`python/`: `run.sh` uses it
  first, `$PYTHON` overrides it, a clone falls back to the machine's `python3`). No service, nothing outside the folder (config, state and
  baseline in `data/`, via `NUC_CONSOLE_HOME`), listens on `127.0.0.1` only. Without root or Administrator it still runs and the screen
  says what it cannot see.
- `nuc-console-update [--check] [--yes]`: asks GitHub for the latest release and does nothing unless it is newer. It downloads only what is
  not already cached with the right hash, verifies `SHA256SUMS` and, when `gh` is installed, the attestation, then runs that release's
  installer (config kept) or refreshes a portable folder (`data/` kept). Never automatic.

### Changed

- A `config.ini` that cannot be read at all (for example a key starting with `:`) raises `config-unreadable` in ATTENTION instead of
  falling back to the defaults in silence; a key written twice no longer makes the whole file unreadable (the last one wins).
- One refresh rate for every screen and page, `[dashboard] refresh_seconds`; `[web] refresh_seconds` is still read until the new key is set.
- The root collector looks inside every running container for the MAP (see the upgrade notes); the state files carry an `os` field.
- `install.sh` copies every module of `src/` and removes the ones no longer shipped.
- The Linux web unit (`nuc-console-web.service`) and the console unit may write `/var/lib/nuc-console/ai` and nothing else new; the web unit's
  `MemoryMax` and `TasksMax` are 85% and 512 (see the upgrade notes).
- `install.sh` (Linux) uses the system's `/usr/bin/python3` when it is 3.8 or newer, else the Python of the release archive, which it copies to
  `/opt/nuc-console/python` (root-owned) and points the units and the commands at; from a clone with no usable `python3` it now stops with a
  message instead of installing units that cannot start. `install-macos.sh` uses the archive's Python (copied to `/opt/nuc-console/python`)
  and downloads the python.org package only from a clone that has no Python.
- `nuc-console-update` takes the archive of the processor that runs it, unpacks the symbolic links of the bundled Python (relative, inside the
  folder) and replaces a portable folder's `python/` as a whole. Archives are 20 to 40 MB instead of a few hundred kB.

### Security

- **The web view has one script now.** Every page is still GET only, with no JavaScript and `default-src 'none'`, except the MAP's graph
  view: one inline script whose SHA-256 is in that page's Content-Security-Policy. It builds no markup, opens no connection and loads
  nothing; `tests/test_graphjs.py` rejects changes that would let it. The MAP pages are bounded (unknown keys dropped, a capped page cache).
- **The web view is no longer purely read-only: the AI page has buttons.** What they can do, and nothing else: download the pinned runtime and
  models into the AI folder, start the pinned runtime on `127.0.0.1` as a child of the web view and stop it, write `web.json`, delete those
  files, and relay a question to the local model. They need the same access as viewing (with `tailscale serve` that is your tailnet, with a
  token its holders, on macOS and Windows every local user: `[ai] web_actions = no` is the lock). Protections: a per-process CSRF token
  (constant-time compare), `Origin`/`Referer`/`Sec-Fetch-Site` same-origin checks, form-encoded bodies of 4 KB at most, a model id must be in
  the catalog (nothing from a request reaches a path, a command line or a shell), Post/Redirect/Get, `form-action 'self'` in the CSP of
  that one page and `'none'` everywhere else, still no JavaScript there. The web account can replace what is in the AI folder, which is why
  `serve --install-service` hashes it again. Details: [SECURITY.md](SECURITY.md), [docs/WEB.md](docs/WEB.md#the-ai-pages-buttons).
- macOS and Windows run the web view by default, bound to `127.0.0.1` with no token: not reachable from the network, but readable by any
  local user or program, like the state files. `[display] mode = none` with `[web] enabled = no` runs none.
- macOS and Windows collector: Apple's tools run as root only from protected system folders; third-party tools (`docker`, `tailscale`,
  `smctemp`) run as their owner, never as root; Windows searches only `%SystemRoot%` and `%ProgramFiles%` and runs fixed PowerShell scripts.
  Python is pinned by SHA-256 and signature-checked (the Windows copy is private to nuc-console); `%ProgramData%\nuc-console` is writable only
  by SYSTEM and Administrators.
- The state files now say more about your topology: `net.json` holds which container or process talks to which, with the addresses of
  clients seen and of the hosts your services connect to. Still no secrets (container environments are matched, never stored), and still
  world-readable on purpose.
- The history keeps names and counts, not text: no command lines, log messages reduced to templates (numbers, ids, addresses, paths, quoted
  strings and `key=value` values replaced), no addresses or user names of failed logins, no message text from the Windows event log, only
  the header of macOS crash reports.
- Process lists show names, never command lines (they can hold passwords).
- The AI part: the model server binds `127.0.0.1` only; the advisor refuses an endpoint that is not on this machine unless
  `[ai] allow_remote = yes`; the model sees the findings as compact data, never raw logs, and answers questions only through a fixed set of
  read-only queries with validated arguments; its text is sanitised and capped; no command is ever run. Downloads are HTTPS only and pinned
  (size, SHA-256, and a Hugging Face commit for models).
- The Telegram notifier (off until you run `--setup`) is HTTPS **out** to `api.telegram.org` only: no listener, no webhook, no commands; the
  service never reads a message (only `--setup` reads the one `/start` that carries its one-time code). The bot token is never in
  `config.ini`: it is in `/var/lib/nuc-console-notify` (0600, Linux user `nuc-console-notify`, not the web view's) or, on Windows,
  `%ProgramData%\nuc-console\notify\private` (SYSTEM, Administrators, NETWORK SERVICE). The uninstallers delete it.
- Nothing connects to the Internet by itself. Only what you run does: `nuc-console-ai setup`, `nuc-console-update`, the installer of a clone
  that has to fetch a Python, and the Telegram notifier once you have set it up.
- The Pythons in the archives (python-build-standalone for Linux and macOS, python.org's embeddable zip for Windows) are pinned by SHA-256 and
  size, checked by the release workflow and again by the build; the pins are filled by a job that reads them from the release, never typed;
  the build refuses a tarball with a member outside `python/`, a link that leaves it, or a device. Details: SECURITY.md, *The Python in the archives*.
- Releases: built from the tag on a CI runner with only the built-in `GITHUB_TOKEN`, actions pinned by commit SHA, build provenance
  attested for every archive (`gh attestation verify`). `SHA256SUMS` shows a file is whole; the attestation shows this repository's
  workflow built it. Neither is a signature by a person, and nothing in the archives is code-signed.

### Fixed

- The web view drew its pages one column narrower than asked: at the default 200 columns that is 199, below the 2-column layout, and
  NETWORK TRAFFIC, SESSIONS, TAILSCALE, DOCKER · DISK and DISKS were dropped. It also showed sessions and disks as "unavailable" on the
  first page after a start.
- A long host name no longer pushes the problem status off the header (`✖ 4 PROBLEMS` was cut to `✖ 4 PROBLE`).
- Docker installed but not running (Docker Desktop closed, the daemon stopped) is shown as such in DATABASE, not as a collector
  error on every cycle.

## [1.4.0] - 2026-10-01

### Added

- `docs/CONFIGURATION.md`: every key, default, command and environment override (a test fails when a key is undocumented).

### Changed

- `install.sh` leaves your `config.ini` untouched and refreshes `/etc/nuc-console/config.ini.dist` on every install: a diff shows the
  options added by a newer version.

## [1.3.1] - 2026-10-01

### Fixed

- The overview capped lists (ufw rules, web apps...) by detail level, not by free space: on a 65-row console it always cut them and
  rotated to a Details page. Each capped section is now expanded when the layout still fits, so Details pages hold only what does not.

## [1.3.0] - 2026-10-01

### Added

- Details pages: everything the overview cuts (ATTENTION, WEB APPS, firewall rules, containers, boot lists, Tailscale peers, disks,
  sessions, traffic, exposure). The monitor, which has no keyboard, rotates the overview (`[dashboard] overview_seconds`) and the Details
  pages (`rotate_seconds`); `details = no` turns it off. The web view has `/?full=1`: the overview plus every Details page.

### Changed

- Traffic, sessions and disks no longer cut silently: they end with "+N more".

## [1.2.0] - 2026-09-30

### Added

- WEB APPS section: the apps declared under `[webapps]` (active, or DOWN when expected but not listening) and the web listeners found on
  their own, with how far each is reachable. Declared ports no longer count as "Docker port bypassing ufw" (database ports excepted).
- Problem inventory: every ATTENTION item has a stable id, an explanation and a fix. `nuc-console-problems` lists them (`--json` for
  scripts); `sudo nuc-console-accept --problem ID --reason "..."` marks a known one (`--forget ID` undoes it). Acceptance is tied to the
  item's severity and text, so a worse situation reappears; port changes stay with the baseline.
- `[dashboard] spacing`: an optional blank line under each section title.
- Docker disk shows dangling images and anonymous volumes.

### Changed

- Sections never vanish on wide consoles; per-core CPU bars are always one per core, compressed only on tiny consoles.

## [1.1.1] - 2026-09-30

### Fixed

- A re-install of 1.1.0 dropped the time zone and the virtual terminal chosen at the first install (clock in UTC, dashboard back on
  tty1). If you are on 1.1.0, install 1.1.1 and give them again: `sudo NUC_CONSOLE_TZ=Your/Zone NUC_CONSOLE_VT=N ./install.sh`.

## [1.1.0] - 2026-09-30

### Added

- Optional read-only web view (`[web]`, [docs/WEB.md](docs/WEB.md)): off by default, GET only, no JavaScript, strict CSP. A `bind` other
  than loopback needs a token from a 0600 file or the service refuses to start; the `Host` header is checked against DNS rebinding.
- `[dashboard] sections`: a fixed, configurable section order. Columns are filled in that order without back-filling, so a line more or
  less in one block no longer moves the others.

### Changed

- Per-core CPU bars are kept in a compact form on small consoles instead of disappearing on a 65-row one.

### Fixed

- The CHANGED-port alarm cut both names at 20 characters, so a changed `tailscale serve` target looked identical on both sides; it now
  starts at the first difference.
- No truncated words in the 3-column layout (notes end with an ellipsis; some lines wrap or drop trailing items).
- `install.sh` exited silently on some re-installs (`sed` killed by SIGPIPE under `pipefail`), leaving the old code in `/opt/nuc-console`.

## [1.0.0] - 2026-09-30

Initial public release, for Linux with systemd. A live, one-screen dashboard for the monitor of a headless machine: every listening port
classified by who can reach it (this machine, LAN, Tailscale, Internet/Funnel) and corrected by the real firewall (ufw, iptables,
`DOCKER-USER`, fail2ban; it flags Docker-published ports that bypass ufw and `tailscale0` accepted before ufw); containers and databases
with who actually connects; boot health, temperatures and throttling, disks, traffic. A baseline of the exposed ports raises an alarm on any
new, changed or vanished port (`sudo nuc-console-accept`). A small root collector and an unprivileged renderer; `[features]` switches
every section; optional helper scripts `scripts/enable-ufw.sh` and `scripts/rebind-all-dbs.sh` (never run by the installer).

[2.3.0]: https://github.com/give-jd/nuc-console-oss/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/give-jd/nuc-console-oss/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/give-jd/nuc-console-oss/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.5.0...v2.0.0
[1.5.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/give-jd/nuc-console-oss/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/give-jd/nuc-console-oss/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/give-jd/nuc-console-oss/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/give-jd/nuc-console-oss/releases/tag/v1.0.0
