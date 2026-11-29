"""The Applications page: the catalog (apps.ini), who the visitor is, what is merged with the listeners, and the Open button."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hermetic  # noqa: E402,F401  (first: the host's state stays out of the tests)
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import apps  # noqa: E402
import collector  # noqa: E402
import nuc_config  # noqa: E402
import webapps_page  # noqa: E402
import webhttp  # noqa: E402

NOW = 1_000_000.0
TS_NAME = "box.example.ts.net"
LAN_IP = "192.168.7.5"


def L(addr, port, proc="node", proto="tcp"):
    return {"proto": proto, "addr": addr, "port": port, "proc": proc}


def net(*listeners, **extra):
    return dict({"ts": NOW, "errors": {}, "listeners": list(listeners), "serve": [], "docker_user": [],
                 "ufw": {"active": True, "default": "allow (incoming)", "rules": []}}, **extra)


def cont(*cts):
    return {"ts": NOW, "containers": list(cts)}


def entry(**kw):
    return dict({"name": "Notes", "description": "notes", "how": "", "port": 3000, "scheme": "http", "path": "/", "web": True}, **kw)


def one(n, host, catalog=None, hosts=None, c=None):
    got = apps.build(catalog if catalog is not None else [entry()], n, c if c is not None else cont(), host, hosts or {}, now=NOW)
    return got[0]


def serve(port=8443, target="http://127.0.0.1:3000", path="/", funnel=False):
    return {"port": port, "path": path, "target": target, "funnel": funnel}


class Catalog(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "apps.ini")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            return apps.load_catalog(p)

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(apps.load_catalog(os.path.join(d, "apps.ini")), ([], {}, []))

    def test_read(self):
        entries, hosts, warn = self.load("[apps]\ntailscale_host = %s\nlan_host = %s\n[app:My Notes]\ndescription = 50%% done; #1\n"
                                         "port = 3000\nscheme = https\npath = /ui/?a=1\nhow = log in\nweb = no\n" % (TS_NAME, LAN_IP))
        self.assertEqual(warn, [])
        self.assertEqual(hosts, {"tailscale": TS_NAME, "lan": LAN_IP})
        self.assertEqual(entries, [{"name": "My Notes", "description": "50% done; #1", "how": "log in", "port": 3000,
                                    "scheme": "https", "path": "/ui/?a=1", "web": False}])

    def test_bad_entries_are_skipped_with_a_warning(self):
        for bad in ("", "port = 0", "port = 70000", "port = x", "port = ²", "port = 1\nscheme = javascript", "port = 1\npath = //evil",
                    "port = 1\npath = @evil", "port = 1\npath = /a b", "port = 1\npath = /a\"b", "port = 1\npath = /\\evil",
                    "port = 1\npath = ui", "port = 1\nweb = maybe", "port = 1\nurl = http://x"):
            entries, _h, warn = self.load("[app:Bad]\n%s\n[app:Good]\nport = 2\n" % bad)
            self.assertEqual([e["name"] for e in entries], ["Good"], bad)
            self.assertEqual(len(warn), 1, bad)

    def test_bad_hosts_and_sections(self):
        entries, hosts, warn = self.load("[apps]\ntailscale_host = a/b\nlan_host = x@y\n[other]\n[app:]\nport = 1\n")
        self.assertEqual((entries, hosts, len(warn)), ([], {}, 4))

    def test_unparsable_or_unreadable_file(self):
        for text in ("port = 1\n", "[app:x\n"):
            entries, hosts, warn = self.load(text)
            self.assertEqual((entries, hosts, len(warn)), ([], {}, 1))
        with tempfile.TemporaryDirectory() as d:  # a folder where the file should be: cannot be opened, and said
            self.assertEqual(len(apps.load_catalog(d)[2]), 1)

    def test_path_is_beside_config_ini(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("NUC_CONSOLE_CONFIG")
            os.environ["NUC_CONSOLE_CONFIG"] = os.path.join(d, "config.ini")
            try:
                self.assertEqual(apps.catalog_path(), os.path.join(d, "apps.ini"))
            finally:
                os.environ.pop("NUC_CONSOLE_CONFIG") if old is None else os.environ.__setitem__("NUC_CONSOLE_CONFIG", old)

    def test_example_file_is_valid(self):
        entries, hosts, warn = apps.load_catalog(os.path.join(os.path.dirname(__file__), "..", "config", "apps.ini.example"))
        self.assertEqual(warn, [])
        self.assertTrue(entries)


class Visitor(unittest.TestCase):
    def test_kinds(self):
        for header, kind in (("localhost:8787", "local"), ("127.0.0.1", "local"), ("127.9.9.9:1", "local"), ("[::1]:8787", "local"), ("::1", "local"),
                             (TS_NAME, "tailscale"), (TS_NAME.upper() + ":443", "tailscale"), ("100.64.0.1:8787", "tailscale"),
                             ("[fd7a:115c:a1e0::1]:80", "tailscale"), ("10.0.0.2", "lan"), ("172.16.3.4:80", "lan"), (LAN_IP, "lan"),
                             ("169.254.1.1", "lan"), ("[fd00::5]", "lan"), ("[fe80::1]", "lan"), ("box.local:8787", "lan"),
                             ("192.0.2.1", None), ("203.0.113.9", None), ("box", None), ("example.com", None), ("x.ts.net.example.com", None),
                             ("", None), (None, None)):
            self.assertEqual(apps.visitor(header), kind, header)

    def test_hostile_headers(self):
        for header in ('a"><script>.ts.net', "a.ts.net/x", "user@a.ts.net", "a b.ts.net", "a.ts.net:80:90", "a.ts.net:x", "[::1", "[::1]x",
                       "[10.0.0.1]", "..ts.net", "-a.ts.net", "a.ts.net\r\nX: 1", "javascript:alert(1)", "é.ts.net", "a.ts.net#", "[fe80::1%eth0]",
                       "a" * 300 + ".ts.net"):
            self.assertIsNone(apps.visitor(header), header)
            got = one(net(L("0.0.0.0", 3000)), header)
            self.assertIsNone(got["button"], header)
            self.assertNotIn(header, str(got))


class Buttons(unittest.TestCase):
    def test_open_to_all(self):
        n = net(L("*", 3000))
        for host, url in (("localhost:8787", "http://localhost:3000/"), ("[::1]:8787", "http://[::1]:3000/"),
                          (LAN_IP + ":8787", "http://%s:3000/" % LAN_IP), (TS_NAME, "http://%s:3000/" % TS_NAME)):
            self.assertEqual(one(n, host)["button"], {"href": url, "label": "Open"}, host)

    def test_configured_hosts_win(self):
        hosts = {"tailscale": "other.example.ts.net", "lan": "box.local"}
        n = net(L("0.0.0.0", 3000))
        self.assertEqual(one(n, TS_NAME, hosts=hosts)["button"]["href"], "http://other.example.ts.net:3000/")
        self.assertEqual(one(n, LAN_IP, hosts=hosts)["button"]["href"], "http://box.local:3000/")
        self.assertEqual(one(n, "localhost", hosts=hosts)["button"]["href"], "http://localhost:3000/")
        self.assertEqual(one(n, "nas", hosts={"lan": "nas"})["button"]["href"], "http://nas:3000/")  # a name the catalog declares

    def test_unknown_visitor_has_no_button(self):
        self.assertIsNone(one(net(L("0.0.0.0", 3000)), "example.com")["button"])

    def test_loopback_only(self):
        n = net(L("127.0.0.1", 3000))
        self.assertEqual(one(n, "127.0.0.1:8787")["button"]["label"], "Open")
        self.assertIsNone(one(n, "127.0.0.1:8787")["ssh"])
        for host in (LAN_IP, TS_NAME):
            got = one(n, host)
            self.assertIsNone(got["button"], host)
            self.assertEqual(got["ssh"], "ssh -L 3000:127.0.0.1:3000 <user>@%s" % host)
        self.assertEqual(one(n, "example.com")["ssh"], "ssh -L 3000:127.0.0.1:3000 <user>@<host>")

    def test_firewall(self):
        deny = {"active": True, "default": "deny (incoming)", "rules": []}
        got = one(net(L("0.0.0.0", 3000), ufw=deny), LAN_IP)
        self.assertIsNone(got["button"])
        some = dict(deny, rules=[{"to": "3000/tcp", "action": "ALLOW IN", "from": "192.168.7.0/24"}])
        self.assertEqual(one(net(L("0.0.0.0", 3000), ufw=some), LAN_IP)["button"]["label"], "Open (unverified)")
        self.assertEqual(one(net(L("0.0.0.0", 3000), ufw=None), LAN_IP)["button"]["label"], "Open (unverified)")

    def test_specific_bind(self):
        n = net(L("192.168.7.5", 3000))
        self.assertEqual(one(n, LAN_IP)["button"]["label"], "Open")
        self.assertEqual(one(n, "box.local")["button"]["label"], "Open (unverified)")
        self.assertIsNone(one(n, TS_NAME)["button"])
        self.assertIsNone(one(n, "localhost")["button"])

    def test_not_a_web_app(self):
        got = one(net(L("0.0.0.0", 3000)), TS_NAME, [entry(web=False)])
        self.assertIsNone(got["button"])
        self.assertNotIn("http://", " ".join(got["access"]))

    def test_down_and_udp(self):
        for n in (net(), net(L("0.0.0.0", 3000, proto="udp"))):
            got = one(n, "localhost")
            self.assertEqual((got["state"], got["button"]), ("down", None))

    def test_no_data_is_unknown(self):
        old = dict(net(L("0.0.0.0", 3000)), ts=NOW - 3600)
        for n in (None, {"ts": NOW}, old, dict(net(), listeners=None)):
            got = apps.build([entry()], n, cont(), "localhost", {}, now=NOW)
            self.assertEqual([(a["state"], a["button"], a["ssh"]) for a in got], [("unknown", None, None)])

    def test_stale_containers_are_not_down(self):
        got = apps.build([entry()], net(), None, "localhost", {}, now=NOW)
        self.assertEqual(got[0]["state"], "unknown")

    def test_docker_without_proxy(self):
        c = cont({"name": "notes-1", "project": "notes", "state": "running", "status": "Up", "ports": [{"p": 3000, "s": "lo"}]})
        self.assertEqual(one(net(), "localhost", c=c)["state"], "up")


class Serve(unittest.TestCase):
    def lo(self, *sv, **kw):
        return net(L("127.0.0.1", 3000), L("100.64.0.1", 8443, "tailscaled"), serve=list(sv), **kw)

    def test_https(self):
        got = one(self.lo(serve()), TS_NAME)
        self.assertEqual(got["button"], {"href": "https://%s:8443/" % TS_NAME, "label": "Open"})
        self.assertIsNone(got["ssh"])
        self.assertIsNone(one(self.lo(serve()), LAN_IP)["button"])

    def test_https_by_address_is_unverified(self):  # the certificate is for the name
        self.assertEqual(one(self.lo(serve()), "100.64.0.1")["button"]["label"], "Open (unverified)")

    def test_tcp_forward_keeps_the_scheme(self):
        got = one(self.lo(serve(target="127.0.0.1:3000", path="tcp")), TS_NAME)
        self.assertEqual(got["button"]["href"], "http://%s:8443/" % TS_NAME)
        self.assertIsNone(one(self.lo(serve(target="127.0.0.1:3000", path="tcp")), LAN_IP)["button"])

    def test_paths(self):
        for mount, tpath, apath, want in (("/", "", "/ui", "/ui"), ("/notes", "", "/", "/notes/"), ("/notes", "/ui", "/ui/x", "/notes/x"),
                                          ("/", "/ui", "/ui", "/"), ("/", "/ui", "/", None), ("/", "/ui", "/uix", None)):
            got = one(self.lo(serve(path=mount, target="http://127.0.0.1:3000" + tpath)), TS_NAME, [entry(path=apath)])
            self.assertEqual(got["button"] and got["button"]["href"], want and "https://%s:8443%s" % (TS_NAME, want), (mount, tpath, apath))

    def test_other_target_does_not_count(self):
        for target in ("http://192.0.2.9:3000", "http://127.0.0.1:3001", "/srv/www"):
            self.assertIsNone(one(self.lo(serve(target=target)), TS_NAME)["button"], target)

    def test_serve_without_the_app_is_down(self):
        got = one(net(L("100.64.0.1", 8443, "tailscaled"), serve=[serve()]), TS_NAME)
        self.assertEqual((got["state"], got["button"]), ("down", None))

    def test_serve_takes_over_the_port_on_the_tailnet(self):
        n = net(L("0.0.0.0", 3000), serve=[serve(port=3000, target="http://192.0.2.9:80")])
        self.assertIsNone(one(n, TS_NAME)["button"])

    def test_serve_unreadable(self):
        n = net(L("0.0.0.0", 3000), errors={"serve": "boom"})
        self.assertEqual(one(n, TS_NAME)["button"]["label"], "Open (unverified)")


class Detected(unittest.TestCase):
    def setUp(self):
        self.old = nuc_config.current()["webapps"]
        nuc_config.current()["webapps"] = {}
        self.addCleanup(nuc_config.current().__setitem__, "webapps", self.old)

    def build(self, n, host="localhost", catalog=(), c=None):
        return apps.build(list(catalog), n, c or cont(), host, {}, now=NOW)

    def test_detected_is_never_verified(self):
        c = cont({"name": "shop-web-1", "project": "shop", "state": "running", "status": "Up", "ports": [{"p": 8080, "s": "*"}]})
        got = self.build(net(L("0.0.0.0", 8080, "docker-proxy")), LAN_IP, c=c)
        self.assertEqual([(a["name"], a["detected"], a["ports"], a["project"], a["button"]["label"]) for a in got],
                         [("shop-web-1", True, [8080], "shop", "Open (unverified)")])

    def test_unreachable_has_no_button_and_catalogued_ports_are_not_repeated(self):
        n = net(L("127.0.0.1", 3000), L("127.0.0.1", 4000, "python3"))
        got = self.build(n, LAN_IP, [entry()])
        self.assertEqual([(a["name"], a["button"]) for a in got], [("Notes", None), ("python3", None)])

    def test_infrastructure_and_sensitive_ports_are_left_out(self):
        nuc_config.current()["webapps"] = {"declared": [5432, 22]}
        self.assertEqual(self.build(net(L("0.0.0.0", 22, "sshd"), L("0.0.0.0", 5432, "postgres"), L("0.0.0.0", 53, "dnsmasq"))), [])

    def test_served_backend_is_listed_once_and_a_served_database_not_at_all(self):
        n = net(L("127.0.0.1", 3000), L("100.64.0.1", 8443, "tailscaled"), L("127.0.0.1", 5432, "postgres"), L("100.64.0.1", 8444, "tailscaled"),
                serve=[serve(), serve(port=8444, target="127.0.0.1:5432", path="tcp")])
        got = self.build(n, TS_NAME)
        self.assertEqual([(a["ports"], a["button"]) for a in got],
                         [([3000], {"href": "https://%s:8443/" % TS_NAME, "label": "Open (unverified)"})])


class Review(unittest.TestCase):
    """Cases an independent review of the page asked for."""

    # 1: the console's token cookie is per host name, not per port
    def test_with_a_token_no_link_shares_the_consoles_host_name(self):
        def got(host, n=None, hosts=None):
            return apps.build([entry()], n or net(L("*", 3000)), cont(), host, hosts or {}, now=NOW, token=True)[0]
        for host in ("localhost:8787", "127.0.0.1", "[::1]:8787", LAN_IP, TS_NAME.upper() + ":443", "box.local"):
            a = got(host)
            self.assertIsNone(a["button"], host)
            self.assertIn("cookie", a["why"], host)
            self.assertIn("http://%s:3000/" % apps.request_host(host).join(("[", "]") if ":" in apps.request_host(host) else ("", "")), a["why"])
        served = net(L("127.0.0.1", 3000), serve=[serve()])
        self.assertIsNone(got(TS_NAME, served)["button"])  # https on another port: the same host name
        self.assertIsNone(got("[fd7a:115c:a1e0::1]", hosts={"tailscale": "fd7a:115c:a1e0:0::1"})["button"])  # one address, two spellings
        self.assertEqual(got(LAN_IP, hosts={"lan": "box.local"})["button"]["href"], "http://box.local:3000/")  # another host name stays

    def test_the_server_says_when_it_has_a_token(self):
        n = net(L("*", 3000))
        self.assertTrue(apps.build([entry()], n, cont(), LAN_IP, {}, now=NOW)[0]["button"])
        import web
        self.assertIn("token=bool(self.token)", __import__("inspect").getsource(web.Server.apps_page))

    # 2 and 3: the bind address and its family
    def test_loopback_family_and_address(self):
        for bind, host, label in (("::1", "127.0.0.1", None), ("127.0.0.1", "[::1]", None), ("127.0.0.53", "localhost", None),
                                  ("127.0.0.53", "127.0.0.1", None), ("127.0.0.53", "127.0.0.53", "Open"), ("::1", "localhost", "Open"),
                                  ("127.0.0.1", "localhost", "Open"), ("0.0.0.0", "[::1]", None), ("0.0.0.0", "localhost", "Open"),
                                  ("::", "127.0.0.1", "Open (unverified)"), ("*", "[::1]", "Open")):
            a = one(net(L(bind, 3000)), host)
            self.assertEqual(a["button"] and a["button"]["label"], label, (bind, host))

    def test_ipv4_only_wildcard_by_ipv6_literal(self):
        self.assertIsNone(one(net(L("0.0.0.0", 3000)), "[fd7a:115c:a1e0::1]")["button"])
        self.assertIsNone(one(net(L("0.0.0.0", 3000)), "[fd00::5]")["button"])

    def test_access_line_and_tunnel_use_the_real_loopback_address(self):
        for bind, shown, tunnel in (("::1", "[::1]", "[::1]"), ("127.0.0.53", "127.0.0.53", "127.0.0.53"), ("127.0.0.1", "127.0.0.1", "127.0.0.1")):
            a = one(net(L(bind, 3000)), TS_NAME)
            self.assertEqual(a["access"], ["This machine only: http://%s:3000/" % shown], bind)
            self.assertEqual(a["ssh"], "ssh -L 3000:%s:3000 <user>@%s" % (tunnel, TS_NAME), bind)

    def test_serve_to_the_wrong_loopback_does_not_count(self):
        self.assertIsNone(one(net(L("::1", 3000), serve=[serve()]), TS_NAME)["button"])

    # 4: one address bound, another one in the request
    def test_another_address_is_not_claimed(self):
        a = one(net(L("172.17.0.1", 3000)), "192.168.1.4")
        self.assertIsNone(a["button"])
        self.assertNotIn("Local network", " ".join(a["access"]))
        self.assertNotIn("192.168.1.4:3000", " ".join(a["access"]))
        self.assertIn("172.17.0.1", " ".join(a["access"]))
        self.assertEqual(one(net(L("172.17.0.1", 3000)), "box.local")["button"]["label"], "Open (unverified)")

    # 5b: the console itself behind Funnel: a *.ts.net visitor may be anybody
    def test_console_published_with_funnel(self):
        console = serve(port=443, target="http://127.0.0.1:8787", funnel=True)

        def got(n, host=TS_NAME):
            return apps.build([entry()], n, cont(), host, {}, now=NOW, console_port=8787)[0]
        self.assertIsNone(got(net(L("*", 3000), serve=[console]))["button"])  # no direct-port link
        self.assertIsNone(got(net(L("127.0.0.1", 3000), serve=[console, serve()]))["button"])  # tailnet-only mapping
        public = got(net(L("127.0.0.1", 3000), serve=[console, serve(funnel=True)]))
        self.assertEqual(public["button"], {"href": "https://%s:8443/" % TS_NAME, "label": "Open (unverified)"})
        self.assertIn("Funnel", got(net(L("*", 3000), serve=[console]))["why"])
        self.assertEqual(got(net(L("*", 3000), serve=[dict(console, funnel=False)]))["button"]["label"], "Open")
        self.assertEqual(got(net(L("*", 3000), serve=[console]), LAN_IP)["button"]["label"], "Open")

    # 6: TLS-terminated TCP forwards
    def test_parse_serve_keeps_terminate_tls(self):
        got = collector.parse_serve('{"TCP": {"8443": {"TCPForward": "127.0.0.1:3000", "TerminateTLS": "box.example.ts.net"},'
                                    ' "9000": {"TCPForward": "127.0.0.1:9000"}}}')
        self.assertEqual([x.get("terminate_tls") for x in got], ["box.example.ts.net", None])

    def test_tcp_forward_labels(self):
        tcp = serve(target="127.0.0.1:3000", path="tcp")
        for extra, scheme, href, label in (({}, "http", "http://%s:8443/", "Open (unverified)"), ({}, "https", "https://%s:8443/", "Open"),
                                           ({"terminate_tls": TS_NAME}, "http", "https://%s:8443/", "Open")):
            a = one(net(L("127.0.0.1", 3000), serve=[dict(tcp, **extra)]), TS_NAME, [entry(scheme=scheme)])
            self.assertEqual(a["button"], {"href": href % TS_NAME, "label": label}, (extra, scheme))

    # 7
    def test_a_docker_error_is_not_down(self):
        bad = dict(cont(), error="docker not responding")
        self.assertEqual(one(net(), "localhost", c=bad)["state"], "unknown")
        self.assertEqual(one(net(L("*", 3000)), "localhost", c=bad)["state"], "up")

    # 9
    def test_malformed_entries_are_skipped_one_by_one(self):
        n = net(L("*", 3000), "junk", {"port": 1}, L("*", "80"), L("*", 70000), L(None, 2), L("*", 5, proc=None),
                serve=["junk", {}, serve(port=0), serve(port=70000), serve(port=True), {"port": 1, "path": "/"},
                       dict(serve(), target=None), dict(serve(), path=7), serve(port=8444)],
                dbs={"items": ["junk", {}]}, ts_peers={"self": "junk"}, errors=[])
        c = cont("junk", {}, {"name": "a", "state": "running"}, {"name": "b", "state": "running", "ports": ["junk", {}], "project": 7},
                 {"name": 3, "state": "running", "ports": []},
                 {"name": "ok-1", "project": ["x"], "state": "running", "status": "Up", "ports": [{"p": 4000, "s": "*"}]})
        got = apps.build([entry()], n, c, TS_NAME, {}, now=NOW)
        self.assertEqual((got[0]["state"], got[0]["button"]["href"]), ("up", "http://%s:3000/" % TS_NAME))
        self.assertIn("8444", " ".join(got[0]["access"]))
        self.assertEqual([(a["name"], a["project"]) for a in got[1:]], [("ok-1", "")])
        self.assertEqual(apps.build([entry()], net(), {"ts": NOW, "containers": 7}, "localhost", {}, now=NOW)[0]["state"], "unknown")
        self.assertEqual(apps.build([entry()], dict(net(), listeners=7), cont(), "localhost", {}, now=NOW)[0]["state"], "unknown")

    # 10
    def test_a_timestamp_from_the_future_is_stale(self):
        for ts, state in ((NOW + 30, "up"), (NOW + 3600, "unknown")):
            got = apps.build([entry()], dict(net(L("*", 3000)), ts=ts), cont(), "localhost", {}, now=NOW)
            self.assertEqual(got[0]["state"], state, ts)


class ReviewCatalog(unittest.TestCase):
    load = Catalog.load

    # 8
    def test_a_file_over_the_limit_is_refused_whole(self):
        entries, hosts, warn = self.load("[app:A]\nport = 1\n" + "# x\n" * 20000)
        self.assertEqual((entries, hosts, len(warn)), ([], {}, 1))
        self.assertIn("65536", warn[0])

    def test_duplicate_names_keep_the_first(self):
        for second in ("[app:A]", "[app: A ]"):
            entries, _h, warn = self.load("[app:A]\nport = 1\n%s\nport = 2\n" % second)
            self.assertEqual([e["port"] for e in entries], [1], second)
            self.assertEqual(len(warn), 1, second)
            self.assertIn("twice", warn[0])

    def test_default_section_is_not_inherited(self):
        entries, _h, warn = self.load("[DEFAULT]\nport = 1\nweb = no\n[app:A]\n[app:B]\nport = 2\n")
        self.assertEqual([(e["name"], e["web"]) for e in entries], [("B", True)])
        self.assertTrue(any("DEFAULT" in w for w in warn))


class Page(unittest.TestCase):
    def test_escaping_and_link_attributes(self):
        got = apps.build([entry(name="<b>x</b>", description="<script>", how="a&b", path="/?a=1&b=2")], net(L("0.0.0.0", 3000)), cont(),
                         "localhost", {}, now=NOW)
        page = webapps_page.page_html(got, ["<warn>"], "localhost")
        self.assertNotIn("<script>", page)
        self.assertNotIn("<b>x", page)
        self.assertNotIn("<warn>", page)
        self.assertIn('href="http://localhost:3000/?a=1&amp;b=2" target="_blank" rel="noopener noreferrer">Open</a>', page)

    def test_peer_tokens_never_reach_it(self):
        self.assertNotIn("apps", " ".join(p for paths in webhttp.PEER_PATHS.values() for p in paths))


if __name__ == "__main__":
    unittest.main()
