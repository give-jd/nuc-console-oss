"""nuc-console web view: the Applications page (docs/WEB.md, "Applications"). Web only; pure markup of what apps.build() found.

The page is not refreshed in place: its links lead to other origins, which the live refresh's fragment does not accept. It reuses the
Hosts page's classes (webcss.HOSTS_VIEW): one column on a phone, controls at least 44 px high, a state is a symbol and a word."""
import html

import ui

esc = html.escape
LOOK = {"up": "ok", "down": "down", "unknown": "unknown"}


def card(a):
    look = LOOK[a["state"]]
    out = [f'<article class="fl-card st-{look}" aria-label="{esc(a["name"])}: {a["state"]}"><div class="fl-top"><h3>{esc(a["name"])}</h3>'
           f'<span class="chip st-{look}">{esc(ui.SYMBOLS[look])} {a["state"]}</span></div>']
    if a["description"]:
        out.append(f'<p>{esc(a["description"])}</p>')
    facts = ["port " + ", ".join(str(p) for p in a["ports"])]
    if a["process"]:
        facts.append(a["process"])
    if a["project"]:
        facts.append("compose project " + a["project"])
    out.append(f'<p class="sm">{esc(" · ".join(facts))}</p>')
    if a["access"]:
        out.append('<ul class="fl-worst">' + "".join(f"<li>{esc(t)}</li>" for t in a["access"]) + "</ul>")
    if a["how"]:
        out.append(f'<p class="sm">How to get in: {esc(a["how"])}</p>')
    if a["why"]:
        out.append(f'<p class="sm">{esc(a["why"])}</p>')
    if a["ssh"]:
        out.append(f'<p class="sm">From your computer, if SSH access to this machine is available:</p><p><code class="cmd">{esc(a["ssh"])}</code></p>')
    if a["button"]:
        out.append(f'<div class="fl-act"><a class="btn pri" href="{esc(a["button"]["href"])}" target="_blank" rel="noopener noreferrer">'
                   f'{esc(a["button"]["label"])}</a></div>')
    return "".join(out) + "</article>"


def grid(rows):
    return '<div class="fl-grid">' + "".join(card(a) for a in rows) + "</div>"


def page_html(rows, warnings, host):
    """host: the request's host as apps.request_host() accepted it ('' when it did not)."""
    out = [f'<div class="fl"><section class="fl-head" aria-label="Applications"><b>Applications</b><span class="sm">'
           f'{"you reached this page as " + esc(host) if host else "the address you came in by is not recognised"} · '
           'reload the page to update it · the apps themselves are not contacted</span></section>']
    out += [f'<p class="msg lv-warn"><span class="sym">!</span> {esc(w)}</p>' for w in warnings]
    known = [a for a in rows if not a["detected"]]
    found = [a for a in rows if a["detected"]]
    if known:
        out.append(grid(known))
    if found:
        out.append('<h3 class="sech">Detected, no description</h3>' + grid(found))
    if not rows:
        out.append('<p class="sm">No application to show: no catalog (apps.ini), and no listening web app was found or the data is missing.</p>')
    return "".join(out) + "</div>"
