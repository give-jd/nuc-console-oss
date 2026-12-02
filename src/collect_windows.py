"""Collector sections for Windows (the collector runs as SYSTEM from a scheduled task).

Sockets come from the IP helper API (winapi.py); firewall, services and the event log from one PowerShell call each,
returning JSON (ConvertTo-Json: property names are English on every Windows language, unlike `netstat`/`netsh` text).
The Windows Firewall verdict for each listening port is computed here, because it depends on the program behind the
socket (allow rules are usually per program), which only a SYSTEM process can see.

Rules of the evaluation (Windows Firewall semantics, simplified on the safe side):
  - a profile that is off lets everything in; "block all incoming" blocks everything; default inbound "allow" lets in;
  - otherwise an enabled inbound rule must match protocol, port, program and service; a matching BLOCK rule wins
    over any ALLOW rule; RemoteAddresses '*' or 'LocalSubnet' means open to the LAN, a list of addresses = filtered;
  - anything that cannot be matched with certainty (port keywords like RPC, a rule bound to an interface type or to an
    address that is not our tailnet one, running services unreadable) makes the verdict 'unknown' = treated as open,
    never 'blocked';
  - when the only ALLOW rules are bound to the tailnet (our own addresses on the interface named Tailscale, or that
    interface) the verdict is 'tailnet': not on the LAN, open on the tailnet;
  - with rules coming from Group Policy (not visible in the local store) 'blocked', 'tailnet' and 'filtered' become 'unknown';
  - several active profiles (one per network): the most exposed verdict wins ('filtered' next to 'tailnet' = 'unknown').
"""
import base64
import ipaddress
import json
import ntpath
import os
import re
import socket
import sys
import time

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import winapi

PROFILES = ((1, "Domain"), (2, "Private"), (4, "Public"))
EXPOSED = {"open": 5, "nofw": 5, "unknown": 4, "filtered": 3, "tailnet": 2, "blocked": 1}  # merge: the most exposed verdict wins
PORT_KEYWORDS = {"rpc-epmap": [135], "iphttps": [443], "iphttpsin": [443]}  # the others (RPC, Teredo, Ply2Disc...) = unknown
DYNAMIC_UDP = 49152  # UDP sockets from here up are client sockets (browsers, Teams, QUIC): not services, and they churn
# Rule groups that Windows enforces only on one special interface, although their stored conditions say "any interface":
# Wi-Fi Direct (WlanSvc applies them to WFD links: they allow the kernel process 'System' on every TCP/UDP port, so if they
# applied to the LAN, SMB would be open on every public network, which it is not by default) and Teredo (tunnel only).
IFACE_ONLY_GROUPS = {"@wlansvc.dll,-36864", "@wlansvc.dll,-36865", "@firewallapi.dll,-32752"}
# "Wi-Fi Direct Network Discovery" (spooler, scanner, dashost on any port): meant for Wi-Fi Direct links too, but without the
# same proof: 'unknown', with the rule's name in the note, rather than a guess either way
IFACE_UNSURE_GROUPS = {"@firewallapi.dll,-36851"}

PS_PRELUDE = "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8\n"

PS_FIREWALL = PS_PRELUDE + r"""
$p = New-Object -ComObject HNetCfg.FwPolicy2
$prof = @{}
foreach ($t in 1, 2, 4) { $prof["$t"] = @{ enabled = [bool]$p.FirewallEnabled($t); inbound = [int]$p.DefaultInboundAction($t); block_all = [bool]$p.BlockAllInboundTraffic($t) } }
$rules = @(foreach ($r in $p.Rules) { if ($r.Direction -eq 1 -and $r.Enabled) { @{ n = [string]$r.Name; a = [int]$r.Action; pr = [int]$r.Protocol; lp = [string]$r.LocalPorts; app = [string]$r.ApplicationName; svc = [string]$r.ServiceName; pf = [int]$r.Profiles; ra = [string]$r.RemoteAddresses; la = [string]$r.LocalAddresses; it = [string]$r.InterfaceTypes; ifs = [string]$r.Interfaces; pkg = [string]$r.LocalAppPackageId; owner = [string]$r.LocalUserOwner; g = [string]$r.Grouping; auth = [string]$r.LocalUserAuthorizedList + [string]$r.RemoteUserAuthorizedList + [string]$r.RemoteMachineAuthorizedList; sf = [int]$r.SecureFlags } } })
$svc = @(Get-CimInstance Win32_Service -Filter "State='Running'" | ForEach-Object { @{ n = [string]$_.Name; pid = [int]$_.ProcessId } })
$ts = @(Get-NetIPAddress -InterfaceAlias 'Tailscale' -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.IPAddress })
$nets = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object { @{ alias = [string]$_.InterfaceAlias; cat = [string]$_.NetworkCategory } })
@{ current = [int]$p.CurrentProfileTypes; profiles = $prof; rules = $rules; services = $svc; networks = $nets; tailnet = $ts; policy = [bool](Test-Path 'HKLM:\SOFTWARE\Policies\Microsoft\WindowsFirewall') } | ConvertTo-Json -Depth 4 -Compress
"""

PS_BOOT = PS_PRELUDE + r"""
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
$svc = @(Get-CimInstance Win32_Service -Filter "StartMode='Auto'" | ForEach-Object { @{ n = [string]$_.Name; s = [string]$_.State; e = [int]$_.ExitCode } })
$ev = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Level = 1, 2, 3; StartTime = $boot } -MaxEvents 500 -ErrorAction SilentlyContinue | ForEach-Object { @{ p = [string]$_.ProviderName; l = [int]$_.Level; m = ([string]$_.Message -split "`r?`n")[0] } })
$perf = $null
try {
  $e = Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-Diagnostics-Performance/Operational'; Id = 100 } -MaxEvents 1 -ErrorAction Stop
  if ($e.TimeCreated -gt $boot) { $x = [xml]$e.ToXml(); $d = @{}; foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }; $perf = @{ total = [int64]$d['BootTime']; main = [int64]$d['MainPathBootTime']; post = [int64]$d['BootPostBootTime'] } }
} catch { $perf = $null }
$dep = @{}
foreach ($s in $svc) { if ($s.s -eq 'Stopped' -and $s.e -ne 0 -and $s.e -ne 1077) { try { $dep[$s.n] = @((Get-Service -Name $s.n -ErrorAction Stop).DependentServices | Select-Object -First 20 | ForEach-Object { [string]$_.Name }) } catch { } } }
@{ boot = ([DateTimeOffset]$boot).ToUnixTimeSeconds(); services = $svc; events = $ev; perf = $perf; deps = $dep } | ConvertTo-Json -Depth 4 -Compress
"""

# CPU temperatures (sensors.json). Windows has no API for them: LibreHardwareMonitor / OpenHardwareMonitor publish their
# sensors in WMI while they run; else the ACPI thermal zones. A namespace that does not exist = not installed ('absent');
# errors carry their WMI code (not localised) next to the message. Every source is read; sensor_sources() picks.
PS_SENSORS = PS_PRELUDE + r"""
$ns = @(Get-CimInstance -Namespace root -ClassName __NAMESPACE -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.Name })
$out = @{}
foreach ($src in 'LibreHardwareMonitor', 'OpenHardwareMonitor') {
  if ($ns -notcontains $src) { $out[$src] = @{ absent = $true }; continue }
  try { $out[$src] = @{ sensors = @(Get-CimInstance -Namespace "root/$src" -ClassName Sensor -Filter "SensorType='Temperature'" | ForEach-Object { @{ n = [string]$_.Name; id = [string]$_.Identifier; p = [string]$_.Parent; v = $_.Value } }) } }
  catch { $out[$src] = @{ error = [string]$_.Exception.Message; code = [string]$_.Exception.NativeErrorCode; id = [string]$_.FullyQualifiedErrorId } }
}
try { $out['ACPI'] = @{ zones = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature | ForEach-Object { @{ n = [string]$_.InstanceName; t = $_.CurrentTemperature } }) } }
catch { $out['ACPI'] = @{ error = [string]$_.Exception.Message; code = [string]$_.Exception.NativeErrorCode; id = [string]$_.FullyQualifiedErrorId } }
$out | ConvertTo-Json -Depth 5 -Compress
"""


def powershell(run, script, timeout=60):
    """Runs a fixed script (never user input) and returns its JSON. -EncodedCommand: no quoting, no execution policy."""
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    rc, out, err = run("powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc,
                       timeout=timeout)
    if rc != 0:
        raise RuntimeError(err or f"powershell rc={rc}")
    return json.loads(out.lstrip("\ufeff").strip() or "null")


# ---- Windows Firewall evaluation (pure, tested with fixtures) -----------------------------------------------------------


def expand(path, env):
    """'%SystemRoot%\\system32\\svchost.exe' -> 'c:\\windows\\system32\\svchost.exe' (lower case, backslashes)."""
    p = re.sub(r"%([^%]+)%", lambda m: env.get(m.group(1).upper(), m.group(0)), path or "")
    return ntpath.normpath(p.replace("/", "\\")).lower() if p else ""


def port_match(spec, port):
    """True/False, or None when the rule names ports by keyword (RPC, Teredo...) that cannot be resolved here."""
    spec = (spec or "").strip()
    if spec in ("", "*"):
        return True
    unknown = False
    for tok in (t.strip().lower() for t in spec.split(",") if t.strip()):
        lo, _, hi = tok.partition("-")
        if lo.isdigit() and (hi.isdigit() or not hi):
            if int(lo) <= port <= int(hi or lo):
                return True
        elif tok in PORT_KEYWORDS:
            if port in PORT_KEYWORDS[tok]:
                return True
        else:
            unknown = True
    return None if unknown else False


TAILNET_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def ip_or_none(text):
    try:
        return ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return None


def tailnet_addrs(fw):
    """The tailnet addresses the interface named Tailscale really has. The range alone proves nothing: 100.64.0.0/10 is
    carrier-grade NAT too, and an ISP or another VPN may hand it out."""
    found = (ip_or_none(a) for a in (fw or {}).get("tailnet") or [])
    return frozenset(ip for ip in found if ip and any(ip in n for n in TAILNET_NETS if n.version == ip.version))


def tailnet_only(r, mine):
    """True when an ALLOW rule is bound to nothing but the tailnet: local addresses that are all our own Tailscale
    addresses (`Tailscale-In`), and/or the interface named Tailscale. Anything else: False, and the rule is judged as before."""
    la = (r.get("la") or "*").strip()
    ifs = (r.get("ifs") or "").strip().lower()
    if r.get("a") != 1 or not mine or (la == "*" and not ifs) or ifs not in ("", "tailscale"):
        return False
    if la == "*":
        return True
    for token in la.split(","):
        try:
            net = ipaddress.ip_network(token.strip(), strict=False)
        except ValueError:
            return False
        if net.num_addresses != 1 or net.network_address not in mine:
            return False
    return True


def rule_match(r, l, svc_pids, env, tail=frozenset()):
    """Does an enabled inbound rule apply to listener l ({'proto','port','pid','path','token'})? True/False/None (= cannot tell).

    Rules with an owner or an app package are the ones Windows creates for Store apps: they apply only inside that app's
    AppContainer, never to a desktop program or a service (the package SID is not always readable, so it is not compared)."""
    pr = r.get("pr", 256)
    if pr != 256 and pr != {"tcp": 6, "udp": 17}.get(l["proto"]):
        return False
    if (r.get("g") or "").lower() in IFACE_ONLY_GROUPS:
        return False
    if (r.get("g") or "").lower() in IFACE_UNSURE_GROUPS:
        return None if rule_match(dict(r, g=""), l, svc_pids, env, tail) is not False else False
    if r.get("pkg") or r.get("owner"):
        tok = l.get("token")
        if tok is None:  # token unreadable (protected process): a program outside the Store app folders is not a Store app
            path = (l.get("path") or "").lower()
            return None if not path or "\\windowsapps\\" in path or "\\systemapps\\" in path else False
        if not tok.get("appcontainer") or (r.get("owner") and r["owner"] != tok.get("user")):
            return False
        return None  # an AppContainer of that user: maybe this very app, maybe another one
    verdicts = [port_match(r.get("lp"), l["port"]) if pr != 256 else True]
    app = (r.get("app") or "").strip()
    if app and app != "*":
        if app.lower() == "system":
            verdicts.append(l.get("pid") == 4)
        elif not l.get("path"):
            verdicts.append(None)
        else:
            verdicts.append(expand(app, env) == expand(l["path"], env))
    svc = (r.get("svc") or "").strip()
    if svc:
        if svc == "*" or not svc_pids:  # any service / the list of running services could not be read
            verdicts.append(None)
        else:  # a service that is not running has no process: its rule cannot be about this socket
            verdicts.append(l.get("pid") in (svc_pids.get(svc.lower()) or ()))
    # bound to a local address, an interface (type), authenticated peers or IPsec: cannot be resolved for "the LAN"
    # (`tail` is given for a rule bound to the tailnet only: that binding is understood, and it is not about a LAN socket)
    bound = not tail and ((r.get("la") or "*") != "*" or r.get("ifs"))
    if bound or (r.get("it") or "All") != "All" or r.get("auth") or r.get("sf"):
        verdicts.append(None)
    addr = l.get("addr") or ""
    if tail and addr not in ("", "0.0.0.0", "::") and ip_or_none(addr) not in tail:
        verdicts.append(False)
    if False in verdicts:
        return False
    return None if None in verdicts else True


def profile_verdict(prof, bit, name, rules, l, svc_pids, env, mine=frozenset()):
    if not prof.get("enabled", True):
        return "nofw", f"firewall off ({name})"
    if prof.get("block_all"):
        return "blocked", f"block all incoming ({name})"
    if prof.get("inbound") == 1:
        return "open", f"default allow ({name})"
    blocked, allow_any, allow_some, block_some, unknown, tailnet = None, None, [], [], None, None
    for r in rules:
        pf = r.get("pf", 0x7FFFFFFF)
        if not pf & bit:
            continue
        tail = mine if tailnet_only(r, mine) else frozenset()
        m = rule_match(r, l, svc_pids, env, tail)
        if m is False:
            continue
        if m is None:
            if r.get("a") == 1 and unknown is None:  # an unreadable ALLOW might open it; an unreadable BLOCK cannot make it worse
                unknown = r
            continue
        if tail:  # lets in the tailnet and nobody else: kept apart, so it never stands in for another rule
            tailnet = tailnet or r
            continue
        everyone = (r.get("ra") or "*") in ("*", "LocalSubnet")
        if r.get("a") == 0:
            if everyone:
                blocked = blocked or r
            else:
                block_some.append(r["ra"])
        elif everyone:
            allow_any = allow_any or r
        else:
            allow_some.append(r["ra"])
    if blocked:
        return "blocked", f"rule \"{blocked.get('n', '?')}\" blocks it ({name})"
    if allow_any:
        if block_some:
            return "filtered", "open except " + ", ".join(block_some)[:24]
        return "open", f"rule \"{allow_any.get('n', '?')}\" ({name})"
    if allow_some:
        return "filtered", "only " + ", ".join(dict.fromkeys(allow_some))[:30]
    if unknown:
        return "unknown", f"rule \"{unknown.get('n', '?')}\" not understood ({name})"
    if tailnet:  # after every other possibility: an unreadable or wider ALLOW must not be hidden by it
        return "tailnet", f"rule \"{tailnet.get('n', '?')}\" ({name})"
    return "blocked", f"default block ({name})"


def fw_verdict(fw, l, svc_pids, env=None):
    """(state, note) for one listener, over every active profile (the most exposed wins)."""
    env = env if env is not None else {k.upper(): v for k, v in os.environ.items()}
    if not fw:
        return "unknown", "firewall unreadable"
    current = fw.get("current") or 0
    active = [(b, n) for b, n in PROFILES if current & b] or list(PROFILES)  # unknown network profile: consider all
    best, states = None, set()
    for bit, name in active:
        v = profile_verdict((fw.get("profiles") or {}).get(str(bit), {}), bit, name, fw.get("rules") or [], l, svc_pids, env, tailnet_addrs(fw))
        states.add(v[0])
        if best is None or EXPOSED[v[0]] > EXPOSED[best[0]]:
            best = v
    if best[0] == "filtered" and "tailnet" in states:  # LAN filtered here, tailnet wide open there: no single word for both
        return "unknown", "profiles disagree on who gets in"
    if fw.get("policy") and best[0] in ("blocked", "tailnet", "filtered"):
        return "unknown", "group policy rules not read"
    return best


def service_pids(fw):
    out = {}
    for s in (fw or {}).get("services") or []:
        out.setdefault(str(s.get("n", "")).lower(), set()).add(s.get("pid"))
    return out


def fw_summary(fw):
    """What the FIREWALL section shows: per-profile state, active profiles and networks, rule counts, policy."""
    current = fw.get("current") or 0
    profiles = {name: dict((fw.get("profiles") or {}).get(str(bit), {}), active=bool(current & bit)) for bit, name in PROFILES}
    rules = fw.get("rules") or []
    return {"kind": "windows", "name": "Windows Firewall", "profiles": profiles,
            "off": [n for n, p in profiles.items() if p.get("active") and not p.get("enabled", True)],
            "networks": [{"alias": x.get("alias", "?"), "category": x.get("cat", "?")} for x in fw.get("networks") or []],
            "allow_rules": sum(r.get("a") == 1 for r in rules), "block_rules": sum(r.get("a") == 0 for r in rules),
            "policy": bool(fw.get("policy"))}


# ---- sections ----------------------------------------------------------------------------------------------------------


def proc_name(path, pid, svc_by_pid):
    """'C:\\...\\svchost.exe' + the service it hosts -> 'svchost/Dnscache'; 'C:\\...\\sshd.exe' -> 'sshd'."""
    if pid == 4:
        return "System"
    base = ntpath.basename(path or "")
    base = base[:-4] if base.lower().endswith(".exe") else base
    if base.lower() == "svchost" and svc_by_pid.get(pid):
        return f"svchost/{sorted(svc_by_pid[pid])[0]}"
    return base


def listeners_from(tcp, udp, images, fw, env=None, tokens=None):
    """Raw socket tables -> [{'proto','addr','port','proc','fw'}] like the Linux `ss` rows, plus the firewall verdict."""
    tokens = tokens or {}
    svc_pids = service_pids(fw)
    svc_by_pid = {}
    for name, pids in svc_pids.items():
        for p in pids:
            svc_by_pid.setdefault(p, set()).add(name)
    out, seen = [], set()
    socks = [("tcp", s) for s in tcp if s["state"] == 2] + [("udp", s) for s in udp if s["port"] < DYNAMIC_UDP]
    for proto, s in socks:
        key = (proto, s["addr"], s["port"])
        if key in seen:
            continue
        seen.add(key)
        path = images.get(s["pid"], "")
        lst = {"proto": proto, "addr": s["addr"], "port": s["port"], "pid": s["pid"], "path": path, "token": tokens.get(s["pid"])}
        state, note = fw_verdict(fw, lst, svc_pids, env) if fw else ("unknown", "firewall unreadable")
        out.append({"proto": proto, "addr": s["addr"], "port": s["port"], "proc": proc_name(path, s["pid"], svc_by_pid),
                    "fw": [state, note]})
    return out


def images_of(pids):
    return {p: winapi.process_image(p) for p in set(pids)}


def listeners(fw):
    tcp, udp = winapi.tcp_table(), winapi.udp_table()
    pids = {s["pid"] for s in tcp + udp}
    return listeners_from(tcp, udp, images_of(pids), fw, tokens={p: winapi.process_token(p) for p in pids})


def established():
    """ESTABLISHED TCP connections with the owning process: [{'l_addr','l_port','p_addr','p_port','proc'}]."""
    rows = [s for s in winapi.tcp_table() if s["state"] == winapi.TCP_ESTABLISHED]
    images = images_of([s["pid"] for s in rows])
    return [{"l_addr": s["addr"], "l_port": s["port"], "p_addr": s["raddr"], "p_port": s["rport"],
             "proc": proc_name(images.get(s["pid"], ""), s["pid"], {})} for s in rows]


def local_addrs():
    try:
        return {ai[4][0].split("%")[0] for ai in socket.getaddrinfo(socket.gethostname(), None)}
    except OSError:
        return set()


def journal_from_events(events, cap=500):
    """System event log entries (Level 1 critical, 2 error, 3 warning) -> the shape of the Linux journal summary."""
    idents, err, warn = {}, 0, 0
    for e in events or []:
        pr = {1: 2, 2: 3}.get(e.get("l"), 4)  # syslog priorities: 2 crit, 3 err, 4 warning
        err, warn = (err + 1, warn) if pr <= 3 else (err, warn + 1)
        x = idents.setdefault(e.get("p") or "?", {"n": 0, "pr": 7, "last": ""})
        x["n"] += 1
        x["pr"] = min(x["pr"], pr)
        x["last"] = x["last"] or str(e.get("m") or "")[:120]  # newest first: keep the most recent message
    top = sorted(({"id": k, **v} for k, v in idents.items()), key=lambda x: (x["pr"], -x["n"]))[:10]
    return {"err": err, "warn": warn, "capped": len(events or []) >= cap, "top": top}


def boot_sections(data):
    """PowerShell boot JSON -> {'btime', 'analyze', 'failed', 'deps', 'enabled', 'journal'} (analyze None when not recorded).

    deps: failed service -> the services that depend on it (DependentServices); a service whose list could not be read
    has no key (unknown, not "none")."""
    svcs = data.get("services") or []
    # Automatic services that stopped with an error. 1077 = never started since boot (trigger/delayed start): not a failure.
    failed = sorted(s["n"] for s in svcs if s.get("s") == "Stopped" and s.get("e") not in (0, 1077, None))
    enabled = [{"unit": s["n"], "state": "active" if s.get("s") == "Running" else "failed" if s["n"] in failed else "inactive"}
               for s in sorted(svcs, key=lambda s: s["n"].lower())]
    perf = data.get("perf")
    analyze = None
    if perf and perf.get("total"):
        parts = {"main path": perf.get("main", 0) / 1000, "post boot": perf.get("post", 0) / 1000}
        analyze = {"parts": {k: v for k, v in parts.items() if v > 0}, "total": perf["total"] / 1000}
    raw = data.get("deps") if isinstance(data.get("deps"), dict) else {}
    deps = {n: ([v] if isinstance(v, str) else [str(x) for x in v or []])[:20] for n, v in raw.items() if n in failed}
    return {"btime": int(data.get("boot") or time.time()), "analyze": analyze, "failed": failed, "deps": deps, "enabled": enabled,
            "journal": journal_from_events(data.get("events"))}


# ---- history: warnings and errors of the System and Application logs since the last look -------------------------------------
# The script is fixed text; the only variable parts are two integers (the last RecordId seen in each log), formatted with %d.
# Per event it reads Id, ProviderName, LogName, RecordId, TimeCreated, Level and, for the few ids whose first insertion string
# is a name (application, service), that one string. The message text (localised, may hold user names and paths) is never
# read. The first look (no cursor) takes the last hour; a cursor above the newest record (the log was cleared) starts again.

HISTORY_FIRST_S = 3600
HISTORY_MAX_EVENTS = 2000
PS_EVENTS_BODY = r"""
$known = 1000, 1002, 7000, 7001, 7009, 7023, 7024, 7031, 7034
$res = @{}
$errs = @{}
foreach ($log in 'System', 'Application') {
  $last = [int64]$cur[$log]
  $max = [int64]0
  $rows = @()
  try {
    try { $max = [int64](Get-WinEvent -LogName $log -MaxEvents 1 -ErrorAction Stop).RecordId } catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw } }
    if ($last -gt $max) { $last = [int64]0 }
    if ($last -gt 0) { $xp = "*[System[(Level=1 or Level=2 or Level=3) and EventRecordID > $last and EventRecordID <= $max]]" }
    else { $xp = "*[System[(Level=1 or Level=2 or Level=3) and TimeCreated[timediff(@SystemTime) <= $($first * 1000)]]]" }
    if ($max -gt $last) {
      $ev = @()
      try { $ev = @(Get-WinEvent -LogName $log -FilterXPath $xp -MaxEvents %(max)d -ErrorAction Stop) } catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw } }
      foreach ($e in $ev) {
        $a0 = $null
        if ($known -contains [int]$e.Id) { $p = $e.Properties; if ($p -and $p.Count -gt 0) { $a0 = [string]$p[0].Value } }
        $t = [int64]0
        if ($e.TimeCreated) { $t = ([DateTimeOffset]$e.TimeCreated).ToUnixTimeSeconds() }
        $rows += @{ Id = [int]$e.Id; ProviderName = [string]$e.ProviderName; LogName = [string]$e.LogName; RecordId = [int64]$e.RecordId; TimeCreated = $t; Level = [int]$e.Level; Arg0 = $a0 }
      }
    }
  } catch { $errs[$log] = [string]$_.FullyQualifiedErrorId }
  $res[$log] = @{ max = $max; events = @($rows) }
}
@{ logs = $res; errors = $errs } | ConvertTo-Json -Depth 6 -Compress
""" % {"max": HISTORY_MAX_EVENTS}


def events_script(cursors=None, first_s=HISTORY_FIRST_S):
    """The PowerShell script for powershell(): cursors = {'System': last RecordId, 'Application': last RecordId} (0 or missing:
    the first look). Only integers are put into the text."""
    cur = cursors or {}
    return PS_PRELUDE + "$cur = @{ System = %d; Application = %d }\n$first = %d\n" % (
        max(0, int(cur.get("System") or 0)), max(0, int(cur.get("Application") or 0)), int(first_s)) + PS_EVENTS_BODY


# What each event means. ProviderName is the registered source name: it is not translated, unlike the message.
SERVICE_CRASH = {7031, 7034}                         # Service Control Manager: a service terminated unexpectedly
SERVICE_FAILED = {7000, 7001, 7009, 7023, 7024}      # ... failed to start / a dependency failed / timeout / error
DISK_IDS = {7, 11, 51, 153}                          # disk: bad block, controller error, paging error, I/O retried
NTFS_IDS = {55, 140}                                 # Ntfs: file system structure corrupt, log flush failed
LEVEL_ERR = (1, 2)                                   # Critical, Error: also kept as a log template


def _name(v, fallback="(unknown)"):
    import history
    return history.clean(v) or fallback


def classify_event(e):
    """One event dict (as the script returns it) -> (kind, subject, detail) or None. Details are fixed words or
    '<provider> <id>': never message text."""
    import history
    try:
        eid, prov = int(e.get("Id")), history.clean(e.get("ProviderName"))
    except (TypeError, ValueError):
        return None
    arg = e.get("Arg0")
    if eid == 1000 and prov == "Application Error":
        return "crash", _name(arg), "Application Error 1000"
    if eid == 1002 and prov == "Application Hang":
        return "hang", _name(arg), "Application Hang 1002"
    if prov == "Service Control Manager":
        if eid in SERVICE_CRASH:
            return "crash", _name(arg), "Service Control Manager %d" % eid
        if eid in SERVICE_FAILED:
            return "service_failed", _name(arg), "Service Control Manager %d" % eid
    if eid == 41 and prov.endswith("Kernel-Power"):
        return "unexpected_shutdown", "system", "Kernel-Power 41"
    if "WHEA-Logger" in prov:
        return "hw_error", "WHEA", "%s %d" % (prov[:48], eid)
    low = prov.lower()
    if eid == 4101 and low == "display":  # the display driver stopped responding and was reset (TDR)
        return "hw_error", "display", "Display 4101"
    if (low == "disk" and eid in DISK_IDS) or ((low == "ntfs" or low.endswith("-ntfs")) and eid in NTFS_IDS):
        return "hw_error", "disk", "%s %d" % (prov[:48], eid)
    if eid == 6008 and low == "eventlog":  # the previous shutdown was unexpected
        return "unexpected_shutdown", "system", "EventLog 6008"
    if eid == 1001 and low in ("bugcheck", "microsoft-windows-wer-systemerrorreporting"):  # the machine restarted after a blue screen
        return "unexpected_shutdown", "system", "BugCheck 1001"
    if eid == 2004 and prov.endswith("Resource-Exhaustion-Detector"):
        return "oom", "low virtual memory", "Resource-Exhaustion-Detector 2004"
    return None


# Restart pending (registry only: no PowerShell). Each signal is (name shown, HKLM key, value | None = the key's existence).
REBOOT_SIGNALS = (
    ("Windows Update", r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired", None),
    ("servicing", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending", None),
    ("files to replace", r"SYSTEM\CurrentControlSet\Control\Session Manager", "PendingFileRenameOperations"),
)


def reboot_pending(reg=None):
    """{'flag': True | False | None, 'sources': [names of the signals that say yes]} from the registry (`reg` = the winreg module, injected
    by tests). A signal that cannot be read (access denied, odd type) is unknown, never a no: flag is None when none says yes and one
    could not be read. Key names and the value's emptiness only: no value content is kept."""
    if reg is None:
        import winreg as reg
    yes, unknown = [], False
    for name, path, value in REBOOT_SIGNALS:
        try:
            with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, path, 0, reg.KEY_READ | reg.KEY_WOW64_64KEY) as k:
                if value is None:
                    yes.append(name)
                else:
                    data = reg.QueryValueEx(k, value)[0]  # REG_MULTI_SZ: a list of strings
                    if any(isinstance(s, str) and s for s in data) if isinstance(data, (list, tuple)) else bool(data):
                        yes.append(name)
        except FileNotFoundError:  # no key / no value: that signal is off
            continue
        except (OSError, ValueError):
            unknown = True
    return {"flag": True if yes else None if unknown else False, "sources": yes}


def parse_events(data, now=None):
    """The script's JSON -> {'events': [...], 'logs': [...], 'cursors': {log: newest RecordId}, 'errors': {log: id}}.
    events are history.merge_events() rows (source 'eventlog'); logs are the Level 1-2 events as '<provider> <id>' templates.
    A log that failed has no cursor: it is read again next time."""
    import history
    now = int(now if now is not None else time.time())
    events, logs, cursors, errors = [], [], {}, {}
    data = data if isinstance(data, dict) else {}
    errs = data.get("errors") if isinstance(data.get("errors"), dict) else {}
    for log, entry in (data.get("logs") if isinstance(data.get("logs"), dict) else {}).items():
        if log in errs or not isinstance(entry, dict):
            errors[str(log)[:32]] = history.clean(errs.get(log) or "unreadable", 80)
            continue
        try:
            cursors[log] = int(entry.get("max") or 0)
        except (TypeError, ValueError):
            continue
        rows = entry.get("events")
        for e in [rows] if isinstance(rows, dict) else rows or []:
            if not isinstance(e, dict):
                continue
            try:
                ts = int(e.get("TimeCreated") or now)
                eid, level = int(e.get("Id")), int(e.get("Level") or 0)
            except (TypeError, ValueError):
                continue
            c = classify_event(e)
            if c:
                events.append({"ts": ts, "kind": c[0], "subject": c[1], "detail": c[2], "source": "eventlog", "n": 1})
            prov = history.clean(e.get("ProviderName"))
            if level in LEVEL_ERR and prov:
                logs.append({"ts": ts, "source": "eventlog", "unit": prov, "template": "%s %d" % (prov, eid)})
    for log, why in errs.items():
        errors.setdefault(str(log)[:32], history.clean(why, 80))
    return {"events": history.merge_events(events), "logs": logs, "cursors": cursors, "errors": errors}

# ---- CPU sensors (sensors.json; pure, tested with fixtures) -------------------------------------------------------------

HWMON = ("LibreHardwareMonitor", "OpenHardwareMonitor")  # best first; then ACPI
# WMI answers that mean "this machine / this tool does not provide it": NativeErrorCode names and their HRESULTs
# (invalid namespace, invalid class, not supported, not found)
WMI_ABSENT = ("invalidnamespace", "invalidclass", "notsupported", "notfound", "0x8004100e", "0x80041010", "0x8004100c", "0x80041002")
CORE_SENSOR = re.compile(r"^(?:CPU )?Core #(\d+)$", re.I)


def wmi_status(entry, key):
    """One source of PS_SENSORS -> (None | 'absent' | short error, its rows)."""
    if not isinstance(entry, dict):
        return "unreadable answer", []
    if entry.get("absent"):
        return "absent", []
    if any(k in entry for k in ("error", "code", "id")):
        code = "{} {}".format(entry.get("code") or "", entry.get("id") or "").strip()
        if any(k in code.lower() for k in WMI_ABSENT):
            return "absent", []
        return (str(entry.get("error") or "").strip() or code or "WMI error")[:120], []
    rows = entry.get(key)
    rows = [rows] if isinstance(rows, dict) else rows  # one object instead of a list of one: be lenient
    if not isinstance(rows, list):
        return "unreadable answer", []
    return None, [r for r in rows if isinstance(r, dict)]


def hwmon_readings(rows):
    """LibreHardwareMonitor / OpenHardwareMonitor temperature sensors -> the CPU's [{'label', 'c', 'role', 'core'}].

    The CPU's own sensors hang under '/intelcpu/N' or '/amdcpu/N': 'CPU Core #3' -> core 3 (numbered from 1, as named),
    'CPU Package' (Intel), else 'Core (Tctl/Tdie)' (AMD) -> package; 'Core Max', 'Core Average', 'CCD1 (Tdie)' are listed
    only. A motherboard sensor named 'CPU' ('/lpc/...') is listed as 'CPU (board)', never the package. 'Distance to TjMax' is a margin, not
    a temperature: skipped. With several CPUs the cores and the package are the first one's; the others' are listed."""
    found = []
    for r in rows:
        name, ident = str(r.get("n") or "").strip(), str(r.get("id") or "")
        parent = str(r.get("p") or "") or ident.rsplit("/", 2)[0]
        if not name or "distance" in name.lower():
            continue
        on_cpu = "cpu" in (parent + " " + ident).lower()
        if on_cpu or re.search(r"\bcpu\b", name, re.I):
            found.append((parent if on_cpu else None, name, r.get("v")))
    cpus = sorted({p for p, _, _ in found if p})
    out, package = [], None
    for parent, name, value in sorted(found, key=lambda x: (x[0] is None, cpus.index(x[0]) if x[0] else 0, x[1].lower())):
        label = f"{name} (board)" if parent is None else name if len(cpus) < 2 or parent == cpus[0] else f"{name} (CPU {cpus.index(parent) + 1})"
        x = {"label": label, "c": value, "role": None}
        if parent and parent == cpus[0]:
            m = CORE_SENSOR.match(name)
            if m:
                x.update(role="core", core=int(m.group(1)))
            rank = 0 if "package" in name.lower() else 1 if "tctl" in name.lower() else None
            if rank is not None and (package is None or rank < package[0]):
                package = (rank, x)
        out.append(x)
    if package:
        package[1]["role"] = "package"
    return sorted(out, key=lambda x: ({"package": 0, "core": 1}.get(x["role"], 2), x.get("core") or 0))


def acpi_readings(zones):
    """MSAcpi_ThermalZoneTemperature (tenths of kelvin) -> [{'label': 'ACPI <zone>', 'c', 'role'}]. A thermal zone is a
    place on the board, not a core: it is the package only when it is the only zone (with several, which one is the CPU
    is not known)."""
    out = []
    for z in zones:
        t = z.get("t")
        c = t / 10.0 - 273.15 if isinstance(t, (int, float)) and not isinstance(t, bool) else None
        out.append({"label": "ACPI " + (str(z.get("n") or "").split("\\")[-1] or "zone"), "c": c, "role": None})
    if len(out) == 1:
        out[0]["role"] = "package"
    return out


def sensor_sources(data):
    """PS_SENSORS JSON -> [(source, status, readings)], best first: LibreHardwareMonitor, OpenHardwareMonitor, ACPI.

    status None = read (readings to validate), 'absent' = not installed or not provided by this machine, else a short
    error. A hardware monitor that is installed but shows no CPU temperature is an error (said, not hidden)."""
    if not isinstance(data, dict):
        raise ValueError("unreadable answer from PowerShell")
    out = []
    for src in HWMON:
        status, rows = wmi_status(data.get(src), "sensors")
        readings = hwmon_readings(rows) if status is None else []
        out.append((src, "no CPU temperature sensor" if status is None and not readings else status, readings))
    status, zones = wmi_status(data.get("ACPI"), "zones")
    out.append(("ACPI", "absent" if status is None and not zones else status, acpi_readings(zones)))
    return out


# ---- [posture] (opt-in): registry reads only, no PowerShell ------------------------------------------------------------------------

POSTURE_KEYS = {  # check -> (key under HKLM, value)
    "secure-boot": (r"SYSTEM\CurrentControlSet\Control\SecureBoot\State", "UEFISecureBootEnabled"),
    "rdp-deny": (r"SYSTEM\CurrentControlSet\Control\Terminal Server", "fDenyTSConnections"),
    "rdp-nla": (r"SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp", "UserAuthentication"),
    "rdp-deny-policy": (r"SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services", "fDenyTSConnections"),  # Group Policy wins over the local keys
    "rdp-nla-policy": (r"SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services", "UserAuthentication"),
    "smb1": (r"SYSTEM\CurrentControlSet\Services\LanmanServer\Parameters", "SMB1"),
    "smb1-driver": (r"SYSTEM\CurrentControlSet\Services\mrxsmb10", "Start"),  # the SMB1 server driver service
}
NOKEY = "nokey"


def reg_dword(winreg, which, keymissing=None):
    """A DWORD of HKLM (64-bit view) -> int; None when the key or the value does not exist (keymissing, if given, is returned when the KEY
    does not exist). Any other failure (access, a value of another type) raises: the check is then unknown, never ok."""
    key, name = POSTURE_KEYS[which]
    opened = False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            opened = True
            v, kind = winreg.QueryValueEx(k, name)
    except FileNotFoundError:
        return None if opened else keymissing
    if kind != winreg.REG_DWORD or isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("not a DWORD")
    return v


def _smb1(winreg):
    """SMB1 value: 0 ok, 1 fail. Missing: the old default may be on, so the server driver decides: no mrxsmb10 key or Start 4 (disabled) ok,
    Start 0-3 fail, anything else unknown."""
    v = reg_dword(winreg, "smb1")
    if v in (0, 1):
        return "ok" if v == 0 else "fail"
    if v is not None:
        return "unknown"
    start = reg_dword(winreg, "smb1-driver", keymissing=NOKEY)
    return "ok" if start in (NOKEY, 4) else "fail" if start in (0, 1, 2, 3) else "unknown"


def _rdp(winreg):
    """Group Policy first, per value; a value it does not set falls back to the local key. NLA is a fail only with RDP on and NLA 0."""
    deny = reg_dword(winreg, "rdp-deny-policy")
    deny = reg_dword(winreg, "rdp-deny") if deny is None else deny
    if deny is None:
        return "unknown"
    if deny != 0:  # RDP connections are denied: NLA is moot
        return "ok"
    nla = reg_dword(winreg, "rdp-nla-policy")
    nla = reg_dword(winreg, "rdp-nla") if nla is None else nla
    return "unknown" if nla is None else "fail" if nla == 0 else "ok" if nla == 1 else "unknown"


def posture(winreg, wanted):
    """{check: "ok" | "fail" | "unknown"} for the wanted checks. A missing Secure Boot value (legacy BIOS) is unknown; see _rdp and _smb1."""
    out = {}
    for check in wanted:
        try:
            if check == "secure-boot":
                v = reg_dword(winreg, "secure-boot")
                out[check] = "fail" if v == 0 else "ok" if v == 1 else "unknown"
            elif check == "rdp-nla":
                out[check] = _rdp(winreg)
            elif check == "smb1":
                out[check] = _smb1(winreg)
        except (OSError, ValueError):
            out[check] = "unknown"
    return out
