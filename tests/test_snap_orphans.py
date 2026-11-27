"""Tests for snap_orphans. Run: python3 -m unittest discover -s tests -v"""

import copy
import http.server
import io
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import snap_orphans as so  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")


def fixture_dir(name):
    return os.path.join(FIXTURES, name)


def load(name):
    client = so.FixtureClient(fixture_dir(name))
    return so.load_state(client), client.now


def report_for(name, **kw):
    state, now = load(name)
    return so.analyze(state, now=now, **kw)


def names(items):
    return [i["name"] for i in items]


class FakeClient:
    """Serves a list of states; each full load_state() moves to the next one."""

    now = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)

    def __init__(self, *states):
        self.states = list(states)
        self.loads = 0

    def get(self, path):
        key = [k for k, v in so.ENDPOINTS.items() if v == path][0]
        if key == "snaps":
            self.loads += 1
        state = self.states[min(self.loads, len(self.states)) - 1]
        return state[key]


def without(state, *gone):
    """The state after snapd removed `gone` (snaps, their slots and connections)."""
    st = copy.deepcopy(state)
    st["snaps"] = [s for s in st["snaps"] if s["name"] not in gone]
    conns = st["connections"]
    conns["slots"] = [s for s in conns["slots"] if s["snap"] not in gone]
    conns["plugs"] = [p for p in conns["plugs"] if p["snap"] not in gone]
    for item in conns["slots"] + conns["plugs"]:
        if item.get("connections"):
            item["connections"] = [c for c in item["connections"] if c["snap"] not in gone]
    return st


class Recorder:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, argv):
        self.calls.append(list(argv))
        return self.rc


def clean(client, *argv, answers=(), runner=None, euid=1000, tty=True):
    args = so.build_parser().parse_args(["clean"] + list(argv))
    out = io.StringIO()
    runner = runner or Recorder()
    replies = iter(answers)
    rc = so.cmd_clean(args, client, out, runner=runner, ask=lambda _: next(replies, ""),
                      is_tty=tty, euid=euid)
    return rc, out.getvalue(), runner


# ---------------------------------------------------------------- analysis


class BeforeCleanupTest(unittest.TestCase):
    """The author's PC before the manual cleanup that started the project."""

    def setUp(self):
        self.r = report_for("before-cleanup")

    def test_finds_the_four_orphaned_runtimes(self):
        self.assertEqual(names(self.r["runtimes"]),
                         ["ffmpeg-2404", "gaming-graphics-core24", "gnome-3-28-1804", "lxqt-support-core24"])

    def test_core18_kept_because_postman_uses_it(self):
        self.assertEqual(self.r["bases"], [])
        kept = {k["name"]: k["used_by"] for k in self.r["kept_bases"]}
        self.assertEqual(kept["core18"], ["postman"])

    def test_connected_runtimes_are_kept(self):
        for name in ("kf6-core24", "mesa-2404", "gnome-42-2204", "gtk-common-themes"):
            self.assertNotIn(name, names(self.r["runtimes"]))
        self.assertEqual(self.r["review"], [])

    def test_revisions_exclude_runtimes_being_removed_whole(self):
        revs = names(self.r["revisions"])
        self.assertEqual(len(revs), 16)
        self.assertNotIn("gnome-3-28-1804", revs)
        rt = {i["name"]: i for i in self.r["runtimes"]}
        self.assertEqual(rt["gnome-3-28-1804"]["old_revisions"], ["194"])
        self.assertEqual(rt["gnome-3-28-1804"]["size"], int(164.8e6) + int(164.7e6))

    def test_snapshots_and_total(self):
        snaps = self.r["snapshots"]
        self.assertEqual([(s["set"], s["snap"]) for s in snaps], [(12, "liveforspeed"), (13, "rambox")])
        self.assertTrue(all(s["auto"] and s["proposed"] and not s["installed"] for s in snaps))
        self.assertEqual(snaps[0]["size"], int(747.3e6))
        self.assertEqual(snaps[0]["age_days"], 25)
        expected = sum(i["size"] for i in self.r["runtimes"] + self.r["revisions"]) + sum(s["size"] for s in snaps)
        self.assertEqual(self.r["total_bytes"], expected)


class EdgeCasesTest(unittest.TestCase):
    def setUp(self):
        self.r = report_for("edge-cases")

    def test_runtime_cascade(self):
        rt = {i["name"]: i for i in self.r["runtimes"]}
        self.assertEqual(list(rt), ["gnome-3-28-1804", "theme-pack"])
        self.assertEqual(rt["gnome-3-28-1804"]["after"], [])
        self.assertEqual(rt["theme-pack"]["after"], ["gnome-3-28-1804"])

    def test_base_cascade(self):
        self.assertEqual(names(self.r["bases"]), ["core18"])
        self.assertEqual(self.r["bases"][0]["after"], ["gnome-3-28-1804"])

    def test_disconnected_plugs_still_protect_their_provider(self):
        rt = names(self.r["runtimes"]) + names(self.r["review"])
        self.assertNotIn("wine-platform-runtime-core22", rt)  # via default-provider
        self.assertNotIn("wine-platform-7-devel-core22", rt)  # via content tag

    def test_app_with_mixed_slots_is_ignored(self):
        self.assertNotIn("printer-app", names(self.r["runtimes"]) + names(self.r["review"]))

    def test_provider_with_commands_goes_to_review(self):
        self.assertEqual(names(self.r["review"]), ["ffmpeg-2404"])
        self.assertEqual(self.r["review"][0]["commands"], ["ffmpeg"])
        self.assertEqual(self.r["review_bytes"], int(141.6e6))

    def test_disabled_snap_left_alone(self):
        self.assertNotIn("sleepy", names(self.r["revisions"]))
        self.assertTrue(any("sleepy" in n for n in self.r["notes"]))

    def test_base_used_only_by_old_revision(self):
        kept = {k["name"]: k for k in self.r["kept_bases"]}
        self.assertTrue(kept["core20"]["only_old_revisions"])
        self.assertTrue(any("core20" in n and "old revisions" in n for n in self.r["notes"]))

    def test_app_without_base_keeps_core_quietly(self):
        self.assertFalse(any(n.startswith("core is unused") for n in self.r["notes"]))

    def test_manual_snapshot_only_with_flag(self):
        manual = [s for s in self.r["snapshots"] if not s["auto"]]
        self.assertEqual(len(manual), 1)
        self.assertFalse(manual[0]["proposed"])
        r2 = report_for("edge-cases", include_manual=True)
        self.assertTrue([s for s in r2["snapshots"] if not s["auto"]][0]["proposed"])
        self.assertEqual(r2["total_bytes"] - self.r["total_bytes"], int(2.5e6))

    def test_snapshot_ages_and_expiry(self):
        by_snap = {s["snap"]: s for s in self.r["snapshots"]}
        self.assertTrue(by_snap["game"]["past_default_expiry"])
        self.assertEqual(by_snap["chat"]["age_days"], 0)
        self.assertFalse(by_snap["chat"]["past_default_expiry"])


class UbuntuCoreTest(unittest.TestCase):
    def test_only_app_revisions_and_snapshots(self):
        r = report_for("ubuntu-core")
        self.assertFalse(r["on_classic"])
        self.assertEqual(r["runtimes"] + r["bases"] + r["review"], [])
        self.assertEqual(names(r["revisions"]), ["myapp"])
        self.assertEqual(len(r["snapshots"]), 1)


class ThisPcTest(unittest.TestCase):
    """Recorded from the author's (already cleaned) PC on 2026-11-27."""

    def setUp(self):
        self.r = report_for("this-pc-2026-11")

    def test_nothing_orphaned_after_manual_cleanup(self):
        self.assertEqual(self.r["runtimes"], [])
        self.assertEqual(self.r["bases"], [])
        self.assertEqual(self.r["review"], [])  # cups and mesa-2404 must not show up

    def test_disabled_revisions(self):
        self.assertEqual(len(self.r["revisions"]), 8)
        kept = {k["name"]: k["used_by"] for k in self.r["kept_bases"]}
        self.assertEqual(kept["core18"], ["postman"])


class SmallStateTest(unittest.TestCase):
    def state(self, snaps, on_classic=True):
        return {"snaps": snaps, "connections": {"plugs": [], "slots": []}, "snapshots": [],
                "system-info": {"on-classic": on_classic}}

    def test_unused_core_is_noted_not_proposed(self):
        r = so.analyze(self.state([
            {"name": "core", "type": "os", "revision": "1", "status": "active"},
            {"name": "app", "type": "app", "base": "core22", "revision": "1", "status": "active"},
            {"name": "core22", "type": "base", "revision": "1", "status": "active"},
        ]))
        self.assertEqual(r["bases"], [])
        self.assertTrue(any(n.startswith("core is unused") for n in r["notes"]))

    def test_empty_system(self):
        r = so.analyze(self.state([]))
        self.assertEqual(r["total_bytes"], 0)
        self.assertIn("Nothing to clean", so.render_report(r, so.Style(False)))


class HelpersTest(unittest.TestCase):
    def test_parse_time(self):
        t = so.parse_time("2026-11-19T23:59:59.999999999-05:00")
        self.assertEqual(t, datetime(2026, 11, 20, 4, 59, 59, 999999, tzinfo=timezone.utc))
        self.assertEqual(so.parse_time("2026-01-02T03:04:05Z").tzinfo, timezone.utc)
        self.assertEqual(so.parse_time("2026-01-02T03:04:05.5+0530").minute, 4)
        self.assertIsNone(so.parse_time("yesterday"))
        self.assertIsNone(so.parse_time(None))

    def test_human_size(self):
        self.assertEqual(so.human_size(512), "512 B")
        self.assertEqual(so.human_size(747300000), "747.3 MB")
        self.assertEqual(so.human_size(1744183296), "1.7 GB")
        self.assertEqual(so.human_size(None), "?")

    def test_base_of(self):
        self.assertEqual(so.base_of({"type": "app"}), "core")
        self.assertEqual(so.base_of({"type": "app", "base": "core24"}), "core24")
        self.assertIsNone(so.base_of({"type": "base"}))


# ---------------------------------------------------------------- planning


class PlanTest(unittest.TestCase):
    def argv(self, acts):
        return [" ".join(a.argv) for a in acts]

    def test_order_and_commands(self):
        acts = so.plan_actions(report_for("edge-cases"))
        self.assertEqual(self.argv(acts), [
            "snap remove --revision=4 oldapp",
            "snap remove --purge gnome-3-28-1804",
            "snap remove --purge theme-pack",
            "snap remove --purge core18",
            "snap forget 7 game",
            "snap forget 9 chat",
            "snap forget 9 notes",
        ])

    def test_include_review_item(self):
        acts = so.plan_actions(report_for("edge-cases"), include=("ffmpeg-2404",))
        self.assertIn("snap remove --purge ffmpeg-2404", self.argv(acts))

    def test_cascaded_base_waits_for_its_runtime(self):
        self.assertEqual(so.plan_actions(report_for("edge-cases"), categories=("bases",)), [])

    def test_only_revisions_includes_old_revisions_of_runtimes(self):
        cmds = self.argv(so.plan_actions(report_for("before-cleanup"), categories=("revisions",)))
        self.assertEqual(len(cmds), 19)
        self.assertIn("snap remove --revision=194 gnome-3-28-1804", cmds)
        self.assertFalse(any("--purge" in c or "forget" in c for c in cmds))

    def test_never_removes_protected_snaps_whole(self):
        for fx in ("before-cleanup", "edge-cases", "ubuntu-core", "this-pc-2026-11"):
            r = report_for(fx, include_manual=True)
            for a in so.plan_actions(r, include=names(r["review"])):
                if a.kind == "remove":
                    self.assertNotIn(a.name, ("snapd", "bare", "core"), fx)
                    self.assertNotIn(a.name, {k["name"] for k in r["kept_bases"]}, fx)


class HardGuardTest(unittest.TestCase):
    def setUp(self):
        self.state, _ = load("edge-cases")

    def guard(self, kind, name, ref=""):
        return so.hard_guard(so.Action("x", kind, name, [], 0, ref), self.state)

    def test_refuses(self):
        self.assertIn("protected", self.guard("remove", "snapd"))
        self.assertIn("protected", self.guard("remove", "core"))
        self.assertIn("protected", self.guard("remove", "bare"))
        self.assertIn("base of", self.guard("remove", "core22"))
        self.assertIn("still used", self.guard("remove", "theme-pack"))
        self.assertIn("still used", self.guard("remove", "wine-platform-runtime-core22"))
        self.assertIn("active one", self.guard("remove-revision", "oldapp", "5"))
        self.assertIn("disabled", self.guard("remove-revision", "sleepy", "3"))
        self.assertIn("not installed", self.guard("remove", "nope"))

    def test_allows(self):
        self.assertIsNone(self.guard("remove", "gnome-3-28-1804"))
        self.assertIsNone(self.guard("remove-revision", "oldapp", "4"))
        self.assertIsNone(self.guard("forget", "game", "7"))

    def test_ubuntu_core_kernel_revisions(self):
        state, _ = load("ubuntu-core")
        a = so.Action("revisions", "remove-revision", "pc-kernel", [], 0, "1990")
        self.assertIn("Ubuntu Core", so.hard_guard(a, state))


# ---------------------------------------------------------------- clean


class CleanTest(unittest.TestCase):
    def setUp(self):
        self.state, _ = load("edge-cases")

    def test_dry_run_runs_nothing(self):
        rc, out, runner = clean(FakeClient(self.state), "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(runner.calls, [])
        self.assertIn("sudo snap remove --purge gnome-3-28-1804", out)
        self.assertIn("Dry run", out)

    def test_print_commands(self):
        rc, out, runner = clean(FakeClient(self.state), "--print-commands", "--only", "snapshots")
        self.assertEqual(runner.calls, [])
        self.assertTrue(out.startswith("#!/bin/sh"))
        self.assertIn("sudo snap forget 7 game\n", out)

    def test_yes_runs_exact_commands_with_sudo(self):
        st = self.state
        client = FakeClient(st, st, without(st, "gnome-3-28-1804"), without(st, "gnome-3-28-1804", "theme-pack"))
        rc, out, runner = clean(client, "--yes", "--only", "runtimes,bases")
        self.assertEqual(rc, 0)
        self.assertEqual(runner.calls, [
            ["sudo", "-v"],
            ["sudo", "snap", "remove", "--purge", "gnome-3-28-1804"],
            ["sudo", "snap", "remove", "--purge", "theme-pack"],
            ["sudo", "snap", "remove", "--purge", "core18"],
        ])
        self.assertIn("freed about 243.0 MB", out)

    def test_as_root_no_sudo(self):
        _, _, runner = clean(FakeClient(self.state), "--yes", "--only", "revisions", euid=0)
        self.assertEqual(runner.calls, [["snap", "remove", "--revision=4", "oldapp"]])

    def test_prompts_default_to_no(self):
        _, out, runner = clean(FakeClient(self.state), answers=["", "n", "no", ""])
        self.assertEqual(runner.calls, [])
        self.assertIn("Nothing selected", out)

    def test_prompt_yes_for_one_group(self):
        # groups: revisions, runtimes, bases, snapshots
        _, _, runner = clean(FakeClient(self.state), answers=["n", "n", "n", "y"])
        self.assertEqual(runner.calls[1:], [
            ["sudo", "snap", "forget", "7", "game"],
            ["sudo", "snap", "forget", "9", "chat"],
            ["sudo", "snap", "forget", "9", "notes"],
        ])

    def test_not_a_terminal(self):
        with self.assertRaises(so.SnapOrphansError):
            clean(FakeClient(self.state), tty=False)

    def test_recheck_skips_item_that_became_used(self):
        changed = copy.deepcopy(self.state)
        for slot in changed["connections"]["slots"]:
            if slot["snap"] == "gnome-3-28-1804":
                slot["connections"] = [{"snap": "legacy-app", "plug": "gnome-3-28-1804"}]
        client = FakeClient(self.state, changed)
        _, out, runner = clean(client, "--yes", "--only", "runtimes")
        self.assertNotIn(["sudo", "snap", "remove", "--purge", "gnome-3-28-1804"], runner.calls)
        self.assertIn("skip  snap remove --purge gnome-3-28-1804", out)

    def test_guard_blocks_cascade_if_first_removal_did_not_happen(self):
        # snapd state unchanged after "removing" gnome-3-28-1804 (e.g. it failed):
        # theme-pack and core18 are still in use, so both are skipped.
        _, out, runner = clean(FakeClient(self.state), "--yes", "--only", "runtimes,bases")
        self.assertEqual(len(runner.calls), 2)
        self.assertIn("skip  snap remove --purge theme-pack: theme-pack is still used by gnome-3-28-1804", out)
        self.assertIn("skip  snap remove --purge core18: core18 is the base of gnome-3-28-1804", out)

    def test_failed_command_reports_error(self):
        rc, out, _ = clean(FakeClient(self.state), "--yes", "--only", "revisions", runner=Recorder(rc=1), euid=0)
        self.assertEqual(rc, so.EXIT_ERROR)
        self.assertIn("1 command failed", out)

    def test_include_must_be_in_review(self):
        with self.assertRaises(so.SnapOrphansError):
            clean(FakeClient(self.state), "--dry-run", "--include", "printer-app")
        _, out, _ = clean(FakeClient(self.state), "--dry-run", "--include", "ffmpeg-2404")
        self.assertIn("Included from Review", out)

    def test_fixtures_mode_never_runs_commands(self):
        client = so.FixtureClient(fixture_dir("edge-cases"))
        args = so.build_parser().parse_args(["clean", "--yes"])
        out = io.StringIO()
        boom = Recorder()
        so.cmd_clean(args, client, out, runner=boom, euid=1000)
        self.assertEqual(boom.calls, [])
        self.assertIn("simulated", out.getvalue())


# ---------------------------------------------------------------- snapd socket


class _Handler(http.server.BaseHTTPRequestHandler):
    replies = {}

    def do_GET(self):
        code, body = self.replies.get(self.path, (404, {"type": "error", "result": {"message": "not found"}}))
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class _UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        request, _ = super().get_request()
        return request, ("local", 0)


class SocketClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "snapd.socket")
        _Handler.replies = {
            "/v2/snaps?select=all": (200, {"type": "sync", "status-code": 200, "result": [{"name": "x"}]}),
            "/v2/snapshots": (401, {"type": "error", "result": {"message": "access denied"}}),
        }
        self.server = _UnixHTTPServer(self.path, _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_get(self):
        self.assertEqual(so.SnapdClient(self.path).get("/v2/snaps?select=all"), [{"name": "x"}])

    def test_error_reply(self):
        with self.assertRaisesRegex(so.SnapOrphansError, "access denied"):
            so.SnapdClient(self.path).get("/v2/snapshots")

    def test_missing_socket(self):
        with self.assertRaisesRegex(so.SnapOrphansError, "is snapd installed"):
            so.SnapdClient(os.path.join(self.tmp.name, "nope")).get("/v2/snaps")


# ---------------------------------------------------------------- CLI


class CliTest(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        return so.main(list(argv), out=out), out.getvalue()

    def test_default_is_report(self):
        rc, out = self.run_main("--fixtures", fixture_dir("before-cleanup"))
        self.assertEqual(rc, 0)
        self.assertIn("read-only report", out)
        self.assertIn("You can free 7.2 GB", out)
        self.assertNotIn("\033[", out)  # no colour when not a terminal

    def test_json(self):
        rc, out = self.run_main("report", "--json", "--fixtures", fixture_dir("edge-cases"))
        doc = json.loads(out)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(names(doc["review"]), ["ffmpeg-2404"])

    def test_exit_code(self):
        rc, _ = self.run_main("--exit-code", "--fixtures", fixture_dir("edge-cases"))
        self.assertEqual(rc, so.EXIT_FOUND)

    def test_bad_fixture_dir(self):
        rc, _ = self.run_main("--fixtures", "/nonexistent")
        self.assertEqual(rc, so.EXIT_ERROR)

    def test_record_fixtures_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            so.record_fixtures(so.FixtureClient(fixture_dir("edge-cases")), d, io.StringIO())
            rc, out = self.run_main("--json", "--fixtures", d)
            self.assertEqual(names(json.loads(out)["runtimes"]), ["gnome-3-28-1804", "theme-pack"])


if __name__ == "__main__":
    unittest.main()
