"""The Applications page's model (stdlib only, Python 3.8+): the catalog (apps.ini), who the visitor is, the listeners nobody described,
and whether there is something to open.

apps.ini sits beside config.ini and is the administrator's. A URL is never read from it or from the collector: this module composes every one
(http or https, a validated host, a port, a validated path). Nothing here contacts an app. Reach comes from exposure.py's rows."""
import configparser
import ipaddress
import os
import re
import time
from urllib.parse import urlsplit

import cards
import exposure
import hostdata
import nuc_config
from ui import safe

FILE = "apps.ini"
MAX_CHARS = 65536  # of apps.ini: a longer file is refused whole, never read cut
SKEW_S = 60        # a collector's time this far ahead of ours is not "now"
KEYS = ("description", "port", "scheme", "path", "how", "web")
# a name (labels of letters, digits, '-', '_'): what a Host header or [apps] *_host may say besides an IP address
NAME_RE = re.compile(r"(?=.{1,253}\Z)[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*")
HOST_RE = re.compile(r"(?:\[([0-9a-f:.]+)\]|([a-z0-9_.-]+))(?::[0-9]{1,5})?")
PATH_RE = re.compile(r"/(?!/)[A-Za-z0-9._~%!$&()*+,;=:?#/-]{0,199}")
LAN_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")]


def catalog_path():
    return os.path.join(os.path.dirname(os.path.abspath(nuc_config.config_path())), FILE)


def parse_catalog(text):
    """The text of apps.ini -> (entries, hosts, warnings). A wrong entry is skipped and said; a file that is not INI gives nothing."""
    # no inline comments: a description may hold '#' and ';'. No default section: [DEFAULT] is one more unknown section, inherited by none
    cp = configparser.ConfigParser(interpolation=None, strict=False, default_section="\0")
    try:
        cp.read_string(_keep_duplicates(text))
    except configparser.Error as e:
        return [], {}, ["%s cannot be read: %s" % (FILE, safe(str(e))[:200])]
    entries, hosts, warn = [], {}, []
    for section in cp.sections():
        if section == "apps":
            for key, value in cp.items(section):
                kind = {"tailscale_host": "tailscale", "lan_host": "lan"}.get(key)
                value = value.strip().lower()
                if kind and value and (NAME_RE.fullmatch(value) or _ip(value)):
                    hosts[kind] = value
                elif value or not kind:
                    warn.append("[apps] %s: not a host name or address, or an unknown key: ignored" % safe(key)[:40])
            continue
        name = safe(section[4:]).strip()[:60] if section.startswith("app:") else ""
        if not name:
            warn.append("[%s]: not [apps] or [app:Name]: ignored" % safe(section)[:60])
            continue
        if any(e["name"] == name for e in entries):
            warn.append("[app:%s] is there twice: the first is kept" % name)
            continue
        try:
            entries.append(_entry(name, dict(cp.items(section))))
        except ValueError as e:
            warn.append("[app:%s] skipped: %s" % (name, e))
    return entries, hosts, warn


def _keep_duplicates(text):
    """A header that comes back gets trailing spaces, so that configparser keeps both sections apart (it would merge them, the later values
    winning, without a word): the names are then the same, and said."""
    seen, out = set(), []
    for line in text.splitlines():
        m = re.match(r"\[(.+)\]", line)
        if m:
            name = m.group(1)
            while name in seen:
                name += " "
            seen.add(name)
            line = "[%s]%s" % (name, line[m.end():])
        out.append(line)
    return "\n".join(out)


def _entry(name, got):
    unknown = sorted(set(got) - set(KEYS))
    if unknown:
        raise ValueError("unknown key '%s'" % safe(unknown[0])[:40])
    port = got.get("port", "").strip()
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) < 65536:
        raise ValueError("port must be a number from 1 to 65535")
    scheme = got.get("scheme", "").strip().lower() or "http"
    if scheme not in ("http", "https"):
        raise ValueError("scheme must be http or https")
    path = got.get("path", "").strip() or "/"
    if not PATH_RE.fullmatch(path):
        raise ValueError("path must start with one '/' and hold no space, '@', quote or backslash")
    web = got.get("web", "").strip().lower() or "yes"
    if web not in configparser.ConfigParser.BOOLEAN_STATES:
        raise ValueError("web must be yes or no")
    text = lambda k: safe(" ".join(got.get(k, "").split()))[:500]  # noqa: E731
    return {"name": name, "description": text("description"), "how": text("how"), "port": int(port), "scheme": scheme, "path": path,
            "web": configparser.ConfigParser.BOOLEAN_STATES[web]}


def load_catalog(path):
    """apps.ini at `path` -> (entries, hosts, warnings). No file: nothing, and nothing to say."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read(MAX_CHARS + 1)
    except FileNotFoundError:
        return [], {}, []
    except (OSError, UnicodeError) as e:
        return [], {}, ["%s cannot be read: %s" % (FILE, safe(getattr(e, "strerror", None) or "not UTF-8"))]
    if len(text) > MAX_CHARS:
        return [], {}, ["%s is longer than %d characters: ignored" % (FILE, MAX_CHARS)]
    return parse_catalog(text)


# ---- who is looking -------------------------------------------------------------------------------------------------------------------

def _ip(text):
    if "%" in text:
        return None
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def request_host(header):
    """The host of a Host header, without brackets and port, lower case; '' unless it is a well formed name or IP address."""
    h = (header or "").lower()
    if h.count(":") > 1 and not h.startswith("["):  # a bare IPv6 address
        return h if _ip(h) else ""
    m = HOST_RE.fullmatch(h)
    if not m:
        return ""
    if m.group(1) is not None:
        return m.group(1) if ":" in m.group(1) and _ip(m.group(1)) else ""
    return m.group(2) if NAME_RE.fullmatch(m.group(2)) else ""


def visitor(header):
    """How the browser reached this page, from its Host header: 'local' | 'tailscale' | 'lan' | None (cannot be told)."""
    host = request_host(header)
    ip = _ip(host)
    if ip is None:
        return "local" if host == "localhost" else "tailscale" if host.endswith(".ts.net") else "lan" if host.endswith(".local") else None
    if ip.is_loopback:
        return "local"
    if ip in exposure.TS4 or ip in exposure.TS6:  # before the LAN: fd7a:115c:a1e0::/48 is inside fc00::/7
        return "tailscale"
    return "lan" if any(ip in n for n in LAN_NETS) else None


def _reaches(addr, ip):
    """Does a socket bound to addr accept a connection to ip? 2 yes, 0 no, 1 not known ('::' may or may not take IPv4 too). The collector's
    words: '*' is both families, '0.0.0.0' IPv4 only; 'lo' is a port Docker publishes on loopback."""
    if addr in ("*", ""):
        return 2
    if addr == "0.0.0.0":
        return 2 if ip.version == 4 else 0
    if addr == "::":
        return 2 if ip.version == 6 else 1
    return 2 if _ip("127.0.0.1" if addr == "lo" else addr) == ip else 0


def _accepts(binds, host):
    """_reaches for the best of the binds and of the addresses `host` stands for (localhost: 127.0.0.1 and ::1); None: a name, which cannot
    be told."""
    ips = [_ip(a) for a in (("127.0.0.1", "::1") if host == "localhost" else (host,))]
    return None if None in ips else max((_reaches(a, ip) for _s, a in binds for ip in ips), default=0)


def _loopback(binds):
    """The loopback address the app really listens on."""
    addrs = sorted("127.0.0.1" if a == "lo" else a for _s, a in binds)
    return next((a for a in ("127.0.0.1", "::1") if a in addrs), addrs[0])


def _same_host(a, b):
    return a == b or (_ip(a) is not None and _ip(a) == _ip(b))


def _url(scheme, host, port, path):
    return "%s://%s:%d%s" % (scheme, "[%s]" % host if ":" in host else host, port, path)


# ---- the apps -------------------------------------------------------------------------------------------------------------------------

def _fresh(state, now, age):
    return isinstance(state, dict) and isinstance(state.get("ts"), (int, float)) and -SKEW_S <= now - state["ts"] <= age


def _port(x):
    return type(x) is int and 0 < x < 65536


def _dicts(x, **need):
    """The dicts of a list that have every key of `need` with a value its test accepts: a bad entry costs itself, never the page."""
    return [d for d in x if isinstance(d, dict) and all(ok(d.get(k)) for k, ok in need.items())] if isinstance(x, list) else []


def _str(x):
    return isinstance(x, str)


def _clean_net(net):
    """The collector's net.json with only the entries exposure.py and this module can read."""
    as_dict = lambda x: x if isinstance(x, dict) else {}  # noqa: E731
    ips = as_dict(as_dict(net.get("ts_peers")).get("self")).get("ips")
    fw = lambda v: v if isinstance(v, list) and len(v) == 2 and all(map(_str, v)) else None  # noqa: E731
    return dict(net, errors=as_dict(net.get("errors")),
                listeners=[dict(x, addr=x["addr"].split("%")[0], fw=fw(x.get("fw")))
                           for x in _dicts(net["listeners"], port=_port, proto=_str, addr=_str, proc=_str)],
                serve=[dict(x, funnel=x.get("funnel") is True) for x in _dicts(net.get("serve"), port=_port, path=_str, target=_str)],
                dbs={"items": _dicts(as_dict(net.get("dbs")).get("items"), name=_str)},
                ts_peers={"self": {"ips": [i for i in ips if _str(i)] if isinstance(ips, list) else []}})


def _clean_cont(cont):
    if not isinstance(cont.get("containers"), list):
        return None
    return dict(cont, containers=[
        dict(c, project=c["project"] if _str(c.get("project")) else "",
             ports=[dict(p, s=p["s"] if _str(p.get("s")) else "*") for p in _dicts(c["ports"], p=_port)])
        for c in _dicts(cont["containers"], name=_str, state=_str, ports=lambda v: isinstance(v, list))])


def _serve_path(mount, target_path, path):
    """The public path under which a Serve handler (mount -> target_path) gives the app's `path`; None if it does not give it."""
    base = target_path.rstrip("/")
    if base and not (path == base or path.startswith((base + "/", base + "?"))):
        return None
    out = mount.rstrip("/") + path[len(base):] or "/"
    return out if mount.startswith("/") and PATH_RE.fullmatch(out) else None


class _Machine:
    """What one reading of the collectors says about a TCP port."""

    def __init__(self, net, cont, console_port=None):
        self.net, self.cont = net, cont
        self.complete = cont is not None and not cont.get("error")  # every container is known: a port none publishes is not Docker's
        self.rows = exposure.exposure_rows(net, cont)
        self.serve = [x for x in net.get("serve") or [] if isinstance(x.get("port"), int)]
        self.served = {x["port"] for x in self.serve}
        self.serve_unknown = "serve" in (net.get("errors") or {})
        me = (net.get("ts_peers") or {}).get("self") or {}
        self.own = {str(ln.get("addr")) for ln in net["listeners"]} | set(me.get("ips") or [])
        self.dbs = {it["name"] for it in (net.get("dbs") or {}).get("items", [])}
        # the console itself behind Funnel: whoever comes by a *.ts.net name may be anybody on the Internet
        self.public = any(sv.get("funnel") and self.local_port(sv) == console_port for sv in self.serve) if console_port else False

    def local_port(self, sv):
        """The port of this machine a Serve handler leads to, or None."""
        t = exposure._target(sv.get("target"))
        return t[1] if t and exposure._local(t[0], self.own) else None

    def binds(self, port):
        """[(bind scope, address)] of what listens on this port; Serve's own tailnet socket is not the app."""
        out = [(exposure.bind_scope(ln["addr"]), ln["addr"]) for ln in self.net["listeners"] if ln["port"] == port and ln["proto"] == "tcp"]
        if not out:  # published by Docker without a listening socket (userland-proxy off)
            out = [(exposure._pub_scope(p), p.get("s") or "*") for ct in (self.cont or {}).get("containers", []) if ct.get("state") == "running"
                   for p in ct.get("ports") or [] if p.get("p") == port]
        return [(s, a) for s, a in out if not (s == "ts" and port in self.served)]

    def container(self, port):
        return next((ct for ct in (self.cont or {}).get("containers", []) if ct.get("state") == "running"
                     and any(p.get("p") == port for p in ct.get("ports") or [])), None)

    def direct(self, port, binds):
        """{'lan': cell, 'ts': cell} (exposure's cells: 1 open, 2 filtered, 3 unknown; 0 or absent: no way in) of the app's own socket."""
        scopes = {s for s, _a in binds}
        rows = [r for r in self.rows if r["port"] == port and r["proto"] == "tcp"]
        best = lambda cells: next((c for c in (1, 2, 3) if c in cells), 0)  # noqa: E731
        lan = best({r["lan"] for r in rows if r["loc"]}) if scopes & {"wild", "lan"} else 0
        ts = best({r["ts"] for r in rows}) if scopes & {"wild", "ts"} and port not in self.served else 0
        return {"lan": lan, "ts": 3 if ts == 1 and self.serve_unknown else ts}

    def mappings(self, port, binds):
        """[(handler, target path)] of the Serve/Funnel handlers that lead to what listens here."""
        out = []
        for sv in self.serve:
            if self.local_port(sv) != port:
                continue
            to = exposure._target(sv.get("target"))[0]
            if _accepts(binds, "localhost" if _ip(to) and _ip(to).is_unspecified else to):
                target = str(sv.get("target"))
                out.append((sv, urlsplit(target).path if "://" in target else ""))
        return sorted(out, key=lambda x: (x[0].get("path") == "tcp", x[0]["port"], str(x[0].get("path"))))

    def listable(self, r):
        """An exposure row that may be listed as an app nobody described: webapp_rows' rule, for one row."""
        return not (r["proto"] != "tcp" or r["port"] in exposure.SENSITIVE or r["port"] == 22 or r["name"] in exposure.INFRA_PROCS
                    or r["name"].startswith("svchost/") or r["name"] in self.dbs or r["name"] == "?")


def _app(e, state, detected=False, process="", project=""):
    return {"name": e["name"], "description": e["description"], "how": e["how"], "ports": [e["port"]], "state": state, "access": [],
            "button": None, "why": "", "ssh": None, "detected": detected, "process": process, "project": project}


PUBLIC_WHY = ("The console itself is published with Tailscale Funnel, so this visitor may be anybody on the Internet: only what Funnel "
              "publishes too is offered.")
TOKEN_WHY = ("No Open button: this address has the console's host name, and the browser would send the app the console's access cookie "
             "(a cookie does not tell ports apart; typing the address in this browser sends it too). Address: %s")


def _describe(m, e, kind, host, hosts, detected=False, **kw):
    """One app on a machine whose listeners are known: its state, how it can be reached, what this visitor can open."""
    port, web = e["port"], e["web"]
    binds = m.binds(port)
    if not binds:  # without the containers a published port may be invisible: not known to be down
        return _app(e, "unknown" if not m.complete and nuc_config.current()["features"].get("containers", True) else "down", detected, **kw)
    app = _app(e, "up", detected, **kw)
    scopes = {s for s, _a in binds}
    way, maps = m.direct(port, binds), m.mappings(port, binds)
    host_of = lambda k: (hosts.get(k) or (host if kind == k else ""))  # noqa: E731

    def address(k, scheme, p, path):
        h = host_of(k)
        if not h:
            return "port %d" % p
        return _url(scheme, h, p, path) if web else "%s port %d" % (h, p)
    mine = {k: [b for b in binds if b[0] in ("wild", k)] for k in ("lan", "ts")}  # the sockets a way in could use
    public = m.public and kind == "tailscale"
    for k, label in (("ts", "Tailscale"), ("lan", "Local network")):
        h = host_of("tailscale" if k == "ts" else k)
        if way[k] and _accepts(mine[k], h) == 0:  # an address nothing listens on is never claimed
            line = "Listens on %s, port %d" % (", ".join(sorted({a for _s, a in mine[k]})), port)
            app["access"] += [] if line in app["access"] else [line]
        elif way[k]:
            note = {1: "", 2: " (the firewall lets only some sources in)", 3: " (not verified)"}[way[k]]
            app["access"].append("%s: %s%s" % (label, address("tailscale" if k == "ts" else k, e["scheme"], port, e["path"]), note))
    button = None  # (href, verified)
    for sv, target_path in maps:
        tcp = sv.get("path") == "tcp"
        path = e["path"] if tcp else _serve_path(str(sv.get("path")), target_path, e["path"])
        if path is None:
            continue
        tls = tcp and bool(sv.get("terminate_tls"))
        scheme = "https" if tls or not tcp else e["scheme"]
        app["access"].append("Tailscale Serve (%s): %s%s" % ("TCP" if tcp else "HTTPS", address("tailscale", scheme, sv["port"], path),
                             ", also public on the Internet (Tailscale Funnel)" if sv.get("funnel") else ""))
        if kind == "tailscale" and button is None and (sv.get("funnel") or not public):
            h = hosts.get(kind) or host
            # the certificate of Serve's HTTPS and of a TLS-terminated forward is for the *.ts.net name; an app under a sub-path may not
            # work there; a plain forward of an http app is not told apart from a TLS-terminated one by an older collector
            sure = (scheme == "https" and (not tcp or tls or e["scheme"] == "https") and (h.endswith(".ts.net") or (tcp and not tls))
                    and (tcp or (sv.get("path") == "/" and target_path in ("", "/"))))
            button = (_url(scheme, h, sv["port"], path), sure and not public)
    if not app["access"]:
        app["access"].append("This machine only: %s" % (_url(e["scheme"], _loopback(binds), port, e["path"]) if web else "port %d" % port)
                             if scopes == {"lo"} else "No way in from the network was found (blocked, or not determinable)")
    if kind == "local":
        got = _accepts(binds, host)
        if got:
            button = (_url(e["scheme"], host, port, e["path"]), got == 2)
    elif kind in ("lan", "tailscale") and not public:
        k = "ts" if kind == "tailscale" else "lan"
        h = hosts.get(kind) or host
        got = _accepts(mine[k], h)  # None: a name, which says nothing about an app bound to one address
        if way[k] and got != 0:
            sure = way[k] == 1 and (got == 2 if got is not None else any(s == "wild" for s, _a in mine[k]))
            button = (_url(e["scheme"], h, port, e["path"]), sure)
    if not web:
        app["why"] = "Not a web app: nothing to open in a browser."
    elif button:
        app["button"] = {"href": button[0], "label": "Open" if button[1] and not detected else "Open (unverified)"}
    elif public:
        app["why"] = PUBLIC_WHY
    else:
        app["why"] = "Not reachable the way this browser came in." if kind else "How this browser came in cannot be told: no Open button."
    if scopes == {"lo"} and kind != "local" and not app["button"]:
        target = _loopback(binds)
        target = "[%s]" % target if ":" in target else target
        app["ssh"] = "ssh -L %d:%s:%d <user>@%s" % (port, target, port, host_of(kind) if kind else "<host>")
    return app


def _detected(m, catalog_ports, kind, host, hosts):
    """The apps nobody described: webapp_rows' listeners outside the catalog, and the local backends of Serve."""
    names, relays = {}, []  # port -> name; Serve rows that lead somewhere else than a port of this machine
    by_port = {}
    for r in m.rows:
        if m.listable(r) and not r["name"].startswith(("serve ", "funnel ")):
            by_port.setdefault(r["port"], r["name"])
    for w in exposure.webapp_rows(m.net, m.cont):
        for port in w["ports"] if w["state"] == "up" else ():
            if w["name"].startswith(("serve ", "funnel ")):
                relays.append((port, w["name"]))
            elif port in by_port:
                names.setdefault(port, w["name"])
    local = set()  # serve ports that lead to this machine: the backend is what is listed (or left out), not the relay
    for sv in m.serve:
        t = exposure._target(sv.get("target"))
        if t and exposure._local(t[0], m.own):
            local.add(sv["port"])
            if t[1] in by_port:  # (macOS/Windows: webapp_rows leaves out what listens on loopback only)
                names.setdefault(t[1], by_port[t[1]])
    out = []
    for port, name in sorted(names.items(), key=lambda x: (x[1].lower(), x[0])):
        if port in catalog_ports or not m.binds(port):
            continue
        ct = m.container(port)
        e = {"name": name, "description": "", "how": "", "port": port, "scheme": "http", "path": "/", "web": True}
        out.append(_describe(m, e, kind, host, hosts, detected=True, process=by_port[port], project=(ct or {}).get("project") or ""))
    for port, name in sorted(set(relays)):
        handlers = [sv for sv in m.serve if sv["port"] == port and str(sv.get("path")).startswith("/")]
        if port in local or port in catalog_ports or not handlers:
            continue
        app = _app({"name": safe(name), "description": "", "how": "", "port": port}, "up", True, process="Tailscale Serve")
        mount = str(handlers[0]["path"])
        h = hosts.get("tailscale") or (host if kind == "tailscale" else "")
        app["access"].append("Tailscale Serve (HTTPS): %s" % (_url("https", h, port, mount) if h else "port %d" % port))
        if kind == "tailscale" and PATH_RE.fullmatch(mount) and (handlers[0].get("funnel") or not m.public):
            app["button"] = {"href": _url("https", h, port, mount), "label": "Open (unverified)"}
        out.append(app)
    return out


def build(catalog, net, cont, host_header, hosts=None, now=None, token=False, console_port=None):
    """The page's rows: the catalog's apps in its order, then the detected ones. hosts: [apps] tailscale_host / lan_host.

    token: the console asks for one, so the browser holds its cookie: no button leads to the host name of this request. console_port: the port
    the console listens on, to know when Funnel publishes it.

    Listener data that is missing or old: the catalog's apps are 'unknown', with no button, and nothing is detected."""
    now, hosts = now or time.time(), hosts or {}
    host, kind = request_host(host_header), visitor(host_header)
    if kind is None and host:  # a name the catalog itself declares
        kind = next((k for k, v in hosts.items() if v == host), None)
    if not _fresh(net, now, cards.NET_STALE_S) or not isinstance(net.get("listeners"), list):
        return [dict(_app(e, "unknown"), access=["Not determinable: no recent data about the listening ports"]) for e in catalog]
    m = _Machine(_clean_net(net), _clean_cont(cont) if _fresh(cont, now, hostdata.STALE_S) else None, console_port)
    rows = [_describe(m, e, kind, host, hosts) for e in catalog] + _detected(m, {e["port"] for e in catalog}, kind, host, hosts)
    for app in rows if token else ():
        if app["button"] and _same_host(urlsplit(app["button"]["href"]).hostname, host):
            app["button"], app["why"] = None, TOKEN_WHY % app["button"]["href"]
    return rows
