#!/usr/bin/env python3
"""nuc-console web view: the dashboard screen in a browser. Read-only, opt-in, stdlib only; the AI page has buttons.

One interface, the shell: a top bar, key figures and cards, with the Map, CPU, Health and AI pages inside the same frame; /s/app.<sha8>.css is its
style sheet, `/?set=` writes the appearance cookie. Its scripts are first-party and pinned by their hashes (webjs.py).

Off unless `[web] enabled = yes` in config.ini. Runs as the unprivileged user, reads the same state as the tty
renderer and serves HTML pages (no script but the fixed first-party ones, pinned by their hashes in the Content-Security-Policy). GET only, except the forms of the AI page (`/?view=ai`): POST /ai/<action>, form-encoded, answered
with a redirect (src/aiweb.py does the work in the background), and those of the Telegram page (`/?view=telegram`): POST /telegram/<action>
(src/tgweb.py: pair, cancel, on, off, test). Those forms are guarded: the same access as viewing (loopback, or the token), a CSRF token,
Origin/Referer/Sec-Fetch-Site checks, a 4 KB body, ids checked against the catalog, `[ai] web_actions = no` / `[telegram] web_actions = no` to lock.
Binding to anything but loopback requires a token (fail closed). The data API (`/api/v1/...`, src/webapi.py) gives what the screens show as JSON,
and their changes as Server-Sent Events (`/api/v1/stream`), behind the same checks; it changes nothing. See docs/WEB.md.

This file holds the Server (the pages of the shell, the caches, the data API, the actions of the forms), View, Page and main. The rest of the web view is
in weburl.py (the address of a page), webhttp.py (the Handler and the security code), webpages.py (the Telegram, HEALTH and AI pages) and webmap.py (the
MAP): docs/DESIGN.md "Code layout".
"""
import base64
import hashlib
import html
import http.server
import json
import os
import secrets
import signal
import socket
import sys
import threading
import time
from collections import OrderedDict
from urllib.parse import parse_qs, urlencode, urlsplit

import advisor
import aiweb
import appjs
import apps
import ansi  # same directory: the console's drawing of a card, kept in the shell's cards for now
import cards
import confedit
import events
import exposure
import fixactions
import graph
import graphjs
import graphlayout
import htmlview
import nuc_config
import prefs
import render
import screens
import tgweb
import ui
import webapi
import webapps_page
import webmetrics
import webcss
import webjs
import webhosts
import wizard
from webhttp import API_PATH, CSP, TG_ACTIONS, BadRequest, Handler, LOCAL_TOKEN, PeerTokens, check_bind, is_loopback, local_token, page_csp, read_token
from webmap import canvas, graph_body, graph_here, graph_select, map_here, map_native, map_nodes, map_state, mode_switch, prune, tree_url, zoom_steps
from webpages import ai_asked, ai_native, ai_nodes, events_here, events_native, events_nodes, health_native, health_nodes, telegram_html
from weburl import APP_PATH, APP_VIEWS, HERE_KEYS, NUM, VIEW_KEYS, ZOOMS, app_url, choice, map_mode, page_url, view_params, view_url

MAX_CONN = 32        # simultaneous connections; more are dropped
STREAMS_MAX = 8      # streams open at once (each holds a connection and a thread; the app's tabs hold one each): more get 503
STREAM_S = 300       # a stream ends after this long (the request deadline does not apply to it); the client reconnects by itself
KEEPALIVE_S = 15     # a comment line when nothing changed for this long: proxies and clients see the stream is alive
CACHE_MAX = 64       # rendered pages kept: map URLs have unbounded combinations, the least recently used goes first
CACHE_CHARS = 32 * 2 ** 20  # and at most this much HTML: a map page that repeats many real row keys weighs megabytes
LAYOUTS_MAX = 16     # layouts kept (they are pure: the same nodes and edges give the same positions, whatever graph they come from)
MARGIN = 70          # around the drawing: a label is centred under its circle
GRAPH_SCRIPT = graphjs.SCRIPT  # sent as is, never built from request data


class Page(str):
    """A rendered page and what it is served with: the Content-Security-Policy (the graph page carries a script, the AI page may post a
    form) and the Referrer-Policy (the AI page sends its own address to itself, so that the browser's Origin on a post is the real one)."""
    csp = CSP
    referrer = "no-referrer"
    blocks = None  # a shell page: its blocks (top bar, key figures, cards, the view), what ?frag=1 serves; the layout editor has none


class View(object):
    """What a page gives the shell instead of a document: its body, its own controls (the toolbar above it), the URL parameters that make the view
    (the footer's links change one of them), whether it reloads (and how soon, when `wait` says), its script and a class for <html> (the style sheet sizes the page by it), and whether it
    has forms (the CSP then allows them to post here). grid: the body is the overview's cards; legacy: it is one of the pages made before the
    shell (their classes are styled in webcss.py); bar: a block above the grid (the layout editor's controls)."""
    __slots__ = ("body", "tools", "here", "live", "script", "forms", "wait", "cls", "grid", "legacy", "bar")

    def __init__(self, body, tools=(), here=None, live=True, script="", forms=False, wait=0, cls="", grid=False, legacy=True, bar=""):
        self.body, self.tools, self.here, self.live, self.script, self.forms = body, list(tools), here, live, script, forms
        self.wait, self.cls, self.grid, self.legacy, self.bar = wait, cls, grid, legacy, bar


TAB_TITLES = {name: title for name, _feature, title in ui.SCREENS}
THEMES = tuple((name, name.replace("-", " "), prefs.THEME_CODES[name]) for name in prefs.THEMES)  # (value, the word, the code of ?set=t<code>)
DENSITIES = tuple((name, name, prefs.DENSITY_CODES[name]) for name in prefs.DENSITIES)
DETAIL_K = {"wall": 1, "desk": -2, "compact": 0}  # the detail level a card is drawn at (render.page_overview's k: -2 is the richest)
CARD_COLS = {1: 42, 2: 90, 3: 138, 4: 186}  # the width in columns the console's text of a card is laid out for, by the card's width in the grid
WEB_COLS = 186  # what a native card is built for: the widest layout, no cut in a name; the style sheet shrinks it (priority columns, wrapping)
WALL_ROWS = 3  # the wall density (a screen seen from afar) shows this many rows of a list; the rest is a "+N more"


def wall_seconds(rotate):
    """Seconds between two one-screen scrolls of the shell's wall page: rotate=N of the URL, else [dashboard] rotate_seconds."""
    return rotate if isinstance(rotate, int) and not isinstance(rotate, bool) else int(render.CFG["rotate_seconds"])


def wall_trim(body):
    """The body of a native card for the wall: a table or a list of more than WALL_ROWS rows is cut there and says how many it left out (a
    More that follows it is added to, so a card never says it twice). The same list when nothing is cut."""
    out, i = [], 0
    while i < len(body):
        part, left = body[i], 0
        if isinstance(part, ui.Table) and len(part.rows) > WALL_ROWS:
            left = len(part.rows) - WALL_ROWS
            part = ui.Table(part.cols, part.rows[:WALL_ROWS], None if part.groups is None else [g for g in part.groups if g[1] < WALL_ROWS], part.head)
        elif isinstance(part, ui.Wrap) and len(part.items) > WALL_ROWS and not part.flat:
            left = len(part.items) - WALL_ROWS
            part = ui.Wrap(part.items[:WALL_ROWS], part.sep, part.max_lines, part.indent, part.lead)
        out.append(part)
        i += 1
        if left:
            nxt = body[i] if i < len(body) else None
            if isinstance(nxt, ui.More):
                out.append(ui.More(left + nxt.n, nxt.what, nxt.href))
                i += 1
            else:
                out.append(ui.More(left, "more"))
    return out if len(out) != len(body) or any(x is not y for x, y in zip(out, body)) else body


STATE_RANK = {"err": 0, "down": 0, "warn": 1, "unknown": 2, "ok": 3, "info": 4}  # by severity: what needs you first
KPI_CARD = {"problems": "attention", "internet": "exposure", "lan": "exposure", "beyond": "exposure", "db_lan": "exposure", "firewall": "firewall",
            "cpu": "system", "ram": "system", "temp": "system", "load": "system", "uptime": "system", "disk": "disks", "containers": "containers",
            "unhealthy": "containers", "failed_units": "boot", "ssh": "sessions", "tailnet": "tailscale", "rx": "network_traffic", "tx": "network_traffic"}
KPI_VIEW = {"health": "health", "ai": "ai"}  # the key figures that open a screen
FLEET_TTL = 5        # seconds the Hosts page and document keep what they read of the poller's cache (it writes every 15 s)
STALE_PROBLEMS = ("collector-containers", "stale-containers", "collector-net", "stale-net", "collector-boot")  # a collector that is not running
QUIET_VIEWS = ("settings", "telegram", "setup", "apps")  # shell-only pages to change things on or read: no key figures, no refresh or pause links
PLAIN_VIEWS = ("settings", "setup", "apps")  # and the ones that never reload or poll
FEATURE_WORDS = confedit.FEATURE_WORDS  # the settings page's [features] switches: (key, title, what it is)
FIX_NOTE_S = 30  # how long the overview shows what the last Execute did
CONFIG_NOTE_S = 300  # how long the settings page shows what its last save of config.ini did
SOURCE_WORDS = {"url": "from this URL (?ui=)", "browser": "from this browser", "config.ini": "from config.ini", "preset": "from the preset", "default": "default"}


def set_url(field, back):
    """/?set=<field>&back=<the view's query>: the link that stores one preference and comes back (Handler._set)."""
    return "/?" + urlencode([("set", field), ("back", back)])


def set_link(field, back, text, current, **data):
    """A preference as a link; data: the data-* attributes that say what it switches to. The chosen one is a link too, marked aria-current
    (drawn as plain text): PREFS_JS switches the theme and the density in place and moves the mark, so every choice must stay clickable."""
    attrs = "".join(f' data-{k}="{html.escape(v)}"' for k, v in data.items()) + (' aria-current="true"' if current else "")
    return f'<a class="lnk" data-set{attrs} href="{html.escape(set_url(field, back))}">{html.escape(text)}</a>'


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not nuc_config.WINDOWS  # on Windows SO_REUSEADDR lets another program bind the same port

    def __init__(self, addr, cfg, token="", demo=False, zoom=100):
        self.cfg, self.token, self.zoom = cfg, token, zoom
        self.peers = PeerTokens(cfg.get("peer_tokens_file", "") if token else "", token)  # other hosts' read-only tokens ([web] peer_tokens_file; needs a token)
        self.allowed = {"localhost", "127.0.0.1", "::1", addr[0].lower(), socket.gethostname().lower()} | set(cfg.get("allowed_hosts", []))
        self.slots = threading.BoundedSemaphore(MAX_CONN)
        self.streams = threading.BoundedSemaphore(STREAMS_MAX)  # /api/v1/stream: each holds one of the slots above for minutes
        self.stream_s, self.keepalive_s, self.stream_tick = STREAM_S, KEEPALIVE_S, 0  # (tick 0: the refresh interval; the tests shorten them)
        self.csrf = secrets.token_urlsafe(24)  # in every form of the AI page; a page of another site cannot read it
        self.fix_note = None  # the last Execute: {ok, text, at} (fix_action)
        self.config_note = None  # the settings page's last save of config.ini: {at, section, ok, lines, form} (settings_action)
        if ":" in addr[0]:
            self.address_family = socket.AF_INET6
        render.DEMO = demo
        aiweb.configure(demo=demo)  # the engine of the AI page: the real one, or the demo's (simulated); render.ai_engine() tells it where the settings are
        aiweb.bind(state=self.machine_state)  # ... and the chat's model is given the machine as these pages show it
        tgweb.configure(demo=demo)  # the engine of the Telegram page (pairing, requests to the notifier), the same way
        tgweb.bind(cfg=lambda: render.CFG)
        self.smp = render.Sampler()
        self.cpu_feed = render.CpuFeed(settle=0.4)  # the CPU page's samplers (processes cost CPU): made at the first request, one for all viewers
        self.smp.sample()  # starts the background reads (sessions, disks): the first page must not say "unavailable"
        self.lock = threading.RLock()  # reentrant: a map page, built under it, takes the map's graph from the same cache
        self.cache = OrderedDict()  # view -> (time, page): a burst of requests renders once; at most CACHE_MAX views
        self.layouts = OrderedDict()  # (size, nodes, edges) -> positions of the graph view: at most LAYOUTS_MAX
        super().__init__(addr, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):  # too many connections: drop instead of queueing threads
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def cached(self, key, ttl, build):
        """The page of this view if rendered less than ttl seconds ago, else build() it (one render at a time)."""
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                self.cache.move_to_end(key)
                return hit[1]
            page = build()
            self.cache[key] = (time.time(), page)
            self.cache.move_to_end(key)
            while len(self.cache) > CACHE_MAX or (len(self.cache) > 1 and self.cache_chars() > CACHE_CHARS):
                self.cache.popitem(last=False)
            return page

    def cache_chars(self):
        """Characters of the cached pages (the cached map graph is not a page: it counts 0)."""
        return sum(len(v) for _, v in self.cache.values() if isinstance(v, (str, bytes)))

    def page(self, zoom=0, rotate=False, kiosk=False, refresh=0, view="", ui="", card="", edit=False, cookie="", req_host="", **state):
        """zoom/refresh 0 = the configured ones: only what the viewer changed is written in the links.
        view='map': the MAP page, state = its open/shut/all/sel/only/pause parameters (see view_params).
        cookie is the nuc_ui cookie the request came with (prefs.effective checks it); req_host its Host header (the Applications page's links)."""
        r = refresh or self.cfg["refresh_seconds"]
        if view == "hosts" and not self.fleet_on():
            view = ""  # no [hosts], or [features] fleet = no: the page is not there, as an unknown view is not
        if view == "apps" and not render.CFG["features"].get("apps", True):
            view = ""
        here = {"zoom": zoom, "rotate": rotate, "kiosk": kiosk, "refresh": refresh, "ui": ui}
        zoom = zoom or min(ZOOMS, key=lambda z: abs(z - self.zoom))
        self.cpu_feed.max_age = r  # processes are read at most once per refresh interval, however many viewers and pages ask
        pause = bool(state.get("pause")) and not edit  # the editor does not reload by itself: a page that moves under your hand is no editor
        eff, src = prefs.effective(render.CFG.get("ui"), cookie, "" if edit else ui)  # the editor edits the browser's layout, not a ?ui= one
        cookie = prefs.dump_cookie(prefs.parse_cookie(cookie))  # what the browser holds, as a valid string ('1' when nothing)
        norm = {"": {"pause": pause, "edit": edit}, "settings": {}}.get(view, {})

        def serve(ttl, build):
            """The shell's page of the view (build() is its View); one render at a time, kept ttl seconds."""
            skey = ("shell", view, card, zoom, r, prefs.dump_cookie(eff), cookie, prefs.custom_layout(src, eff["order"])) + tuple(here.items()) + tuple(sorted(norm.items()))
            return self.cached(skey, ttl, lambda: self.shell_render(view, build, here, zoom, r, eff, cookie, pause, card, edit,
                                                                     prefs.custom_layout(src, eff["order"])))
        if view == "cpu":
            norm = {"sort": state.get("sort", ""), "sel": state.get("sel", ""), "pause": pause}
            return serve(r / 2, lambda: self.cpu_page(here, r, state.get("sort", "") or "cpu", state.get("sel", "")))
        if view == "map":
            state = map_mode(state)
            norm = dict(state)
            return serve(r / 2, lambda: self.map_page(here, state, r))
        if view == "health":  # the period and the selected finding are checked here, so that the cache key holds only values that exist
            days = state.get("period") if state.get("period") in screens.HEALTH_DAYS else 7
            on = render.CFG["features"].get("health", True)
            ids = {f["id"] for f in screens.health_findings(render.health_data(days)["report"])} if on else set()  # one report a minute per period
            sel, pause = state.get("sel", "") if state.get("sel", "") in ids else "", bool(state.get("pause"))
            norm = {"days": days, "sel": sel, "pause": pause}
            return serve(r / 2, lambda: self.health_page(here, days, sel, pause))
        if view == "events":  # the period and the kind are clamped by view_params already: the cache key holds only values that exist
            params = {"limit": events.LIMIT_DEFAULT, "since": 0, "kind": state.get("kind", ""), "age": state.get("age") or events.DEFAULT_AGE}
            norm = {"age": params["age"], "kind": params["kind"], "pause": pause}
            return serve(r / 2, lambda: self.events_page(here, params, pause))
        if view == "hosts":  # a configured peer's id, or nothing: the cache key holds only values that exist
            host = state.get("host", "") if state.get("host", "") in {h["name"] for h in render.CFG.get("hosts") or []} else ""
            norm = {"host": host}
            return serve(r / 2, lambda: self.hosts_page(here, host))
        if view == "apps":  # its links depend on how the browser came in: only a well formed host reaches the page and the cache key
            host = apps.request_host(req_host)
            norm = {"host": host}
            return serve(r / 2, lambda: self.apps_page(here, host))
        if view == "ai":  # the selected model, and the question asked first, are checked here too: the cache key holds only what exists
            rows = screens.ai_rows(render.ai_data()["cat"]) if render.CFG["features"].get("ai", True) else []  # one catalog per AI_TTL
            ids = {m["id"] for m in rows}
            sel, pause = state.get("sel", "") if state.get("sel", "") in ids else "", bool(state.get("pause"))
            confirm, prompt = ai_asked(rows, sel, state.get("confirm", ""), state.get("prompt", ""))
            norm = {"sel": sel, "pause": pause, "confirm": confirm, "prompt": prompt, "version": aiweb.version()}
            return serve(min(r / 2, 1.0), lambda: self.ai_page(here, sel, pause, confirm, prompt))  # a job's progress moves: never older than a second
        if view == "telegram":  # a pairing that waits, an answer of the notifier: a new page
            norm = {"version": tgweb.version()}
            return serve(min(r / 2, 1.0), lambda: self.telegram_page(here))
        if view == "setup":  # the setup guide, a step of it (wizard.clamp), its marker (a new page when it is written)
            step = wizard.clamp(state.get("step"))
            norm = {"step": step}
            return serve(r / 2, lambda: self.setup_page(here, step))
        return serve(r / 2, lambda: None)  # the overview and the settings: shell_render builds them from the preferences

    # ---- the live app: /app (src/appjs.py draws the screens from the data API) -------------------------------------------------------

    def app_page(self, cookie, q):
        """The live app's page: the shell's frame (top bar, key figures, footer, help) around an empty <main id="app">, the settings the app
        needs (#cfg: the refresh, the screens on, the layout and order of the cards and the key figures the preferences give) and the first
        documents (#doc), so that the first paint needs no request; then APP_JS draws and listens, KEYS_JS and PREFS_JS do what they do on the
        shell. Without scripts the page says so and links to the shell. live=0: the page as it is now, no stream (data-static: a snapshot, a
        screenshot, the browser check)."""
        p = view_params(q)
        feats = lambda f: render.CFG["features"].get(f, f != ui.CONSOLE_FLEET)  # noqa: E731 - the console's key 6 is not a web key
        view = p["view"] if p["view"] in APP_VIEWS and feats(p["view"]) else ""
        eff, src = prefs.effective(render.CFG.get("ui"), cookie, p["ui"])
        cookie = prefs.dump_cookie(prefs.parse_cookie(cookie))  # what the browser holds, as a valid string ('1' when nothing), as the shell reads it
        on = [c for c in prefs.CARDS if cards.enabled(c, render.CFG)]
        r = self.cfg["refresh_seconds"]
        conf = {"refresh": r, "views": [v for v in APP_VIEWS if feats(v)], "layout": [[c, w] for c, w in prefs.visible_cards(eff, on)],
                "order": eff["order"], "custom": prefs.custom_layout(src, eff["order"]), "kpis": list(eff["kpis"]), "kpi_card": KPI_CARD,
                "kpi_view": KPI_VIEW, "tabs": [[digit, name, TAB_TITLES[name]] for digit, name in ui.screen_keys(feats)]}
        if fixactions.available(render.CFG):
            conf["exec"] = {"csrf": self.csrf}  # the page's own copy of the token (as its forms hold it); the data API's documents never carry it
        qq = parse_qs(urlsplit(app_url(dict(p, view=view))).query)
        first = {}
        for name in ([view, "summary"] if view else ["overview"]):
            try:
                doc = self.api(name, qq)
                if doc is not None:
                    first[name] = json.loads(doc)
            except Exception as e:  # noqa: BLE001 - the stream brings it
                print("nuc-console web: app %s error: %r" % (name, e), file=sys.stderr)
        top = first.get("summary") or first.get("overview") or {}
        state, text = (top.get("status") or {}).get("state", "unknown"), (top.get("status") or {}).get("text", "?")
        host = nuc_config.host_label(render.CFG)
        tabs = [htmlview.tab(digit, TAB_TITLES[name], APP_PATH if name == "overview" else APP_PATH + "?view=" + name, (name if name != "overview" else "") == view)
                for digit, name in ui.screen_keys(feats)]
        here = app_url(dict(p, view=view))
        top_bar = htmlview.topbar(host, state, text, tabs, time.strftime("%H:%M:%S"), "#help", page_url({"view": "settings"}), False,
                                  page_url({"view": "hosts"}) if self.fleet_on() else "")
        back = urlsplit(page_url({"view": view} if view else {})).query
        setlink = lambda field, label, cur, **data: set_link(field, back, label, cur, **data)  # noqa: E731
        groups = ['<span class="live">live</span>',
                  f'<a class="lnk" data-pause data-key="Z" aria-pressed="false" href="{html.escape(here)}">pause</a>',
                  f'<a class="lnk" href="{html.escape(page_url({"view": view} if view else {}) if view else "/")}">shell</a>',
                  f'<a class="lnk" href="{html.escape(app_url(dict(p, view="events")))}">events</a>' if view != "events" else "",
                  f'<a class="lnk" href="{wizard.link(1)}">setup guide</a>',
                  '<span class="grp">theme: ' + " ".join(setlink("t" + code, label, eff["theme"] == name, theme=name) for name, label, code in THEMES) + "</span>",
                  '<span class="grp">density: ' + " ".join(setlink("d" + code, label, eff["density"] == name, density=name) for name, label, code in DENSITIES) + "</span>"]
        data = lambda obj, ident: ('<script type="application/json" id="%s">' % ident) + json.dumps(obj, separators=(",", ":"), ensure_ascii=False).replace(
            "<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026") + "</script>"  # noqa: E731 - nothing in it can end the element
        tour = wizard.banner_html(self.csrf, "app") if not wizard.state() else ""
        body = (top_bar + tour + '<div class="kpiblock" id="kpis"></div><div id="stale" class="stale-banner" role="status" hidden></div>'
                + f'<main id="app" class="{"view" if view else "grid"}"{" data-static" if (q.get("live") or [""])[0] == "0" else ""}>'
                + '<noscript><p class="msg lv-info"><span class="sym">\u00b7</span> the live app needs JavaScript: the <a href="/">shell</a> does not.</p></noscript>'
                + "</main>" + htmlview.foot(groups, time.strftime("%H:%M:%S"))
                + htmlview.help_dialog(ui.help_rows(view or "overview", feats, bool(nuc_config.PORTABLE), False))
                + data(conf, "cfg") + data(first, "doc"))
        scripts = [appjs.APP_JS, webjs.KEYS_JS, webjs.PREFS_JS]
        page = Page(htmlview.shell_doc(f"{host} · {view or 'overview'} · nuc-console", webcss.asset_path("app"), body, eff["theme"], eff["density"], 100,
                                       int(time.time() // 600) % 3, False, "url" if p["ui"] else "cookie" if cookie != prefs.COOKIE_VERSION else "config",
                                       cookie if not p["ui"] and cookie != prefs.COOKIE_VERSION else "", 0, "app", scripts))
        page.csp = page_csp(scripts, shell=True)
        return page

    # ---- the data API: /api/v1 (webapi.py turns the components into JSON) -----------------------------------------------------------

    def api_index(self):
        """GET /api/v1: what there is."""
        return {"api": webapi.VERSION, "version": nuc_config.VERSION, "refresh": self.cfg["refresh_seconds"],
                "views": [v for v in self.api_views() if v in ("overview", "telegram", "summary", "hosts") or render.CFG["features"].get(v, True)],
                "documents": API_PATH + "/<view>", "stream": API_PATH + "/stream?view=<view>"}

    def fleet_on(self):
        """Is the fleet on: [hosts] has entries and [features] fleet is not no. Off, nothing of it exists: no tab, no page, no document."""
        return bool(render.CFG.get("hosts")) and bool(render.CFG["features"].get("fleet", True))

    def api_views(self):
        """The views /api/v1 has now: webapi.VIEWS, and hosts while the fleet is on."""
        return webapi.VIEWS + (("hosts",) if self.fleet_on() else ())

    def fleet_doc(self):
        """The hosts document's fields (webhosts.build): [hosts] against what the poller last wrote. Read from its cache folder (files only: this
        process opens no connection to another host), at most once per FLEET_TTL whoever asks."""
        def build():
            me = {"name": nuc_config.host_label(render.CFG), "host_id": nuc_config.read_host_id() or "", "version": nuc_config.VERSION, "os": render.cpu_os()}
            return webhosts.build(render.CFG.get("hosts") or [], nuc_config.peers_cache_dir(), me, time.time())
        return self.cached(("fleet",), FLEET_TTL, build)

    def metrics(self):
        """GET /metrics: the frame the overview is built from, as Prometheus text (webmetrics.py); built at most once per half refresh interval."""
        r = self.cfg["refresh_seconds"]
        return self.cached(("metrics",), r / 2, lambda: webmetrics.render(self.shell_frame(r), nuc_config.VERSION))

    def api(self, name, q, peer=False):
        """The document of the view `name` (webapi.VIEWS) for the request's parameters (the page's: view_params checks and clamps them), as a
        webapi.Doc; None when the view's feature is off. Built at most once per half refresh interval for the same parameters, whoever asks (the
        AI's and the Telegram page's at most once a second: a job's progress moves), like a page."""
        p = view_params(dict(q, view=["" if name == "overview" else name]))
        here = {k: p[k] for k in HERE_KEYS}
        r = self.cfg["refresh_seconds"]
        feats = render.CFG["features"]
        if name in ("cpu", "health", "map", "ai") and not feats.get(name, True):
            return None
        if name == "overview":
            return self.cached(("api", name, peer), r / 2, lambda: webapi.document(name, self.api_overview(r, peer), time.time()))
        if name == "summary":
            return self.cached(("api", name), r / 2, lambda: webapi.document(name, self.api_summary(r), time.time()))
        if name == "hosts":
            return self.cached(("api", name), r / 2, lambda: webapi.document(name, self.fleet_doc(), time.time())) if self.fleet_on() else None
        if name == "cpu":
            self.cpu_feed.max_age = r
            sort, sel = p["sort"] or "cpu", p["sel"]
            return self.cached(("api", name, sort, sel), r / 2, lambda: webapi.document(name, self.api_cpu(here, sort, sel), time.time()))
        if name == "health":
            days = p.get("period") if p.get("period") in screens.HEALTH_DAYS else 7
            ids = {f["id"] for f in screens.health_findings(render.health_data(days)["report"])}
            sel = p["sel"] if p["sel"] in ids else ""
            hhere = dict({"view": "health", "period": days if days != 7 else 0, "sel": sel, "pause": False}, **here)
            return self.cached(("api", name, days, sel), r / 2, lambda: webapi.document(name, {"period": days, "sel": sel,
                               "nodes": health_nodes(self.smp, days, sel, hhere)}, time.time()))
        if name == "events":  # strictly checked (events.parse_query: a QueryError is a 400), unlike the screens' own clamped parameters
            params = events.parse_query(q)
            body = lambda: dict(events.json_rows(render.events_data(params)), nodes=events_nodes(params, events_here(params, here)))
            return self.cached(("api", name, params["limit"], params["since"], params["kind"], params["age"]), r / 2,
                               lambda: webapi.document(name, body(), time.time()))
        if name == "map":
            state = map_mode({k: p[k] for k in VIEW_KEYS["map"] if k not in ("as", "pause")})
            key = ("api", name) + tuple(sorted((k, tuple(sorted(v)) if isinstance(v, (set, frozenset, list, tuple)) else v) for k, v in state.items()))
            return self.cached(key, r / 2, lambda: webapi.document(name, self.api_map(here, state, r), time.time()))
        if name == "ai":
            rows = screens.ai_rows(render.ai_data()["cat"])
            sel = p["sel"] if p["sel"] in {m["id"] for m in rows} else ""
            confirm, prompt = ai_asked(rows, sel, p.get("confirm", ""), p.get("prompt", ""))
            return self.cached(("api", name, sel, confirm, prompt, aiweb.version()), min(r / 2, 1.0),
                               lambda: webapi.document(name, self.api_ai(here, sel, confirm, prompt), time.time()))
        return self.cached(("api", name, tgweb.version()), min(r / 2, 1.0), lambda: webapi.document(name, self.api_telegram(), time.time()))

    def api_overview(self, r, peer=False):
        """The overview's fields: the status pill, the key figures, every card whose feature is on (built in full: nothing hidden), the layout
        config.ini gives them (which, in which order, how wide) and the problems."""
        ctx = self.shell_frame(r)
        eff, _src = prefs.effective(render.CFG.get("ui"), "", "")
        on = [c for c in prefs.CARDS if cards.enabled(c, render.CFG)]
        built = []
        for cid in on:
            try:
                built.append(cards.build(cid, ctx, -2, cards.Caps(WEB_COLS, True)))
            except Exception as e:  # noqa: BLE001 - a broken card is unknown, the others stay
                print("nuc-console web: card %s error: %r" % (cid, e), file=sys.stderr)
                entry = cards.CARDS.get(cid)
                built.append(ui.Card(cid, entry.title if entry else cid, "could not be drawn (see the service log)", "unknown", []))
        state, text = self.shell_pill(ctx.problems)
        stale = bool({pid for _s, pid in ctx.problem_ids()} & set(STALE_PROBLEMS))
        return {"host": nuc_config.host_label(render.CFG), "status": {"state": state, "text": text}, "stale": stale, "restart": render.CMD.get("restart", ""),
                "kpis": cards.kpis(ctx, prefs.KPI_IDS), "cards": built,
                "badges": self.tab_badges(ctx, r, lambda f: render.CFG["features"].get(f, True)),
                "layout": [{"id": cid, "w": w} for cid, w in prefs.visible_cards(eff, on)], "problems": webapi.problems(ctx.problems, run=None if peer else lambda pid: fixactions.item(pid, render.CFG),
                                            note=None if peer else self.fix_notice())}  # a peer (another host) is never offered the button

    def api_summary(self, r):
        """What every page shows above its view: the host, the status pill, every key figure, whether a collector's data is old or missing
        (the banner of the pages) and how many problems there are."""
        ctx = self.shell_frame(r)
        state, text = self.shell_pill(ctx.problems)
        stale = bool({pid for _s, pid in ctx.problem_ids()} & set(STALE_PROBLEMS))
        return {"host": nuc_config.host_label(render.CFG), "status": {"state": state, "text": text}, "kpis": cards.kpis(ctx, prefs.KPI_IDS),
                "stale": stale, "restart": render.CMD.get("restart", ""), "problems": len(ctx.problems or []),
                "badges": self.tab_badges(ctx, r, lambda f: render.CFG["features"].get(f, True)),
                "host_id": nuc_config.read_host_id(), "version": nuc_config.VERSION, "os": render.cpu_os(),
                "counts": webapi.counts(ctx.problems), "worst": webapi.worst(ctx.problems)}

    def machine_state(self):
        """The machine as the pages show it now, for the AI's chat (advisor.machine_state: the model reads it with a question): the status, the
        problems, every key figure, the busiest processes (names only) and the HEALTH findings. Read from the frame the pages share; the
        processes from the CPU page's sampler, at most once per refresh interval, only while the CPU screen is on."""
        r = self.cfg["refresh_seconds"]
        ctx = self.shell_frame(r)
        _state, text = self.shell_pill(ctx.problems)
        pb = [{"level": "err" if sev >= 2 else "warn" if sev >= 1 else "info", "text": words, "id": pid or ""}
              for (sev, words), (_s, pid) in zip(ctx.problems or [], ctx.problem_ids())]
        figures = [{"label": k.label, "value": k.value, "unit": k.unit, "state": k.state, "hint": k.hint} for k in cards.kpis(ctx, prefs.KPI_IDS)]
        rows = []
        if render.CFG["features"].get("cpu", True):
            with self.lock:  # the CPU page reads it under the same lock
                rows = ((self.cpu_feed.read() or {}).get("procs") or {}).get("procs") or []
        report = (ctx.health or {}).get("report") if isinstance(ctx.health, dict) else None
        findings = report.get("findings") if isinstance(report, dict) and isinstance(report.get("findings"), list) else []
        return advisor.machine_state(nuc_config.host_label(render.CFG), render.cpu_os(), time.time(), text, pb, figures, rows, findings)

    def api_cpu(self, here, sort, sel):
        nodes, sel = self.cpu_nodes(dict({"view": "cpu", "sort": "" if sort == "cpu" else sort, "sel": sel}, **here), sort, sel)
        return {"sort": sort, "sel": sel, "nodes": nodes}

    def api_map(self, here, state, r):
        """The Map as a tree (the graph view's drawing is not data: its nodes and edges are the tree's rows and details)."""
        st, sel = map_state(state), state.get("sel", "")
        G, _pb = self.map_graph(r)
        prune(G, st)
        found = {}
        nodes = map_nodes(G, st, sel, map_here(here, st, sel, False), here, False, found)
        return {"sel": sel, "node": found.get("node"), "counts": graph.counts(G), "nodes": nodes}

    def api_ai(self, here, sel, confirm, prompt=""):
        """The AI screen's fields: its components (their ui.Action buttons carry the CSRF token: a client posts them as they are), the engine's state
        (the chat's prompts are not in it: prompt=<id> puts the one of that exchange in the nodes), and the CSRF token (none when [ai] web_actions = no
        locks the page)."""
        eng = render.ai_engine()
        snap = eng.snapshot(usage=True)
        nodes = ai_nodes(self, dict({"view": "ai", "sel": sel, "pause": False}, **here), sel, confirm, snap, eng, prompt)
        return {"sel": sel, "confirm": "" if snap["locked"] else confirm, "prompt": prompt, "engine": snap, "csrf": None if snap["locked"] else self.csrf,
                "nodes": nodes}

    def api_telegram(self):
        """The Telegram page's fields: the engine's state (never the bot's token) and, when its buttons work, the CSRF token and their actions. Less
        the clock readings that change on every read (the engine's now, the time of the notifier's status file: `listening` says what it means), so
        that the rev changes only with the state."""
        snap = tgweb.engine().snapshot()
        forms = not snap["locked"] and snap["listening"]
        snap = dict(snap, status=dict(snap["status"] or {}))
        snap.pop("now", None)
        snap["status"].pop("ts", None)
        return {"engine": snap, "csrf": self.csrf if forms else None, "actions": ["/telegram/" + a for a in TG_ACTIONS] if forms else []}

    # ---- the shell --------------------------------------------------------------------------------------

    def shell_frame(self, r):
        """The data of a shell page (cards.Ctx), read once per half refresh interval whatever the number of viewers."""
        return self.cached(("shell frame", r), r / 2, self.read_frame)

    def read_frame(self):
        st, sm = render.snapshot(0), render.host_sample(self.smp)
        if render.DEMO:
            render.demo_defaults()
        pb = render.safe_problems(st["net"], st["cont"], boot=st["boot"], thermal=sm.get("thermal"), baseline=st["baseline"])
        feats, health, ai = render.CFG["features"], None, None
        try:
            health = render.health_data(7) if feats.get("health", True) else None
            ai = render.ai_status() if feats.get("ai", True) else None
        except Exception as e:  # noqa: BLE001 - a KPI whose source fails is '?', the page stays
            print("nuc-console web: shell data error:", repr(e)[:200], file=sys.stderr)
        return cards.Ctx(s=sm, cont=st["cont"], net=st["net"], boot=st["boot"], problems=pb, cfg=render.CFG, now=time.time(), baseline=st["baseline"],
                         new=exposure.new_ports(st["net"], st["cont"], st["baseline"]), health=health, ai=ai)

    def shell_render(self, view, build, here, zoom, r, eff, cookie, pause, card, edit=False, custom=False):
        """One page of the shell: the top bar and the key figures (blocks the page is refreshed by), the view, the footer and the help. `build()`
        gives the View of a Map, CPU, Health or AI page (the page's own builder, which then returns its body and its controls, not a document).
        edit: the overview as the layout editor (no refresh, its own script); custom: the layout in force is the reader's own (the cards keep their order)."""
        ctx = self.shell_frame(r)
        feats = lambda f: render.CFG["features"].get(f, f != ui.CONSOLE_FLEET)  # noqa: E731 - the console's key 6 is not a web key
        visible = [c for c, _w in prefs.visible_cards(eff, [c for c in prefs.CARDS if cards.enabled(c, render.CFG)])]
        if view == "settings":
            v = self.settings_view(here, eff, cookie, r)
        elif view == "" and edit:
            v = self.edit_view(here, eff, ctx)
        elif view == "":
            v = self.overview_view(here, eff, ctx, r, pause, card, visible, custom)
        else:
            v = build()
        vhere = dict(v.here) if v.here is not None else dict({"view": view}, **here)
        pause = bool(vhere.get("pause", pause))
        if pause:
            vhere["pause"] = True
        host = nuc_config.host_label(render.CFG)
        link = lambda text, **kw: f'<a href="{html.escape(page_url(vhere, **kw))}">{text}</a>'  # noqa: E731
        back = urlsplit(page_url(vhere)).query
        setlink = lambda field, text, cur, **data: set_link(field, back, text, cur, **data)  # noqa: E731
        clock = time.strftime("%H:%M:%S")
        # the key figures, each a link to the card (or the view) it is about
        here_home = dict(here)
        tiles = []
        for k in cards.kpis(ctx, eff["kpis"]):
            if k.id in KPI_VIEW:
                href = page_url(dict(here_home, view=KPI_VIEW[k.id])) if feats(KPI_VIEW[k.id]) else ""
            elif KPI_CARD.get(k.id) in visible:
                href = ("" if view == "" and not card else page_url(here_home)) + "#c-" + KPI_CARD[k.id]
            else:
                href = ""
            tiles.append(htmlview.kpi_tile(k, href))
        stale = {pid for _s, pid in ctx.problem_ids()} & set(STALE_PROBLEMS)
        note = htmlview.banner("!", "some of the data is old or missing: a collector is not running?",
                               f'restart it: <code class="cmd">{html.escape(render.CMD.get("restart", ""))}</code>') if stale else ""
        top = htmlview.topbar(host, *self.shell_pill(ctx.problems), self.shell_tabs(ctx, here, view, r, feats), clock, "#help",
                              page_url(dict(here, view="settings")), view in QUIET_VIEWS, page_url(dict(here, view="hosts")) if self.fleet_on() else "")
        kpis = "" if view in QUIET_VIEWS else htmlview.kpis_block(tiles, note)
        # the page
        r_live = int(v.wait or r) if v.live and not pause else 0  # the meta refresh (inside <noscript>: with the scripts, they poll)
        tools = "".join(f'<span class="tl">{t}</span>' for t in v.tools)
        wall = bool(here["kiosk"]) and eff["density"] == "wall" and view not in PLAIN_VIEWS and not edit  # a screen on a wall: it scrolls by itself
        attrs = f' data-rotate="{wall_seconds(here["rotate"])}"' if wall else ""
        if (v.live or pause) and view not in PLAIN_VIEWS and not v.script:  # a graph reloads itself with its own script; a paused page can be resumed by it
            attrs += f' data-refresh="{int(v.wait or r)}" data-frag="{html.escape(page_url(vhere, frag="1"))}"'
        if pause:
            attrs += ' data-paused="1"'
        if edit:
            attrs += " data-edit"
        if v.grid:
            main = v.bar + f'<main class="grid"{attrs}>{v.body}</main>'
            blocks = v.body
        else:
            inner = v.body.replace("<main ", "<div ").replace("</main>", "</div>") if v.legacy else v.body  # one <main> a page: the old bodies' became <div>
            inner = (f'<div class="toolbar">{tools}</div>' if tools else "") + inner
            if view not in PLAIN_VIEWS and not v.script:  # the view is one block of the page, so that the poll can replace it
                inner = htmlview.block("div", "__view", "vb", inner)
                blocks = inner
            else:
                blocks = ""
            main = f'<main class="view{" legacy" if v.legacy else ""}"{attrs}>{inner}</main>'
        quiet = view in QUIET_VIEWS  # pages to change things on: no refresh or pause links (the Telegram page reloads by itself only while it waits)
        groups = ["refresh every " + self.every(link, r) if not quiet and not edit and not wall else "",
                  f'<a class="lnk" data-pause data-key="Z" aria-pressed="{"true" if pause else "false"}" href="'
                  + html.escape(page_url(vhere, pause=not pause)) + f'">{"resume" if pause else "pause"}</a>' if not quiet and not edit else "",
                  link("Done", edit=False) if edit else link("Edit layout", edit=True) if view == "" and not card else "",
                  f'<a class="lnk" href="{html.escape(app_url(dict(vhere, view=view if view in APP_VIEWS else "")))}">live app</a>'
                  if not quiet and not edit and not wall and not (view == "map" and vhere.get("as") == "graph") else "",
                  "text " + self.sizes(link, zoom),
                  f'<a class="lnk" href="{html.escape(page_url(dict(here, view="events")))}">events</a>' if not wall and not edit and view != "events" else "",
                  f'<a class="lnk" href="{wizard.link(1)}">setup guide</a>' if not wall and not edit else "",
                  '<span class="grp">theme: ' + " ".join(setlink("t" + code, label, eff["theme"] == name, theme=name) for name, label, code in THEMES) + "</span>",
                  '<span class="grp">density: ' + " ".join(setlink("d" + code, label, eff["density"] == name, density=name) for name, label, code in DENSITIES) + "</span>",
                  "Telegram setup" if view == "telegram" else
                  "read-only · AI actions" if render.CFG["features"].get("ai", True) and advisor.web_actions_on(render.CFG) else "read-only"]
        if wall:  # nobody clicks on a wall: no pause, no layout editor, no size, theme or density links; the way out is the keyboard
            groups = [f"refreshed every {r} s", "read-only"]
        if here["kiosk"]:
            groups.append(html.escape(render.KIOSK_HINT))
        scope = view if view in ("map", "cpu", "health", "ai", "events") else "global" if view in QUIET_VIEWS or view == "hosts" else "overview"
        groups_help = (ui.help_rows("editor", feats) + ui.help_rows("global", feats, bool(nuc_config.PORTABLE))) if edit \
            else ui.help_rows(scope, feats, bool(nuc_config.PORTABLE), pause)
        helps = htmlview.help_dialog(groups_help)
        tour = "" if view in QUIET_VIEWS or edit or here["kiosk"] else self.tour_banner()  # "New here?" until the guide is finished or skipped
        body = top + kpis + tour + '<div id="stale" class="stale-banner" role="status" hidden></div>' + main + htmlview.foot([g for g in groups if g], clock) + helps
        name = "layout" if edit else {"": "overview", "settings": "settings"}.get(view, view)
        scripts = [webjs.KEYS_JS, webjs.PREFS_JS, webjs.BUILDER_JS] if edit else \
            [webjs.REFRESH_JS, webjs.KEYS_JS, webjs.PREFS_JS] + ([v.script] if v.script else [])
        page = Page(htmlview.shell_doc(f"{host} · {name} · nuc-console", webcss.asset_path("app"), body, eff["theme"], eff["density"], zoom,
                                       int(time.time() // 600) % 3, here["kiosk"], "url" if here["ui"] else "cookie" if cookie != prefs.COOKIE_VERSION else "config",
                                       cookie if not here["ui"] and cookie != prefs.COOKIE_VERSION else "", r_live, v.cls, scripts, pause))
        page.csp = page_csp(scripts, shell=True, forms=v.forms or bool(tour))
        page.referrer = "same-origin" if v.forms or tour else "no-referrer"
        page.blocks = None if edit else top + kpis + blocks  # the editor has no refresh script: ?frag=1 gets the whole page
        return page

    @staticmethod
    def shell_pill(pb):
        """(state class, text) of the status pill: always there, the symbol besides the colour."""
        text, _code = render.status_pill(pb or [])
        state = "ok" if not pb else "err" if any(sev >= 2 for sev, _ in pb) else "warn"
        return state, text

    def tab_badges(self, ctx, r, feats, graph_too=True):
        """What the tabs have to say, as data: {"map": the Map's problems, "health": [errors, warnings] of the findings, "ai": "on", "down" or
        "unknown" while the AI is enabled}; a screen with nothing to say has no entry. graph_too: count the Map's problems (it builds the graph)."""
        out = {}
        try:
            if feats("map") and graph_too:
                out["map"] = graph.counts(self.map_graph(r)[0])["problems"]
            rep = ((ctx.health or {}).get("report") or {}).get("findings") if feats("health") else None
            if isinstance(rep, list):
                out["health"] = [sum(1 for f in rep if isinstance(f, dict) and f.get("level") == lv) for lv in ("err", "warn")]
            ai = ctx.ai if feats("ai") and isinstance(ctx.ai, dict) else {}
            if ai.get("enabled"):
                answer = (ai.get("probe") or {}).get("state") if isinstance(ai.get("probe"), dict) else None
                out["ai"] = "on" if answer == "answering" else "down" if answer == "down" else "unknown"
        except Exception as e:  # noqa: BLE001 - a badge is a nicety: the tab stays
            print("nuc-console web: badge error:", repr(e)[:200], file=sys.stderr)
        return out

    def shell_tabs(self, ctx, here, view, r, feats):
        """The tabs: a link per screen with its key, a badge where there is something to say (the Map's problems, the Health findings, the AI)."""
        data, badges = self.tab_badges(ctx, r, feats, view not in QUIET_VIEWS), {}
        if "map" in data:
            badges["map"] = str(data["map"]) if data["map"] else ""
        if "health" in data:
            err, warn = data["health"]
            badges["health"] = " ".join(x for x in (f'<span class="s-err">✖{err}</span>' if err else "", f'<span class="s-warn">!{warn}</span>' if warn else "") if x)
        if "ai" in data:
            badges["ai"] = {"on": '<span class="s-ok">●</span> on', "down": '<span class="s-err">✖</span> down'}.get(data["ai"], '<span class="s-unknown">?</span>')
        out = []
        for digit, name in ui.screen_keys(feats):
            href = page_url(dict(here, view=name)) if name != "overview" else page_url(here)
            out.append(htmlview.tab(digit, TAB_TITLES[name], href, view == ("" if name == "overview" else name), badges.get(name, "")))
        if self.fleet_on():  # the sixth tab, only while there are hosts to watch (ui.SCREENS is the console's list: the console gets its own key)
            try:
                mark = webhosts.badge(self.fleet_doc())
            except Exception as e:  # noqa: BLE001 - a badge is a nicety: the tab stays
                print("nuc-console web: hosts badge error:", repr(e)[:200], file=sys.stderr)
                mark = ""
            out.append(htmlview.tab("6", "Hosts", page_url(dict(here, view="hosts")), view == "hosts", mark))
        if feats("apps"):  # web only, like Hosts: the console has no such screen
            out.append(htmlview.tab("7", "Apps", page_url(dict(here, view="apps")), view == "apps"))
        return out

    def overview_view(self, here, eff, ctx, r, pause, only, visible, custom=False):
        """The overview: the cards in the order the preferences give (by severity, or fixed), each the body the console draws for it (the
        components come later), in a grid. only: one card in full (?card=). custom: the layout is the reader's own (the editor's): the cards
        stay where they put them, whatever the order preference says."""
        k = DETAIL_K.get(eff["density"], -2)
        if only:
            order = [(only, 4)] if cards.enabled(only, render.CFG) else []
        else:
            order = prefs.visible_cards(eff, [c for c in prefs.CARDS if cards.enabled(c, render.CFG)])
        built = [self.shell_card(ctx, cid, w, k, here, bool(only)) for cid, w in order]
        if eff["order"] == "severity" and not only and not custom:
            built.sort(key=lambda x: STATE_RANK.get(x[0], 3))  # stable: equal states keep the layout's order
        body = "".join(x[1] for x in built)
        vhere = dict(here, pause=pause, card=only)
        if only:
            body = body or '<p class="sm">this card is not shown: its feature is off in config.ini ([features])</p>'
        return View(body, ['<a href="%s">&larr; overview</a>' % html.escape(page_url(here))] if only else [], vhere, True, grid=True, legacy=False)

    def edit_view(self, here, eff, ctx):
        """The layout editor: the overview's cards in the order of the layout (never by severity), each with its own buttons (earlier, later,
        narrower, wider, hide: plain links, `?set=e<step>`), then the hidden cards, each with a button to show it. Every control is a link:
        without JavaScript a click is a step on the server that comes back here; BUILDER_JS turns the same links into changes of the page."""
        k = DETAIL_K.get(eff["density"], -2)
        vhere = dict(here, edit=True)
        back = urlsplit(page_url(vhere)).query
        esc = html.escape
        lay = prefs.layout_of(eff, [c for c in prefs.CARDS if cards.enabled(c, render.CFG)])
        title = lambda cid: cards.CARDS[cid].title if cid in cards.CARDS else cid  # noqa: E731

        def controls(cid, hidden=False):
            def link(op, glyph, what, attr):
                return (f'<a class="eb" {attr} href="{esc(set_url(prefs.edit_field(op, cid), back))}" aria-label="{esc(what)}: {esc(title(cid))}" '
                        f'title="{esc(what)}">{glyph}</a>')
            show = (f'<a class="eb eb-hide" data-hide href="{esc(set_url(prefs.edit_field("w" if hidden else "h", cid), back))}" '
                    f'aria-label="{esc(title(cid))}: hide or show" title="Hide or show"><span class="t-hide">\u2715</span><span class="t-show">show</span></a>')
            return ('<div class="ectl" role="group" aria-label="Layout of ' + esc(title(cid)) + '"><span class="grip" data-drag aria-hidden="true" title="Drag to move">'
                    '\u283f</span>' + link("u", "\u2191", "Earlier", "data-earlier") + link("d", "\u2193", "Later", "data-later")
                    + link("s", "\u2212", "Narrower", "data-shrink") + '<span class="wv" aria-hidden="true"></span>' + link("g", "+", "Wider", "data-grow")
                    + show + '<span class="grip rz" data-size aria-hidden="true" title="Drag to resize">\u2194</span></div>')
        built = [self.shell_card(ctx, cid, w, k, here, False, controls(cid))[1] for cid, w in lay["layout"]]
        for cid in lay["hidden"]:
            if cards.enabled(cid, render.CFG):  # built like the others (showing it with the script needs its body); the style sheet hides the body
                built.append(self.shell_card(ctx, cid, lay.get("hidden_w", {}).get(cid, 1), k, here, False, controls(cid, True), True)[1])
        done, reset = page_url(here), set_url("ereset", back)
        bar = ('<section class="ebar" aria-label="Layout editor"><div class="eh"><h2>Edit layout</h2>'
               f'<a class="lnk" href="{esc(done)}">Done</a><a class="lnk" data-set href="{esc(reset)}">Reset layout</a></div>'
               '<p class="hintl">Each card has its own buttons: \u2191 \u2193 move it, \u2212 + make it narrower or wider (1 to 4 columns), '
               '\u2715 hides it, and a hidden card has a <b>show</b> button. With JavaScript you can also drag a card by its \u283f handle, drag its '
               'right edge to resize it, or focus a card and press Space, then the arrow keys, + and \u2212, x and Esc (<a href="#help">help</a>). '
               'Every change is saved at once.</p>'
               '<p class="hintl">While a layout is in force (yours or config.ini\'s) the cards stay in this order (the order is fixed), instead of moving by '
               'severity, unless the order is set to severity. <b>Reset layout</b> brings the preset\'s back.</p><p id="live" class="sr-only" role="status" aria-live="polite"></p></section>')
        return View("".join(built), [], vhere, False, grid=True, legacy=False, bar=bar)

    def exec_info(self, here):
        """What the Execute button of the ATTENTION card needs (htmlview.executing), or None when [web] fix_actions is off."""
        if not fixactions.available(render.CFG):
            return None
        return {"run": lambda pid: fixactions.item(pid, render.CFG), "csrf": self.csrf, "back": urlsplit(page_url(here)).query, "note": self.fix_notice()}

    def shell_card(self, ctx, cid, size, k, here, full, tools="", off=False):
        """(state, the article) of one card: the lines the console has always drawn for it (cards.build), colours as spans. A card that fails is
        shown unknown, with the reason in the log. tools: the editor's buttons of the card (the body is then not clickable); off: the editor lists it as hidden."""
        try:
            width = WEB_COLS
            card = cards.build(cid, ctx, k if not full else -2, cards.Caps(width, bool(full)))
            if card.body and all(isinstance(x, ui.Raw) for x in card.body):  # not built of components yet: the console's text, colours as spans
                width = CARD_COLS.get(size, 104)
                card = cards.build(cid, ctx, k if not full else -2, cards.Caps(width, bool(full)))
                lines, cut = ansi.card_lines(card, width)
                note, inner = htmlview.ansi_card(lines)
            else:  # built of components: the web draws them itself, whatever the card is
                parts = wall_trim(card.body) if k == DETAIL_K["wall"] and not full else card.body
                with htmlview.executing(self.exec_info(here) if cid == "attention" else None):  # the Execute button: ATTENTION only
                    note, inner, cut = "", htmlview.exec_note() + "".join(htmlview.html(x) for x in parts), card.truncated or parts is not card.body
            wall = k == DETAIL_K["wall"]  # nobody can click on a wall: no link to the whole card
            more = f'<a href="{html.escape(page_url(dict(here, card=cid)))}">… the whole card</a>' if cut and not full and not wall else ""
            rows = 0 if tools or full else htmlview.est_rows(inner + (f"<p>{more}</p>" if more else ""), size, card.note or note, wall)  # the editor's cards and a card on its own do not pack
            return card.state, htmlview.card_article(cid, card.title, card.note or note, card.state, size, inner, more, tools, off, rows)
        except Exception as e:  # noqa: BLE001 - a broken card must not take the page down
            print("nuc-console web: card %s error: %r" % (cid, e), file=sys.stderr)
            entry = cards.CARDS.get(cid)
            return "unknown", htmlview.card_article(cid, entry.title if entry else cid, "", "unknown", size, '<p class="sm">this card could not be drawn (see the service log)</p>', "", tools, off)

    def settings_view(self, here, eff, cookie, r):
        """The settings page: the appearance (every choice a link: /?set=), what to export, and what this machine is (read-only)."""
        vhere = dict(here, view="settings")
        back = urlsplit(page_url(vhere)).query
        esc = html.escape
        href = lambda field: esc(set_url(field, back))  # noqa: E731
        _, source = prefs.effective(render.CFG.get("ui"), cookie if cookie != prefs.COOKIE_VERSION else "", here["ui"])
        where = lambda f: f'<span class="src sm">{esc(SOURCE_WORDS[source[f]])}</span>'  # noqa: E731

        def group(title, field, options, hint=""):
            opts = [(text, set_url(code, back), eff[field] == value, " data-set" + "".join(f' data-{k}="{esc(v)}"' for k, v in data.items()))
                    for text, code, value, data in options]
            live = field in ("theme", "density")  # switched in place by PREFS_JS: the chosen one stays a link, to come back to it
            return (f'<div class="fs"><span class="lab">{esc(title)} {where(field)}</span>' + htmlview.seg(title, opts, live)
                    + (f'<p class="hintl">{esc(hint)}</p>' if hint else "") + "</div>")
        theme = group("Theme", "theme", [(label.capitalize(), "t" + code, name, {"theme": name}) for name, label, code in THEMES])
        dens = group("Density", "density", [(label.capitalize(), "d" + code, name, {"density": name}) for name, label, code in DENSITIES],
                     "Wall hides the small print and cuts long lists to 3 lines; compact fits more.")
        preset = group("Preset", "preset", [(name.capitalize(), "p" + prefs.PRESET_CODES[name], name, {}) for name in prefs.PRESETS],
                       "A preset is a layout, a set of key figures and the cards it hides; choosing one drops your own layout and key figures.")
        order = group("Order", "order", [("By severity", "o" + prefs.ORDER_CODES["severity"], "severity", {}), ("Fixed", "o" + prefs.ORDER_CODES["fixed"], "fixed", {})],
                      "By severity: what needs you comes first. Fixed: the layout's order, nothing moves. A layout of your own (from this browser, "
                      "the link or config.ini) means fixed, unless you choose By severity here."
                      + (" You have a layout, so for now the cards stay in its order." if prefs.custom_layout(source, eff["order"]) else ""))
        start = group("Start view", "start_view", [(TAB_TITLES[n], "v" + prefs.VIEW_CODES[n], n, {}) for n in prefs.VIEWS])
        cur, boxes = list(eff["kpis"]), []
        for kid in prefs.KPI_IDS:
            label, on = esc(cards.KPI_LABELS.get(kid, kid)), kid in cur
            new = [x for x in cur if x != kid] if on else cur + [kid]
            ok = bool(new) and len(new) <= prefs.MAX_KPIS
            inner = f'<span class="box" aria-hidden="true">{"✔" if on else "+"}</span> {label}'
            why = f"all {prefs.MAX_KPIS} places are taken: untick one first" if new else "at least one key figure stays"
            link_ = (f'<a href="{href("k" + "_".join(prefs.KPI_CODES[x] for x in new))}" data-set>{inner}</a>' if ok
                     else f'<span aria-disabled="true" title="{esc(why)}">{inner}</span>')
            boxes.append(f'<li class="{"on" if on else "off"}">{link_}' + (f'<span class="o">{cur.index(kid) + 1}</span>' if on else "") + "</li>")
        full = len(cur) >= prefs.MAX_KPIS  # a ninth cannot be added: say so, or the + of the others looks broken
        kpis = (f'<div class="fs"><span class="lab">Key figures (at most {prefs.MAX_KPIS}, shown in the order chosen) {where("kpis")}</span>'
                + (f'<p class="hintl" id="kpi-full">All {prefs.MAX_KPIS} places are taken: untick one (✔) to make room, then add another (+).</p>'
                   if full else "") + f'<ul class="kchk">{"".join(boxes)}</ul></div>')
        edit_href = esc(page_url(dict(here, view="", edit=True)))
        layout = (f'<div class="fs"><span class="lab">Layout {where("layout")}</span><div><a class="lnk" href="{edit_href}">Edit layout</a></div>'
                  '<p class="hintl">Move, resize and hide the cards of the overview. It is kept in this browser; a preset or Reset layout brings the preset\'s back.</p></div>')
        export = prefs.export_ini(eff)
        appearance = (f'<section class="sec" aria-labelledby="sec-app"><h3 class="sech" id="sec-app">Appearance</h3>{theme}{dens}{preset}{layout}{order}{start}{kpis}'
                      f'<div class="fs expo"><span class="lab" id="exp-lab">Export</span><pre id="export" tabindex="0" aria-labelledby="exp-lab">{esc(export)}</pre>'
                      f'<button type="button" class="lnk" data-copy="#export" data-done="Copied" data-fail="Selected: press Ctrl+C">Copy</button>'
                      f'<code class="ck-v" id="cookie-v">{esc(cookie)}</code>'
                      f'<p class="hintl">Saved in this browser (the cookie above). To make it everyone\'s default, paste the block into config.ini.</p></div>'
                      f'<div class="fs"><a class="lnk" data-set href="{href("reset")}">Reset to the defaults</a></div></section>')
        feats, forms = self.features_html(back)
        guide = (f'<section class="sec" aria-labelledby="sec-guide"><h3 class="sech" id="sec-guide">Setup guide</h3><p class="hintl">What the screens show, what is on and off '
                 f'and what each piece costs, in five short steps. <a class="lnk" href="{wizard.link(1)}">Open the setup guide</a></p></section>')
        return View(f'<div class="settings">{guide}{appearance}{feats}{self.config_html(back)}{self.alerts_html(here)}{self.hosts_settings_html()}{self.about_html(here)}</div>', [],
                    vhere, False, forms=forms, legacy=False)

    def features_html(self, back, to=""):
        """(the 'Screens and sections' block of the settings page, whether it has forms): every [features] switch with its state in words and a
        symbol; in a portable run (the desktop app) a button that turns it on or off (a form posting to /settings/feature with the CSRF token),
        in an installation the switches as they are and how to change them (config.ini is the administrator's: the page never writes it)."""
        esc, feats = html.escape, render.CFG["features"]
        mode, why = nuc_config.settings_mode(token=self.token)
        ok, overlay = bool(mode), mode == "overlay"
        path = nuc_config.config_path()
        base = nuc_config.load(path, overlay=False)["features"] if overlay else {}  # config.ini alone: the page can only switch off what it says on
        hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v, quote=True)}">' for k, v in (("csrf", self.csrf), ("back", back), ("to", to)) if v or k != "to")
        rows = []
        for key, title, what in FEATURE_WORDS:
            on = bool(feats.get(key, True))
            state = f'<span class="fs-st {"on" if on else "off"}">{("✔ on" if key != "fleet" or render.CFG.get("hosts") else "✔ on (no [hosts])") if on else "○ off"}</span>'
            ctl = (f'<form class="f" method="post" action="/settings/feature">{hidden}<input type="hidden" name="name" value="{key}">'
                   f'<input type="hidden" name="on" value="{"no" if on else "yes"}"><button class="btn{"" if on else " pri"}" type="submit">'
                   f'{"Turn off" if on else "Turn on"}</button></form>' if ok else "")
            if overlay:
                mine = "features." + key in render.CFG.get("overlaid", {})
                ctl = (f'<span class="sm">set from this page</span><form class="f" method="post" action="/settings/reset">{hidden}'
                       f'<input type="hidden" name="reset" value="features.{key}"><button class="btn" type="submit">Reset to config.ini</button></form>'
                       if mine else ctl if base.get(key, True) else '<span class="sm">off in config.ini</span>')
            rows.append(f'<li class="{"on" if on else "off"}" data-feature="{key}"><span class="ft"><b>{esc(title)}</b> <span class="sm">{esc(what)}</span></span>'
                        f'{state}{ctl}</li>')
        if overlay:
            note = (f'<code class="cmd">{esc(path)}</code> is the administrator\'s and stays as it is: what you switch <b>off</b> here is kept in '
                    f'<code class="cmd">{esc(nuc_config.overlay_path())}</code> and marked <i>set from this page</i>; <b>Reset to config.ini</b> undoes it '
                    '(an administrator can also delete that file). A switch that config.ini turns off can only be turned on there. The screens follow at '
                    'once, the collector within 10 seconds, and a section that is off is not drawn, raises no alarm and is not collected.')
        elif ok:
            note = (f'Saved in <code class="cmd">{esc(path)}</code> as you click (the rest of the file stays as it is): the screens follow at once, '
                    'the collector within 10 seconds. A section that is off is not drawn, raises no alarm and is not collected.')
        else:
            restart = render.CMD.get("restart") or "restart nuc-console"
            note = (f'Read-only here ({esc(why)}): edit <b>[features]</b> in <code class="cmd">{esc(path)}</code>, then '
                    f'<code class="cmd">{esc(restart)}</code>.')
        if to:  # inside the setup guide's step: the same list and the same forms, without a section of its own
            return f'<p class="hintl">{note}</p><ul class="feats">{"".join(rows)}</ul>', ok
        html_ = (f'<section class="sec" id="features" aria-labelledby="sec-feat"><h3 class="sech" id="sec-feat">Screens and sections</h3>'
                 f'<p class="hintl">{note}</p><ul class="feats">{"".join(rows)}</ul></section>')
        return html_, ok

    def tour_banner(self):
        """The "New here?" banner: until the setup guide was finished or skipped (the marker), on the shell's pages."""
        return "" if wizard.state() else wizard.banner_html(self.csrf)

    def setup_page(self, here, step):
        """The View of the setup guide's step (wizard.step_html): the facts are read from the configuration in force now. Step 4 carries the settings
        page's own forms (features_html, config_row: /settings/feature and /settings/config, with to=setup) when this run may write, else the lines to
        put in config.ini; nothing here writes by itself."""
        there = dict(here, view="setup", step=step)
        cfg = render.CFG
        f = wizard.facts(cfg, token=self.token, serving=True)
        x = {"path": nuc_config.config_path(), "overlay": nuc_config.overlay_path(), "marker": wizard.marker_path(),
             "apply": render.CMD.get("apply") or render.CMD["restart"], "note": None}
        forms = True  # the Finish and Skip buttons
        if step == 4 and f["mode"]:
            esc, overlay = html.escape, f["mode"] == "overlay"
            note = self.config_note if self.config_note and time.time() - self.config_note["at"] < CONFIG_NOTE_S and self.config_note["section"] == "ui" else None
            typed = note["form"] if note and not note["ok"] else {}
            x["note"] = note
            x["features"], _ = self.features_html("", to="setup")
            rows = "".join(self.config_row(confedit.KEY[("ui", n)], typed.get(n), True, overlay) for n in ("preset", "kpis", "theme", "density"))
            hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v, quote=True)}">' for k, v in (("csrf", self.csrf), ("to", "setup"), ("section", "ui")))
            x["ui"] = (f'<form class="cfgf" method="post" action="/settings/config">{hidden}{rows}'
                       '<div class="cfgb"><button class="btn pri" type="submit">Save</button></div></form>')
        return View(wizard.step_html(step, cfg, f, x, self.csrf), [], there, False, forms=forms, legacy=False)

    def setup_action(self, act, form):
        """POST /setup/finish | /setup/skip: write the marker (wizard.mark; a folder that will not take it only means the banner comes back) and go
        home (to=app: the live app). It changes no setting."""
        wizard.mark("finished" if act == "finish" else "skipped")
        with self.lock:
            self.cache.clear()
        return APP_PATH if ((form.get("to") or [""])[0]) == "app" else "/"

    def config_html(self, back):
        """The settings page's 'config.ini' block: every key of every section (confedit.KEYS) with its value in force, what it does, the values
        it takes, its default and when a change applies. In a portable run (the desktop app) each section is a form posting to
        /settings/config with the CSRF token; the locks and the keys only an installation reads are shown, not offered. In an installation
        the same, read-only, with the file to edit and how to restart. A section opens by itself after a save, with what the save did."""
        esc, cfg = html.escape, render.CFG
        mode, why = nuc_config.settings_mode(token=self.token)
        ok, overlay = bool(mode), mode == "overlay"
        path = nuc_config.config_path()
        note = self.config_note if self.config_note and time.time() - self.config_note["at"] < CONFIG_NOTE_S else None
        hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v, quote=True)}">' for k, v in (("csrf", self.csrf), ("back", back)))
        blocks = []
        for sec, title, what in confedit.SECTIONS:
            mine = note if note and note["section"] == sec else None
            typed = mine["form"] if mine and not mine["ok"] else {}  # a refused post: the page shows what was typed, to fix it
            form_ok = ok and (not overlay or any(k.editable(True) for k in confedit.BY_SECTION.get(sec, ())))  # an installation: allowlisted sections only
            if sec in confedit.MAPS:
                text = typed.get("text", confedit.map_text(cfg, sec))
                body = (f'<textarea class="cmap" id="f-{sec}" name="text" rows="{max(3, min(12, text.count(chr(10)) + 2))}" maxlength="1200" '
                        f'spellcheck="false" autocomplete="off" aria-label="[{sec}]">{esc(text)}</textarea>' if form_ok and not overlay
                        else f'<pre class="cmap">{esc(text)}</pre>' if text else '<p class="hintl">Nothing in this section.</p>')
                body = f'<div class="ck wide">{body}</div>'
            else:
                body = "".join(self.config_row(key, typed.get(key.name), ok, overlay) for key in confedit.BY_SECTION[sec])
            if mine:
                body = (f'<div class="cfgn {"ok" if mine["ok"] else "bad"}" role="status">'
                        + "<br>".join(esc(x) for x in mine["lines"]) + "</div>" + body)
            if form_ok:
                body = (f'<form class="cfgf" method="post" action="/settings/config">{hidden}<input type="hidden" name="section" value="{sec}">'
                        f'{body}<div class="cfgb"><button class="btn pri" type="submit">Save [{sec}]</button></div></form>')
            blocks.append(f'<details class="cfgs" id="cfg-{sec}"{" open" if mine else ""}><summary><code>[{sec}]</code> {esc(title)}</summary>'
                          f'<p class="hintl">{esc(what)}</p>{body}</details>')
        if overlay:
            head = (f'What <code class="cmd">{esc(path)}</code> sets, key by key. It is the administrator\'s and this page never writes it, but the '
                    'presentation keys ([dashboard], [ui], [display] zoom) can be changed here: the new value is kept in '
                    f'<code class="cmd">{esc(nuc_config.overlay_path())}</code>, marked <i>set from this page</i>, and laid over config.ini. '
                    '<b>Reset to config.ini</b> drops it; a value equal to config.ini\'s is not kept. Everything else (web, telegram, ai, expose, '
                    f'webapps, the locks) is read-only: edit the file, then <code class="cmd">{esc(render.CMD.get("apply") or render.CMD["restart"])}</code>. '
                    '[features] is <a class="lnk" href="#features">Screens and sections</a> above.')
            if render.CFG.get("overlaid"):
                head += ('<form class="f" method="post" action="/settings/reset">' + hidden + '<input type="hidden" name="reset" value="*">'
                         '<button class="btn" type="submit">Reset everything set from this page</button></form>')
        elif ok:
            head = (f'Every key of <code class="cmd">{esc(path)}</code>, section by section: <b>Save</b> writes the keys of that section you changed, '
                    'and nothing else of the file (its comments stay). A value is checked before it is written: one the dashboard would not '
                    'take is refused, and the file stays as it was. [features] is <a class="lnk" href="#features">Screens and sections</a> above.')
        else:
            head = (f'What <code class="cmd">{esc(path)}</code> sets, key by key, and what each one does. Read-only here ({esc(why)}): edit the file, '
                    f'then apply it: <code class="cmd">{esc(render.CMD.get("apply") or render.CMD["restart"])}</code>. [features] is <a class="lnk" href="#features">Screens '
                    'and sections</a> above.')
        return (f'<section class="sec" id="config" aria-labelledby="sec-cfg"><h3 class="sech" id="sec-cfg">config.ini</h3>'
                f'<p class="hintl">{head}</p><div class="cfgl">{"".join(blocks)}</div></section>')

    @staticmethod
    def config_row(key, typed, ok, overlay=False):
        """One key of the config.ini block: its name, its value (a control when the page may change it), and what it does, the values it takes,
        its default and when a change applies."""
        esc, cur = html.escape, confedit.value(render.CFG, key)
        v = cur if typed is None else typed
        fid = f"f-{key.section}-{key.name}"
        dflt = "default " + key.default if key.default and key.default != ", ".join(key.choices) else "default: all, in this order" if key.default else ""
        when = confedit.APPLIES[key.applies] if (ok and (not overlay or key.editable(True))) or key.applies in (confedit.LOCK, confedit.NOTIFIER) else ""  # installed: all at the restart
        meta = [x for x in (key.values(), dflt, when) if x]
        hint = f'<p class="hintl">{esc(key.what)}' + (f' <span class="sm">{esc(" · ".join(meta))}</span>' if meta else "") + "</p>"
        if not (ok and key.editable(overlay)):
            shown = f'<code class="cv">{esc(cur)}</code>' if cur else '<span class="sm">not set</span>'
            return f'<div class="ck cko" id="k-{key.section}-{key.name}"><span class="cn"><code>{key.name}</code></span>{shown}{hint}</div>'
        if key.kind in (confedit.BOOL, confedit.CHOICE):
            opts = list(confedit._YESNO if key.kind == confedit.BOOL else key.choices)
            if key.unset:
                opts.insert(0, "")
            if v not in opts:  # a value the file has that the page does not list (kiosk): shown as it is, kept unless changed
                opts.insert(0, v)
            ctl = (f'<select id="{fid}" name="{key.name}">' + "".join(
                f'<option value="{esc(o, quote=True)}"{" selected" if o == v else ""}>{esc(o or "not set (default " + key.default + ")")}</option>'
                for o in opts) + "</select>")
        elif key.kind == confedit.INT:
            lo = 0 if key.zero else key.lo
            ctl = f'<input id="{fid}" name="{key.name}" type="number" min="{lo}" max="{key.hi}" step="1" value="{esc(v, quote=True)}" required>'
        else:
            ctl = (f'<input id="{fid}" name="{key.name}" type="text" maxlength="{confedit.MAX_TEXT}" spellcheck="false" autocomplete="off" '
                   f'value="{esc(v, quote=True)}"' + (f' placeholder="{esc(key.default, quote=True)}"' if key.default else "") + ">")
        if overlay and f"{key.section}.{key.name}" in render.CFG.get("overlaid", {}):
            ctl += (' <span class="sm">set from this page</span> <button class="btn" type="submit" formaction="/settings/reset" formnovalidate '
                    f'name="reset" value="{key.section}.{key.name}">Reset to config.ini</button>')
        return f'<div class="ck" id="k-{key.section}-{key.name}"><label class="cn" for="{fid}"><code>{key.name}</code></label>{ctl}{hint}</div>'

    def alerts_html(self, here):
        """The settings page's 'Phone alerts' block: are the Telegram alerts on and do they reach a phone (the Telegram page's state, in words and
        a pill), what the setup takes, and the way to the Telegram page, where the steps, the pairing and the test are."""
        esc = html.escape
        try:
            snap = tgweb.engine().snapshot()
            state, line = tgweb.state_of(snap)
        except Exception as e:  # noqa: BLE001 - the block says it cannot tell, the page stays
            print("nuc-console web: telegram state error: %r" % (e,), file=sys.stderr)
            state, line = "down", "the notifier's state cannot be read"
        pill, cls = {"on": ("ON", "g"), "off": ("OFF", "d"), "unpaired": ("NOT PAIRED", "y"), "failing": ("FAILING", "r"), "down": ("DOWN", "r")}[state]
        go = esc(page_url(dict(here, view="telegram")) + "#tg")
        label = "Telegram alerts" if state == "on" else "Set up Telegram alerts" if state in ("off", "unpaired") else "Check the Telegram alerts"
        return ('<section class="sec" id="alerts" aria-labelledby="sec-alerts"><h3 class="sech" id="sec-alerts">Phone alerts</h3>'
                '<p class="hintl">New and resolved ATTENTION problems of this machine on your phone, through a Telegram bot of your own (free, about '
                'two minutes): create the bot with @BotFather, pair it with your @username, press Start, send a test. The Telegram page walks you '
                'through it. The machine only sends: it never reads your messages.</p>'
                f'<div class="fs"><span><span class="pl {cls} big">{pill}</span> {esc(line)}</span>'
                f'<div><a class="btn pri" href="{go}">{esc(label)}</a></div></div></section>')

    def hosts_settings_html(self):
        """The settings page's 'Hosts' section (read-only), only while the fleet is on."""
        if not self.fleet_on():
            return ""
        try:
            return webhosts.settings_html(render.CFG.get("hosts") or [], self.fleet_doc())
        except Exception as e:  # noqa: BLE001 - the page stays
            print("nuc-console web: hosts settings error:", repr(e)[:200], file=sys.stderr)
            return ""

    def hosts_page(self, here, host):
        """The Hosts page of the shell (webhosts.page_html): one card per configured host from the poller's cache, worst first; host=<id> one in detail."""
        try:
            body = webhosts.page_html(self.fleet_doc(), here, host)
        except Exception as e:  # noqa: BLE001 - a broken cache must not take the page down
            print("nuc-console web: hosts render error:", repr(e)[:200], file=sys.stderr)
            body = '<p class="sm">the Hosts page could not be drawn (see the service log)</p>'
        return View(body, [], dict({"view": "hosts", "host": host}, **here), True, legacy=False)

    def apps_page(self, here, host):
        """The Applications page of the shell (webapps_page.page_html): apps.ini and the listeners, with the links this browser can open
        (apps.build). It is never refreshed in place: its links are external, which the fragment does not accept."""
        try:
            st = render.snapshot(0)
            if render.DEMO:
                import demo
                render.demo_defaults()
                catalog, hosts, warnings = apps.parse_catalog(demo.APPS_INI)
            else:
                catalog, hosts, warnings = apps.load_catalog(apps.catalog_path())
            body = webapps_page.page_html(apps.build(catalog, st["net"], st["cont"], host, hosts, token=bool(self.token),
                                                      console_port=self.server_address[1]), warnings, host)
        except Exception as e:  # noqa: BLE001 - a broken state must not take the page down
            print("nuc-console web: apps render error:", repr(e)[:200], file=sys.stderr)
            body = '<p class="sm">the Applications page could not be drawn (see the service log)</p>'
        return View(body, [], dict({"view": "apps"}, **here), False, legacy=False)

    def about_html(self, here=None):
        """'About this machine': what the machine is and how it is set up, read-only (this page changes nothing on it)."""
        esc, cfg, here = html.escape, render.CFG, here or {}
        code = lambda t: f'<code class="cmd">{esc(t)}</code>'  # noqa: E731
        portable = nuc_config.PORTABLE
        conf = os.environ.get("NUC_CONSOLE_CONFIG") or (os.path.join(os.path.abspath(portable), "config.ini") if portable else nuc_config.DEFAULT_PATH)
        upd = "bin/nuc-console-update" if portable else "nuc-console-update"
        rows = [("version", f"<b>nuc-console {esc(nuc_config.VERSION)}</b> <span class=\"sm\">to update, run {code(upd)} yourself: nothing here goes online</span>"),
                ("mode", ("portable run: config, state and baseline are in " + code(os.path.abspath(portable))) if portable
                 else "installed on this machine"),
                ("config", code(conf) + " " + ('<span class="s-err">unreadable: %s</span>' % esc(cfg["config_error"]) if cfg.get("config_error")
                                               else '<span class="s-ok">read, no errors</span>' if os.path.exists(conf)
                                               else '<span class="sm">no file: the defaults are in use</span>'))]
        bind = self.server_address[0]
        loop = is_loopback(bind)
        rows.append(("web access", ("loopback only (" + esc(bind) + ")" if loop else esc(bind)) + (", a token is required" if self.token else
                                                                                               ", no token" if loop else "")))
        if self.peers.path:  # read-only: the labels and when each was last used (a token is never shown; there is no access log by design)
            rows.append(("peer tokens", self.peers_text()))
        d = cfg.get("display") or {}
        rows.append(("display", f'mode {esc(d.get("mode", "browser"))} · zoom {int(self.zoom)}%'))
        rows.append(("Telegram", esc(self.telegram_text()) + ' · <a class="lnk" href="%s">Telegram page</a>' % esc(page_url(dict(here, view="telegram")))))
        locked = not advisor.web_actions_on(cfg)
        rows.append(("AI buttons", ('<span class="s-warn">locked by the admin</span> ([ai] web_actions = no): the AI page only shows' if locked else
                                    "allowed ([ai] web_actions = yes): the AI page can switch the AI on and off, ask and delete models")
                     if cfg["features"].get("ai", True) else "the AI screen is off ([features] ai = no)"))
        dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
        return (f'<section class="sec" aria-labelledby="sec-about"><h3 class="sech" id="sec-about">About this machine</h3>'
                f'<p class="sm">Read-only: this page changes nothing on the machine.</p><dl class="about">{dl}</dl></section>')

    def peers_text(self):
        """The settings page's line about [web] peer_tokens_file: label, scope and last use of each token (HTML, escaped); never a token."""
        items = []
        for label, scope, age, wall in self.peers.last():
            used = "never used" if age is None else "last used %s ago (%s)" % (ui.fmt_ago(age), time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(wall)))
            items.append("<b>%s</b> · %s · %s" % (html.escape(label), html.escape(scope), html.escape(used)))
        note = "" if self.peers.ignored == 0 else " (the file is refused: see the service log)" if self.peers.ignored < 0 else \
            " (%d line%s ignored: see the service log)" % (self.peers.ignored, "" if self.peers.ignored == 1 else "s")
        return ("<br>".join(items) or "none") + html.escape(note)

    @staticmethod
    def telegram_text():
        """The notifier as the settings say it: off, or what its status.json shows (render.telegram_state)."""
        if not render.telegram_on():
            return "off ([telegram] enabled = no)"
        state, why = render.telegram_state(time.time())
        return {"ok": "on, paired and sending", "unreadable": "on; this account cannot read its status",
                "unpaired": "on, but not paired: pair it on the Telegram page", "down": "on, but the notifier is not running"}.get(
            state, "failing for " + why)

    @staticmethod
    def sizes(link, zoom):
        i = ZOOMS.index(zoom)
        return (link("A−", zoom=ZOOMS[i - 1]) if i else "A−") + f" {zoom}% " + (link("A+", zoom=ZOOMS[i + 1]) if i + 1 < len(ZOOMS) else "A+")

    @staticmethod
    def every(link, r):
        lo, hi = nuc_config.REFRESH_MIN, nuc_config.REFRESH_MAX  # − = more often, + = less often
        return (link("−", refresh=r - 1) if r > lo else "−") + f" {r}s " + (link("+", refresh=r + 1) if r < hi else "+")

    def cpu_native(self, here, r, sort, sel):
        """The CPU screen of the shell: the screen's components (screens.cpu_view, the model the console draws too) as HTML, no <pre>: key
        figures, the CPUs, the temperatures and the process table, whose column heads are the sort links (data-key: the keymap's letters) and
        whose rows are links (sel= shows that process's details beside it, the selected row closes them)."""
        esc = html.escape
        chere = {"view": "cpu", "sort": "" if sort == "cpu" else sort, "sel": sel}
        chere.update(here)
        try:
            nodes, sel = self.cpu_nodes(chere, sort, sel)
            chere["sel"] = sel
            body = '<div class="scr scr-cpu">' + "".join(htmlview.html(node) for node in nodes) + "</div>"
        except Exception as e:  # noqa: BLE001 - a broken state must not take the page down
            print("nuc-console web: cpu render error:", repr(e)[:200], file=sys.stderr)  # detail to the journal, not to the page
            body = '<p class="sm">render error (see the service log)</p>'
        tools = [f'<a href="{esc(page_url(chere, sel=""))}">close details</a>'] if sel else []  # no sel: the rows are links, nothing to say
        return View(body, tools, chere, True, legacy=False)

    def cpu_nodes(self, chere, sort, sel):
        """(the CPU screen's components for the web, the selected pid if that process still exists else ''): screens.cpu_view at the web's size,
        its column heads sort links and its rows selection links, made from chere (the page's parameters). The page and the data API draw these."""
        d = self.cpu_feed.read()
        sel = sel if sel and int(sel) in {p["pid"] for p in d["procs"]["procs"]} else ""  # no such process (any more): dropped
        chere = dict(chere, sel=sel)
        links = screens.CpuLinks(lambda by: page_url(chere, sort="" if by == "cpu" else by), lambda pid: page_url(chere, sel="" if str(pid) == sel else str(pid)))
        return screens.cpu_view(d, render.cpu_ctx(False), screens.WEB_W, 10 ** 4, sort, int(sel) if sel else None, bool(sel), 0, links).nodes, sel

    def cpu_page(self, here, r, sort, sel):
        """The CPU screen as a page of the shell (cpu_native); the processes are read once per refresh interval, whoever asks (cpu_feed)."""
        if not render.CFG["features"].get("cpu", True):
            return View("<p>CPU screen disabled in config.ini (<b>[features] cpu = no</b>)</p>", (), None, False)
        return self.cpu_native(here, r, sort, sel)

    def map_graph(self, r):
        """render.map_graph() for as long as a page lives (r/2), shared by every map view: a new sel/open/shut walks the
        tree again, it does not rebuild the graph (bounded CPU)."""
        return self.cached(("map graph",), r / 2, lambda: render.map_graph(self.smp))

    def map_page(self, here, state, r):
        """The MAP as real HTML (rows of links, not a screen): the URL holds the whole view, so the reload keeps it."""
        if not render.CFG["features"].get("map", True):
            return View("<p>map disabled in config.ini (<b>[features] map = no</b>)</p>", (), None, False)
        if state.get("as") == "graph":
            return self.graph_page(here, state, r)
        pause, st, sel = state.get("pause", False), map_state(state), state.get("sel", "")
        found = {}
        try:
            G, pb = self.map_graph(r)
            prune(G, st)
            mhere = map_here(here, st, sel, pause)
            body = map_native(G, st, sel, mhere, here, pause, found)
        except Exception as e:  # noqa: BLE001 - a broken state must not take the page down
            print("nuc-console web: map render error:", repr(e)[:200], file=sys.stderr)  # detail to the journal, not to the page
            mhere, body = map_here(here, st, sel, pause), "<pre>render error (see the service log)</pre>"
        return View(body, [], mhere, not pause, legacy=False)

    def graph_page(self, here, state, r):
        """The MAP as a graph: circles (nodes) and lines (edges) in an SVG, every node a link that selects it, the details
        of the selected one beside it. It works without a script; with GRAPH_SCRIPT (pinned by its hash in this page's
        CSP, the only page that has one) nodes can be dragged and the drawing zoomed and panned, and the script reloads
        the page itself: the meta refresh is then for browsers without scripts only."""
        pause, only, stacks = state.get("pause", False), state.get("only", False), state.get("stacks", False)
        ext, z, sel, local = state.get("ext", ""), state.get("z", 0), state.get("sel", ""), state.get("local", 0)
        script = ""
        try:
            G, pb = self.map_graph(r)
            v = graph_select(G, sel, local, only, stacks, ext != "0")
            if v["sel"] is None:  # the URL names no node drawn here (it changed, or a hand-made URL): dropped
                sel, local = "", 0
            gh = graph_here(here, sel, local, only, stacks, ext, z, pause)
            ids = sorted(v["ids"])
            w, h = canvas(len(ids))
            pos = self.layout(ids, sorted({(e["src"], e["dst"]) for e in v["edges"]}), w, h)
            body = graph_body(G, pb, v, pos, w, h, gh, r, nuc_config.host_label(render.CFG))
            tree = tree_url(G, v["sel"], only, pause, here)
            script = GRAPH_SCRIPT
        except Exception as e:  # noqa: BLE001 - a broken state must not take the page down
            print("nuc-console web: graph render error:", repr(e)[:200], file=sys.stderr)  # detail to the journal, not to the page
            gh = graph_here(here, "", 0, only, stacks, ext, z, pause)
            body, tree = "<pre>render error (see the service log)</pre>", page_url(map_here(here, graph.State(only=only), "", pause))
        link = lambda text, **kw: f'<a href="{html.escape(page_url(gh, **kw))}">{text}</a>'  # noqa: E731
        url = lambda **kw: page_url(gh, **kw)  # noqa: E731
        tools = [mode_switch(tree, None), link("all nodes", only=False) if only else link("problems only", only=True),
                 "remote addresses " + choice([("on", url(ext="") if ext else None), ("off", None if ext else url(ext="0"))]),
                 "stacks " + choice([("on", None if stacks else url(stacks=True)), ("off", url(stacks=False) if stacks else None)]),
                 "zoom " + zoom_steps(link, z)]
        return View(body, tools, gh, not pause, script=script, cls=f"gz{z}" if z else "gzfit")  # the drawing's size is a class of <html> (gzNNN): no inline style

    def layout(self, ids, pairs, w, h):
        """graphlayout.layout() of these nodes and edges on a w x h drawing, computed once: it is pure (the same nodes and
        edges give the same positions), so the graph rebuilt at every refresh reuses it while its shape stays the same."""
        key = hashlib.sha1(repr((w, h, ids, pairs)).encode("utf-8", "replace")).hexdigest()
        with self.lock:
            pos = self.layouts.get(key)
            if pos is None:
                pos = self.layouts[key] = graphlayout.layout(ids, pairs, w, h, MARGIN)
            self.layouts.move_to_end(key)
            while len(self.layouts) > LAYOUTS_MAX:
                self.layouts.popitem(last=False)
            return pos


    def health_page(self, here, days, sel, pause):
        """The HEALTH page: the console screen's components as HTML. The findings are links (sel=<id>) whose details show beside or under the
        list. The URL holds the whole view, so the reload keeps it."""
        if not render.CFG["features"].get("health", True):
            return View("<p>health disabled in config.ini (<b>[features] health = no</b>)</p>", (), None, False)
        hhere = dict({"view": "health", "period": days if days != 7 else 0, "sel": sel, "pause": pause}, **here)
        return View(health_native(self.smp, days, sel, hhere), [], hhere, not pause, legacy=False)

    def events_page(self, here, params, pause):
        """The EVENTS page: the timeline of the history as components; the period, the kind and the downloads are links, so the URL holds the whole
        view and the reload keeps it."""
        ehere = events_here(params, here, pause)
        return View(events_native(params, ehere), [], ehere, not pause, legacy=False)

    def ai_page(self, here, sel, pause, confirm, prompt=""):
        """The AI page: the AI switch and what it is doing at the top, the chat under it (the model answers as soon as the server does), then what
        this machine can run: the models as a table (a button per model: use it), their details, the hardware and the status. Forms post to /ai/*
        (see do_POST); the page reloads by itself only while something runs, so that a question being typed is not lost. The URL holds the whole
        view, so a reload keeps it."""
        eng = render.ai_engine()
        snap = eng.snapshot(usage=True)
        live = snap["busy"] or snap["locked"]   # idle with forms: no reload (a locked page has none: it reloads as the others do)
        if not render.CFG["features"].get("ai", True):
            return View("<p>AI screen disabled in config.ini (<b>[features] ai = no</b>)</p>", (), None, False, forms=not snap["locked"], wait=2 if snap["busy"] else 0)
        ahere = dict({"view": "ai", "sel": sel, "pause": pause}, **here)
        return View(ai_native(self, ahere, sel, confirm, snap, eng, prompt), [], ahere, bool(not pause and live), forms=not snap["locked"],
                    wait=2 if snap["busy"] else 0, legacy=False)

    def telegram_page(self, here):
        return telegram_view(self, here)

    def tg_action(self, act, form):
        """What a post of the Telegram page asked, done through the engine (a pairing runs in the background), and the address to go to next. The
        token and the @username are checked by the engine and never echoed; the answer is the page's notice."""
        eng = tgweb.engine()
        one = lambda k, n=200: ((form.get(k) or [""])[0])[:n]  # noqa: E731
        if act == "pair":
            eng.pair(one("token", 120), one("username", 40))
        elif act == "cancel":
            eng.cancel()
        else:
            eng.request(act)
        with self.lock:
            self.cache.clear()  # the page that comes next shows what this did
        back = view_params(parse_qs(one("back", 400)))
        return page_url(dict({"view": "telegram"}, **{k: back[k] for k in HERE_KEYS})) + "#tg"

    def settings_action(self, act, form):
        """The settings page's actions; a form of the setup guide (to=setup) comes back to its step 4 instead of the settings page."""
        where = self._settings_action(act, form)
        return wizard.link(4) if (form.get("to") or [""])[0] == "setup" else where

    def _settings_action(self, act, form):
        """A [features] switch of the settings page (a portable run: do_POST checked that config.ini is this account's): the key is one of
        nuc_config.FEATURES and the value yes or no, nothing else of the request is written. config.ini keeps every other line; the screens
        follow at once, the collector within a cycle. -> the settings page again."""
        one = lambda k, n=40: ((form.get(k) or [""])[0])[:n]  # noqa: E731
        if act == "config":
            return self.config_action(form, one("section", 20), view_params(parse_qs(one("back", 400))))
        if act == "reset":  # an installation: drop what this page chose (one "section.key", or "*"), config.ini is in force again
            return self.reset_action(one("reset", 40), view_params(parse_qs(one("back", 400))))
        name, on = one("name"), one("on", 3)
        if act != "feature" or name not in nuc_config.FEATURES or on not in ("yes", "no"):
            raise BadRequest("a feature of [features] and yes or no are needed")
        try:
            nuc_config.set_feature(name, on == "yes")
        except ValueError as e:  # config.ini says no and only it can say yes
            raise BadRequest(str(e))
        if nuc_config.settings_mode(token=self.token)[0] == "overlay":
            render.reload_config()  # the overlay's markers
        if name == "ai" and on == "no":  # the AI screen goes: the model server this process started goes too (no page would be left to stop it)
            render.ai_engine().stop_server()
        with self.lock:
            self.cache.clear()  # what the pages show changes with it
        back = view_params(parse_qs(one("back", 400)))
        return page_url(dict({"view": "settings"}, **{k: back[k] for k in HERE_KEYS})) + "#features"

    def reset_action(self, what, back):
        """POST /settings/reset (an installation): `what` = "section.key" of the overlay, or "*" for all of it, removed from settings.ini."""
        sec, _, key = what.partition(".")
        if nuc_config.settings_mode(token=self.token)[0] != "overlay" or (what != "*" and not (key and nuc_config.overlay_allowed(sec, key))):
            raise BadRequest("a key this page set, or *, is needed")
        nuc_config.update_overlay(drop=[what])
        render.reload_config()
        self.cfg["refresh_seconds"] = render.CFG["web"]["refresh_seconds"]
        self.zoom = render.CFG["display"]["zoom"]
        with self.lock:
            self.cache.clear()
        return page_url(dict({"view": "settings"}, **{k: back[k] for k in HERE_KEYS})) + ("#features" if sec == "features" else "#cfg-" + sec if sec in confedit.TITLES else "#config")

    def config_action(self, form, section, back):
        """A section of the settings page's config.ini block (a portable run: do_POST checked that the file is this account's): the keys the page
        may change are checked (confedit.save: what load() would not take is refused, and nothing is written), the file keeps every other line,
        and this process reads it again at once (render.reload_config, and the web view's own grid, pace and zoom). A refused post comes back
        with the reasons and what was typed. -> the settings page, at that section."""
        if section not in confedit.TITLES:
            raise BadRequest("a section of config.ini is needed")
        typed = {k: v[0][:3000] for k, v in form.items() if k not in ("csrf", "back", "section") and v}
        try:
            overlay = nuc_config.settings_mode(token=self.token)[0] == "overlay"
            names = (confedit.save_overlay if overlay else confedit.save)(nuc_config.config_path(), section, form)
        except confedit.Refused as e:
            note = dict(ok=False, lines=["Not saved, nothing changed:"] + [r[:300] for r in e.reasons[:12]], form=typed)
        else:
            if names:
                render.reload_config()
                web = render.CFG["web"]
                self.cfg["refresh_seconds"] = web["refresh_seconds"]  # what this server copied at its start; the rest of [web] is read at the next one
                self.zoom = render.CFG["display"]["zoom"]
                lines = ["Saved " + ("from this page (config.ini stays as it is): " if overlay else "in config.ini: ") + ", ".join(names) + "."]
                for code, keys in confedit.applies(section, names).items():
                    lines.append("%s: %s." % (", ".join(keys), confedit.APPLIES[code]))
                if confedit.START in confedit.applies(section, names):
                    lines.append("To start again: " + (render.CMD.get("apply") or render.CMD["restart"]) + ".")
            else:
                lines = ["Nothing changed: every value is the one config.ini already has."]
            note = dict(ok=True, lines=lines, form={})
        self.config_note = dict(note, at=time.time(), section=section)
        with self.lock:
            self.cache.clear()  # what the pages show changes with it
        return page_url(dict({"view": "settings"}, **{k: back[k] for k in HERE_KEYS})) + "#cfg-" + section

    def fix_notice(self):
        """What the last Execute did ({ok, text}), for FIX_NOTE_S seconds after it, else None."""
        n = self.fix_note
        return {"ok": n["ok"], "text": n["text"]} if n and time.time() - n["at"] < FIX_NOTE_S else None

    def fix_action(self, form):
        """POST /fix/run: the Execute button. The only value taken from the request is the problem id, and it is only compared to fixactions.TABLE
        (an id outside it is a 400). Whether that problem is on the page NOW is read again here (not from the cache, not from the client). The
        answer is a note for the overview, and the address to go back to, rebuilt from validated parameters (never a target from the request)."""
        one = lambda k, n=200: ((form.get(k) or [""])[0])[:n]  # noqa: E731
        pid = one("id", 64)
        if pid not in fixactions.TABLE:
            raise BadRequest("unknown id")
        text = fixactions.precheck(pid, render.CFG)  # the cheap refusals first: a refused or rate-limited click never builds the frame
        if text is not None:
            ok = False
        else:
            try:
                active = {p for _s, p in self.read_frame().problem_ids() if p}
            except Exception as e:  # noqa: BLE001 - a state that cannot be read means no problem is known to be active
                print("nuc-console web: fix: state not read (%s)" % type(e).__name__, file=sys.stderr)
                active = set()
            ok, text = fixactions.run(pid, active, render.CFG)
        self.fix_note = {"ok": ok, "text": text, "at": time.time()}
        with self.lock:
            self.cache.clear()  # the page that comes next shows the note
        back = view_params(parse_qs(one("back", 400)))
        return app_url(back) if one("to", 8) == "app" else view_url(back)

    def ai_action(self, act, form):
        """What a post of the AI page asked, done through the engine (in the background), and the address to go to next (Post/Redirect/Get).
        A model id is checked against the engine's catalog, a number against its list, a text is cleaned and cut by the engine; nothing of the
        request reaches a path or a command line."""
        eng = render.ai_engine()
        one = lambda k, n=200: ((form.get(k) or [""])[0])[:n]  # noqa: E731
        model, yes = one("model", 80), one("confirm", 8) == "yes"
        if model and model not in {m["id"] for m in eng.models}:
            raise BadRequest("unknown model")
        sel = confirm = anchor = ""
        if act == "on":  # the model chosen before; the recommended one only after the page has asked
            ch = eng.choice()
            if yes and model:
                eng.turn_on(model)
                sel = model
            elif ch["model"] is None and ch["recommended"]:
                confirm, sel = "on", ch["recommended"]
            else:
                eng.turn_on()
        elif act == "off":
            eng.turn_off()
        elif act == "cancel":
            eng.cancel()
        elif act in ("use", "delete"):
            if not model:
                raise BadRequest("a model is needed")
            sel = model
            if act == "use":
                eng.use_model(model)
            elif yes:
                eng.delete(model)
            else:
                confirm = "delete"
        elif act == "delete-all":
            if yes:
                eng.delete_all()
            else:
                confirm = "delete-all"
        elif act == "ask":
            eng.ask(one("q", 600))
            anchor = "#ask"
        elif act == "advise":
            if not NUM.fullmatch(one("days", 3)):
                raise BadRequest("a number of days is needed")
            eng.advise(int(one("days", 3)))
            anchor = "#ask"
        elif act == "clear":  # the chat goes for good: asked first
            if yes:
                eng.clear_chat()
            else:
                confirm = "clear"
            anchor = "#ask"
        elif act == "load":
            eng.load_model()
        with self.lock:
            self.cache.clear()  # the page that comes next shows what this did
        back = view_params(parse_qs(one("back", 400)))
        here = {k: back[k] for k in HERE_KEYS}
        ai = back.get("view") == "ai"
        return page_url(dict({"view": "ai", "sel": sel or (back.get("sel") if ai else ""), "confirm": confirm,
                              "prompt": back.get("prompt", "") if ai and act != "clear" else ""}, **here)) + anchor


def telegram_view(srv, here):
    """The View of the Telegram page for the shell: it reloads (every 2 s) only while something runs (a pairing, an answer awaited), so that a token
    being typed is not lost; it has forms unless it is locked, a portable run, or the notifier does not listen."""
    there = dict(here, view="telegram")
    try:
        snap = tgweb.engine().snapshot()
        body = telegram_html(snap, srv.csrf, urlsplit(page_url(there)).query, there)
        forms = not snap["locked"] and snap["listening"]
        busy = snap["busy"]
    except Exception as e:  # noqa: BLE001 - a broken state must not take the page down
        print("nuc-console web: telegram render error:", repr(e)[:200], file=sys.stderr)
        body, forms, busy = '<p class="sm">the Telegram page could not be drawn (see the service log)</p>', False, False
    return View(body, [], there, busy, forms=forms, wait=2 if busy else 0, legacy=False)


# ---- the graph view of the MAP ------------------------------------------------------------------------------------------


def main(argv):
    if "--log" in argv[:-1]:  # Windows scheduled task: no journal
        nuc_config.log_to(argv[argv.index("--log") + 1])
    full_cfg = nuc_config.load()
    cfg = full_cfg["web"]
    demo = "--demo" in argv
    if "--enabled" in argv:  # used by install.sh
        return 0 if cfg["enabled"] else 1
    if nuc_config.PORTABLE or ("--local" in argv and not cfg["enabled"]):
        # macOS/Windows display: the dashboard for this machine's own browser, on loopback only, whatever [web] bind says.
        # A portable run (run.sh / run.ps1, NUC_CONSOLE_HOME) is always like that: nothing listens beyond 127.0.0.1, and [web] token_file is
        # ignored. An installation (macOS/Windows) keeps the token_file the user set.
        cfg = dict(cfg, enabled=True, bind="127.0.0.1", token_file="" if nuc_config.PORTABLE else cfg["token_file"],
                   peer_tokens_file="" if nuc_config.PORTABLE else cfg["peer_tokens_file"])
    if not cfg["enabled"] and not demo:
        print("nuc-console web view is disabled ([web] enabled = no in config.ini)")
        return 0
    try:
        if nuc_config.PORTABLE and not demo:  # a portable run / the desktop app: this folder's own token (docs/WEB.md), so that another account of the machine cannot use the view
            token = local_token(os.path.join(os.path.abspath(nuc_config.PORTABLE), LOCAL_TOKEN))
        else:
            token = read_token(cfg["token_file"])
        check_bind(cfg["bind"], token)
        port = int(argv[argv.index("--port") + 1]) if "--port" in argv else cfg["port"]
        if demo:  # --demo-os windows|darwin: the demo as that OS's collector writes it; --demo-health little|none: the HEALTH page of a young history
            render.DEMO_OS = argv[argv.index("--demo-os") + 1] if "--demo-os" in argv[:-1] else None
            render.DEMO_HEALTH = argv[argv.index("--demo-health") + 1] if "--demo-health" in argv[:-1] else ""
        srv = Server((cfg["bind"], port), cfg, token, demo, zoom=full_cfg["display"]["zoom"])
        if demo and "--demo-os" in argv[:-1]:  # --demo as the macOS/Windows collector writes it (windows|darwin)
            render.DEMO_OS = argv[argv.index("--demo-os") + 1]
    except (OSError, ValueError, IndexError) as e:
        print("nuc-console web:", e, file=sys.stderr)
        return 2
    acts = render.CFG["features"].get("ai", True) and advisor.web_actions_on(render.CFG)
    print(f"nuc-console web view on http://{'[' + cfg['bind'] + ']' if ':' in cfg['bind'] else cfg['bind']}:{srv.server_address[1]} "
          f"({'read-only except the buttons of the AI page' if acts else 'read-only'}{', token required' if token else ''})", flush=True)
    if not demo:
        render.ai_engine().service_begin()  # only here: the model server is this process's child, so it is started again here after a restart (the console never does)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # a stop is an exit: the model server this process started ends with it (aiweb.shutdown)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        aiweb.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
