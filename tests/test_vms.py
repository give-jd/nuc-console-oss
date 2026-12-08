"""The libvirt/KVM virtual machines ([features] vms): the virsh parsers, the CPU %, the collector section, the VMS card and the
vm-down / vm-paused problems. virsh is a fake `collector.run`; the domstats fixture is shaped like the real output, the values made up."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hermetic  # noqa: E402,F401  (first: the host's state stays out of the tests)
import time
import unittest
from unittest import mock

import ansi  # noqa: E402
import cards  # noqa: E402
import cardlines  # noqa: E402
import collector  # noqa: E402
import nuc_config  # noqa: E402
import problems  # noqa: E402
import render  # noqa: E402,F401  (registers the cards)

DOMSTATS = """Domain: 'win-dxc'
  state.state=1
  state.reason=1
  cpu.time=1572555560000
  cpu.user=976568946000
  cpu.system=595986614000
  cpu.cache.monitor.count=0
  cpu.haltpoll.success.time=544912958
  cpu.haltpoll.fail.time=1731277581
  balloon.current=8388608
  balloon.maximum=8388608
  balloon.last-update=0
  balloon.rss=8481008
  vcpu.current=2
  vcpu.maximum=2
  vcpu.0.state=1
  vcpu.1.state=1

Domain: 'lab-off'
  state.state=5
  state.reason=0

"""


def vm(name="web-01", state="running", autostart=True, **kw):
    return dict({"name": name, "state": state, "autostart": autostart, "vcpus": 2, "mem_kib": 2 ** 20, "mem_max_kib": 2 ** 20, "cpu_pct": 10.0}, **kw)


class Parsers(unittest.TestCase):
    def test_running_and_shutoff(self):
        run_, off = collector.parse_domstats(DOMSTATS)
        self.assertEqual(run_, {"name": "win-dxc", "state": "running", "vcpus": 2, "mem_kib": 8388608, "mem_max_kib": 8388608,
                                "cpu_ns": 1572555560000})
        self.assertEqual(off, {"name": "lab-off", "state": "shutoff", "vcpus": None, "mem_kib": None, "mem_max_kib": None, "cpu_ns": None})

    def test_every_state_code(self):
        for code, word in ((0, "nostate"), (2, "blocked"), (3, "paused"), (4, "shutdown"), (6, "crashed"), (7, "pmsuspended")):
            self.assertEqual(collector.parse_domstats(f"Domain: 'a'\n  state.state={code}\n")[0]["state"], word)

    def test_missing_unknown_and_garbage(self):
        text = "garbage before\nDomain: 'x'\n  no equals here\n  state.state=99\n  vcpu.current=-1\n  balloon.current=lots\nDomain: ''\nDomain: 'y'\n"
        x, y = collector.parse_domstats(text)
        self.assertEqual((x["name"], x["state"], x["vcpus"], x["mem_kib"]), ("x", "unknown", None, None))
        self.assertEqual((y["name"], y["state"]), ("y", "unknown"))
        self.assertEqual(collector.parse_domstats(""), [])
        self.assertEqual(collector.parse_domstats("\n\n"), [])

    def test_names(self):
        self.assertEqual(collector.parse_virsh_names("web-01\n\n  db-02 \n"), {"web-01", "db-02"})
        self.assertEqual(collector.parse_virsh_names(""), set())

    def test_cpu_pct(self):
        f = collector.vm_cpu_pct
        self.assertEqual(f((10.0, 0), (20.0, 5 * 10 ** 9), 2), 25.0)  # 5 s of CPU in 10 s over 2 vCPUs
        self.assertEqual(f((10.0, 0), (20.0, 50 * 10 ** 9), 2), 100.0)  # held to 100
        self.assertIsNone(f(None, (20.0, 5), 2))  # first sample
        self.assertIsNone(f((10.0, 9), (20.0, 5), 2))  # the VM restarted: the counter went back
        self.assertIsNone(f((20.0, 0), (20.0, 5), 2))
        self.assertIsNone(f((10.0, 0), (20.0, 5), None))
        self.assertIsNone(f((10.0, None), (20.0, 5), 2))


class Collect(unittest.TestCase):
    def setUp(self):
        collector._VM_PREV.clear()
        self.addCleanup(collector._VM_PREV.clear)

    def collect(self, answers, t=100.0):
        calls = []

        def run(*args, timeout=15):
            calls.append((args, timeout))
            if args[0] != "virsh":
                raise AssertionError(args)
            return answers[args[3]]
        with mock.patch.object(collector, "run", run):
            return collector.collect_vms(clock=lambda: t), calls

    def test_two_passes(self):
        ans = {"list": (0, "win-dxc\n", ""), "domstats": (0, DOMSTATS, "")}
        rows, calls = self.collect(ans, t=100.0)
        self.assertEqual([c[0][:4] for c in calls], [("virsh", "-c", "qemu:///system", "list"), ("virsh", "-c", "qemu:///system", "domstats")])
        self.assertTrue(all(c[1] == 5 for c in calls))
        self.assertEqual([(r["name"], r["autostart"], r["cpu_pct"]) for r in rows], [("win-dxc", True, None), ("lab-off", False, None)])
        self.assertNotIn("cpu_ns", rows[0])
        later = DOMSTATS.replace("cpu.time=1572555560000", "cpu.time=1582555560000")  # +10 s of CPU
        rows, _ = self.collect({"list": ans["list"], "domstats": (0, later, "")}, t=110.0)
        self.assertEqual(rows[0]["cpu_pct"], 50.0)  # 10 s in 10 s over 2 vCPUs

    def test_cap_and_long_names(self):
        long = "v" * 100
        text = "".join(f"Domain: '{long}{i}'\n  state.state=1\n" for i in range(70))
        rows, _ = self.collect({"list": (0, f"{long}0\n", ""), "domstats": (0, text, "")})
        self.assertEqual(len(rows), collector.VMS_MAX)
        self.assertEqual(len(rows[0]["name"]), 64)
        self.assertTrue(rows[0]["autostart"])  # matched on the whole name, then cut
        self.assertFalse(rows[1]["autostart"])

    def test_absent_and_errors(self):
        with mock.patch.object(collector, "run", side_effect=collector.Absent("virsh")):
            with self.assertRaises(collector.Absent):
                collector.collect_vms()
        for ans, word in (({"list": (1, "", "failed to connect to the hypervisor")}, "hypervisor"),
                          ({"list": (None, "", "TimeoutExpired(...)")}, "timed out"),
                          ({"list": (0, "", ""), "domstats": (1, "", "")}, "domstats failed")):
            with self.assertRaises(RuntimeError) as cm:
                self.collect(ans)
            self.assertIn(word, str(cm.exception))

    def test_linux_only_section_with_its_feature(self):
        self.assertIn("vms", collector.LINUX_ONLY_NET)
        self.assertEqual(collector.NET_FEATURE["vms"], "vms")
        self.assertIn("vms", nuc_config.FEATURES)


def ctx(vms=None, absent=(), errors=None, pb=None, **kw):
    net = {"ts": time.time(), "errors": errors or {}, "absent": list(absent), **kw}
    if vms is not None:
        net["vms"] = vms
    return cards.Ctx(net=net, problems=pb if pb is not None else problems.ProblemList(), now=time.time())


class Card(unittest.TestCase):
    def text(self, c, w=80):
        return "\n".join(ansi.ANSI.sub("", x) for x in cardlines.card_lines(cards.vms_card, c, w))

    def test_rows(self):
        c = ctx([vm(), vm("lab-win", "shutoff", False, vcpus=None, mem_kib=None, cpu_pct=None)])
        card = cards.vms_card(c, 0, cards.Caps(80))
        self.assertEqual(card.note, "1/2 running")
        self.assertEqual(card.state, "ok")
        t = self.text(c)
        self.assertIn("web-01", t)
        self.assertIn("1.0G", t)
        self.assertIn("10%", t)
        self.assertIn("lab-win", t)
        self.assertIn("shutoff", t)

    def test_states_and_order(self):
        rows = cards.vms_card(ctx([vm("a"), vm("b", "paused", False), vm("c", "weird")]), 0, cards.Caps(80)).body[0].rows
        self.assertEqual([r.cells[1].text for r in rows], ["b", "c", "a"])  # trouble first
        tones = {r.cells[2].text: r.cells[2].tone for r in rows}
        self.assertEqual(tones, {"running": "ok", "paused": "warn", "weird": "unknown"})

    def test_narrow_drops_columns_not_names(self):
        c = ctx([vm("a-rather-long-vm-name")])
        for w in (36, 40, 60):
            lines = cardlines.card_lines(cards.vms_card, c, w)
            self.assertTrue(all(ansi.vlen(x) <= w for x in lines), w)
            self.assertIn("a-rather-long-vm-nam", "\n".join(lines))

    def test_more_only_when_hidden(self):
        many = [vm(f"vm{i:02}") for i in range(12)]
        card = cards.vms_card(ctx(many), 0, cards.Caps(80))
        self.assertEqual(len(card.body[0].rows), 8)
        self.assertEqual(card.more.n, 4)
        self.assertIsNone(cards.vms_card(ctx(many[:3]), 0, cards.Caps(80)).more)
        self.assertEqual(len(cards.vms_card(ctx(many), 0, cards.Caps(80, full=True)).body[0].rows), 12)

    def test_no_data(self):
        none = cards.vms_card(ctx([]), 0, cards.Caps(80))
        self.assertEqual((none.body[0].text, none.state), ("no virtual machines", "info"))
        absent = cards.vms_card(ctx(absent=["vms"]), 0, cards.Caps(80))
        self.assertEqual((absent.body[0].text, absent.state), ("not installed on this machine", "info"))
        broken = cards.vms_card(ctx(errors={"vms": "RuntimeError('libvirtd down')"}), 0, cards.Caps(80))
        self.assertEqual(broken.state, "unknown")  # never a reassuring green
        self.assertIn("libvirtd down", broken.body[0].text)
        self.assertEqual(cards.vms_card(cards.Ctx(net=None, problems=problems.ProblemList()), 0, cards.Caps(80)).state, "unknown")

    def test_problem_makes_the_card_red(self):
        pb = problems.ProblemList([(2, "VM with autostart not running: web-01")])
        pb.pids = ["vm-down"]
        self.assertEqual(cards.vms_card(ctx([vm(state="shutoff")], pb=pb), 0, cards.Caps(80)).state, "err")


class Overview(unittest.TestCase):
    def page(self, w, h, **s):
        import demo
        import golden
        with golden.FrozenWorld():
            cont, net, boot, base = demo.snapshot(golden.NOW)
            s = dict(demo.sampler_data(None, golden.NOW), **s)
            return "\n".join(ansi.ANSI.sub("", x) for x in render.page_overview(s, cont, net, boot, w, h, baseline=base))

    def test_shown_where_it_fits_left_out_before_the_others_lose_detail(self):
        roomy = self.page(226, 60)
        self.assertIn("VMS", roomy)
        self.assertIn("web-01", roomy)
        tight = self.page(200, 30, fs=[{"mount": f"/m{i}", "used": 1, "total": 2} for i in range(9)])  # a long DISKS card
        self.assertNotIn("VMS", tight)
        self.assertIn("NETWORK TRAFFIC", tight)  # the detail cards stay: only the optional one went


class Problems(unittest.TestCase):
    def ids(self, *rows):
        return [(s, i) for s, _, i in problems.vm_problems(list(rows))]

    def test_down_and_paused(self):
        self.assertEqual(self.ids(vm()), [])
        for st in ("shutoff", "crashed", "nostate"):
            self.assertEqual(self.ids(vm(state=st)), [(2, "vm-down")], st)
        self.assertEqual(self.ids(vm(state="shutoff", autostart=False)), [])  # meant to be off
        self.assertEqual(self.ids(vm(state="shutdown")), [])  # on its way down: not yet
        self.assertEqual(self.ids(vm(state="paused", autostart=False)), [(1, "vm-paused")])
        self.assertEqual(self.ids(vm(state="pmsuspended")), [(1, "vm-paused")])
        self.assertEqual(self.ids(vm(state="unknown")), [])

    def test_text_names_three_and_counts_the_rest(self):
        rows = [vm(f"vm-{c}", "shutoff") for c in "abcde"]
        (sev, text, pid), = problems.vm_problems(rows)
        self.assertEqual(text, "VM with autostart not running: vm-a, vm-b, vm-c … +2")
        self.assertEqual(problems.FP_NAMES[(pid, text)], [f"vm-{c}" for c in "abcde"])  # accepting is tied to every name
        bad = problems.vm_problems([vm("bad\x1b[31m", "crashed")])[0][1]
        self.assertNotIn("\x1b", bad)

    def test_malformed_says_nothing(self):
        for v in (None, "x", 3, [None, 3, {"name": 5, "state": "crashed", "autostart": True}, {"state": "paused"}]):
            self.assertEqual(problems.vm_problems(v), [])
        self.assertEqual(self.ids(vm(state="crashed", autostart="yes")), [])  # only a real True counts

    def test_wired_in(self):
        net = {"ts": time.time(), "errors": {}, "absent": [], "ufw": None, "listeners": [], "vms": [vm(state="crashed")]}
        self.assertIn("vm-down", [i for _, _, i in problems.problems_raw(net, None)])
        for pid in ("vm-down", "vm-paused"):
            self.assertIn(pid, nuc_config.MUTABLE_ALERTS)
            self.assertEqual(cards.PROBLEM_CARDS[pid], ("vms",))
            self.assertEqual(len(problems.CATALOG[pid]), 3)


if __name__ == "__main__":
    unittest.main()
