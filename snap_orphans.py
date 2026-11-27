#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""snap-orphans: find and safely remove the disk space snapd leaves behind.

It reports (read-only, no sudo needed):
  * unused runtimes   - content-provider snaps nothing connects to any more
  * unused bases      - core18, core20, ... that no installed snap uses as its base
  * old revisions     - disabled revisions kept around for `snap revert`
  * snapshots         - automatic backups `snap remove` made of removed snaps

`snap-orphans clean` removes them with the official `snap` command, after a
preview and confirmation. It never touches snapd, bare, core, kernels,
gadgets, a base anything still uses, or anything that is still connected.

All data comes from snapd's REST API on /run/snapd.socket. Python 3.8+,
standard library only. https://github.com/  (see README.md)
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import textwrap
from collections import defaultdict
from datetime import datetime, timedelta, timezone

__version__ = "0.2.0"

SNAPD_SOCKET = "/run/snapd.socket"
JSON_SCHEMA = 1
# snapd's default for `snapshots.automatic.retention` (reading the real value needs root).
DEFAULT_RETENTION_DAYS = 31

# Never removed, whatever the analysis says.
NEVER_REMOVE = frozenset({"snapd", "bare", "core"})
PROTECTED_TYPES = frozenset({"snapd", "os", "kernel", "gadget"})

ENDPOINTS = {
    "snaps": "/v2/snaps?select=all",
    "connections": "/v2/connections?select=all",
    "snapshots": "/v2/snapshots",
    "system-info": "/v2/system-info",
}
EMPTY_RESULTS = {
    "snaps": [],
    "connections": {"plugs": [], "slots": [], "established": []},
    "snapshots": [],
    "system-info": {"on-classic": True},
}

CATEGORIES = ("revisions", "runtimes", "bases", "snapshots")

EXIT_OK = 0
EXIT_FOUND = 1  # only with --exit-code
EXIT_ERROR = 2


class SnapOrphansError(Exception):
    """An error we report to the user as a one-line message."""


# --------------------------------------------------------------------------
# Talking to snapd
# --------------------------------------------------------------------------


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=30):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = path

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


class SnapdClient:
    """Minimal read-only client for snapd's REST API."""

    now = None  # use the real clock

    def __init__(self, socket_path=SNAPD_SOCKET):
        self.socket_path = socket_path

    def get(self, path):
        conn = _UnixHTTPConnection(self.socket_path)
        try:
            conn.request("GET", path, headers={"Accept": "application/json"})
            body = conn.getresponse().read()
        except FileNotFoundError:
            raise SnapOrphansError(
                "cannot find %s - is snapd installed and running?" % self.socket_path
            )
        except PermissionError:
            raise SnapOrphansError("no permission to open %s" % self.socket_path)
        except OSError as e:
            raise SnapOrphansError("cannot talk to snapd: %s" % e)
        finally:
            conn.close()
        try:
            doc = json.loads(body.decode("utf-8"))
        except ValueError:
            raise SnapOrphansError("snapd sent a reply that is not JSON for %s" % path)
        if doc.get("type") == "error":
            msg = (doc.get("result") or {}).get("message", "unknown error")
            raise SnapOrphansError("snapd refused %s: %s" % (path, msg))
        return doc.get("result")


class FixtureClient:
    """Reads recorded API replies from a directory instead of the socket.

    Used by the tests and for demos. Each file is either the full snapd reply
    ({"type": "sync", "result": ...}) or just the result. An optional
    meta.json may pin "now" so ages stay stable.
    """

    def __init__(self, directory):
        if not os.path.isdir(directory):
            raise SnapOrphansError("fixture directory not found: %s" % directory)
        self.directory = directory
        self.now = None
        meta = self._read("meta.json")
        if meta and meta.get("now"):
            self.now = parse_time(meta["now"])

    def _read(self, filename):
        path = os.path.join(self.directory, filename)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def get(self, path):
        for key, endpoint in ENDPOINTS.items():
            if endpoint == path:
                doc = self._read(key + ".json")
                if doc is None:
                    return EMPTY_RESULTS[key]
                if isinstance(doc, dict) and doc.get("type") in ("sync", "error") and "result" in doc:
                    return doc["result"]
                return doc
        raise SnapOrphansError("no fixture for %s" % path)


def load_state(client):
    """Fetch everything the analysis needs, as one dict."""
    state = {}
    for key, path in ENDPOINTS.items():
        result = client.get(path)
        state[key] = EMPTY_RESULTS[key] if result is None else result
    return state


def record_fixtures(client, directory, out):
    """Developer helper: save the raw API replies so a bug report can become a test."""
    os.makedirs(directory, exist_ok=True)
    for key, path in ENDPOINTS.items():
        with open(os.path.join(directory, key + ".json"), "w", encoding="utf-8") as f:
            json.dump(client.get(path), f, indent=1, sort_keys=True)
            f.write("\n")
    with open(os.path.join(directory, "meta.json"), "w", encoding="utf-8") as f:
        json.dump({"now": datetime.now(timezone.utc).isoformat(), "snap-orphans": __version__}, f, indent=1)
        f.write("\n")
    out.write("Saved snapd API replies to %s\n" % directory)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

_TIME_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$")


def parse_time(text):
    """Parse snapd's RFC 3339 times (nanoseconds, 'Z') on Python 3.8+."""
    m = _TIME_RE.match(text or "")
    if not m:
        return None
    base, frac, tz = m.groups()
    frac = "." + (frac or "")[:6].ljust(6, "0")
    if not tz or tz == "Z":
        tz = "+00:00"
    elif ":" not in tz:
        tz = tz[:3] + ":" + tz[3:]
    return datetime.fromisoformat(base + frac + tz)


def human_size(n):
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "kB", "MB", "GB"):
        if abs(n) < 1000:
            return "%d %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1000
    return "%.1f TB" % n


def base_of(snap):
    """The base a snap revision runs on. Apps without `base:` use `core`."""
    if snap.get("base"):
        return snap["base"]
    if snap.get("type", "app") == "app":
        return "core"
    return None


def _size(snap):
    return snap.get("installed-size") or 0


def _rev_key(rev):
    rev = str(rev)
    return (0, int(rev), "") if rev.lstrip("-").isdigit() else (1, 0, rev)


def _slot_tag(slot):
    return (slot.get("attrs") or {}).get("content") or slot.get("slot")


def _plug_tag(plug):
    return (plug.get("attrs") or {}).get("content") or plug.get("plug")


def _default_provider(plug):
    # Old syntax allowed "snap:slot".
    return ((plug.get("attrs") or {}).get("default-provider") or "").split(":", 1)[0]


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------


class _Index:
    def __init__(self, state):
        self.snaps = state.get("snaps") or []
        conns = state.get("connections") or {}
        self.slots = defaultdict(list)
        for slot in conns.get("slots") or []:
            self.slots[slot.get("snap")].append(slot)
        self.plugs = conns.get("plugs") or []
        self.revisions = defaultdict(list)
        for s in self.snaps:
            self.revisions[s["name"]].append(s)
        self.active = {}
        for s in self.snaps:
            if s.get("status") == "active":
                self.active[s["name"]] = s

    def content_users(self, name, exclude=()):
        """Snaps that use `name` through a slot: connected to any of its slots,
        or holding an unconnected content plug that points at it."""
        users = set()
        slots = self.slots.get(name, [])
        for slot in slots:
            for c in slot.get("connections") or []:
                user = c.get("snap")
                if user and user != name and user not in exclude:
                    users.add(user)
        tags = {_slot_tag(s) for s in slots if s.get("interface") == "content"}
        for plug in self.plugs:
            if plug.get("interface") != "content" or plug.get("connections"):
                continue
            user = plug.get("snap")
            if user == name or user in exclude:
                continue
            if _default_provider(plug) == name or _plug_tag(plug) in tags:
                users.add(user)
        return users

    def base_users(self, name, exclude=(), active_only=False):
        users = set()
        for s in self.snaps:
            if active_only and s.get("status") != "active":
                continue
            if s["name"] != name and s["name"] not in exclude and base_of(s) == name:
                users.add(s["name"])
        return users

    def provider_kind(self, snap):
        """'runtime' (content slots, no commands), 'review' (only content
        slots, but has commands) or None (not a content provider)."""
        if snap["name"] in NEVER_REMOVE or snap.get("type", "app") != "app":
            return None
        slots = self.slots.get(snap["name"], [])
        if not any(s.get("interface") == "content" for s in slots):
            return None
        if not snap.get("apps"):
            return "runtime"
        if all(s.get("interface") == "content" for s in slots):
            return "review"
        return None

    def total_size(self, name):
        return sum(_size(s) for s in self.revisions.get(name, []))

    def old_revisions(self, name):
        return sorted(
            (str(s["revision"]) for s in self.revisions.get(name, []) if s.get("status") != "active"),
            key=_rev_key,
        )


def analyze(state, now=None, include_manual=False):
    """Turn snapd's state into a report dict (also the --json output)."""
    now = now or datetime.now(timezone.utc)
    idx = _Index(state)
    info = state.get("system-info") or {}
    on_classic = info.get("on-classic", True) is not False
    notes = []

    # Snaps with no active revision were turned off with `snap disable`; leave them alone.
    disabled_snaps = sorted(n for n in idx.revisions if n not in idx.active)
    for name in disabled_snaps:
        notes.append("%s is disabled (`snap disable`), so snap-orphans leaves it alone." % name)

    runtimes, bases, review, kept_bases = [], [], [], []
    removed = set()

    if not on_classic:
        notes.append(
            "This is Ubuntu Core: unused runtimes and bases are not proposed, "
            "because the device's boot base and model snaps must stay."
        )
    else:
        # Runtimes, repeated until nothing changes: removing one runtime can
        # leave another one unused (a runtime that only it pointed at).
        changed = True
        while changed:
            changed = False
            for name in sorted(idx.active):
                snap = idx.active[name]
                if name in removed or idx.provider_kind(snap) != "runtime":
                    continue
                if idx.content_users(name, exclude=removed):
                    continue
                removed.add(name)
                changed = True
                runtimes.append(_snap_item(idx, snap, sorted(idx.content_users(name))))

        for name in sorted(idx.active):
            snap = idx.active[name]
            if idx.provider_kind(snap) == "review" and not idx.content_users(name, exclude=removed):
                item = _snap_item(idx, snap, [])
                item["commands"] = sorted(a.get("name", "") for a in snap.get("apps") or [])
                review.append(item)

        # Bases: kept while any installed revision (active or old) uses them.
        for name in sorted(idx.active):
            snap = idx.active[name]
            if snap.get("type") != "base" or name in NEVER_REMOVE:
                continue
            users = idx.base_users(name, exclude=removed)
            if users:
                kept_bases.append({
                    "name": name,
                    "used_by": sorted(users),
                    "only_old_revisions": not idx.base_users(name, exclude=removed, active_only=True),
                })
                continue
            if idx.content_users(name, exclude=removed):
                continue
            bases.append(_snap_item(idx, snap, sorted(idx.base_users(name))))

        for kb in kept_bases:
            if kb["only_old_revisions"]:
                notes.append(
                    "%s is only used by old revisions of %s; after removing those, run snap-orphans again."
                    % (kb["name"], ", ".join(kb["used_by"]))
                )

    if "core" in idx.active and not idx.base_users("core"):
        notes.append(
            "core is unused, but snap-orphans never removes it (it can carry snapd itself). "
            "If `snapd` is installed as a snap you may remove it by hand: sudo snap remove core"
        )

    # Old revisions (skip snaps that will be removed whole, and disabled snaps).
    whole = {i["name"] for i in runtimes + bases}
    revisions = []
    for s in sorted(idx.snaps, key=lambda s: (s["name"], _rev_key(s["revision"]))):
        if s.get("status") == "active" or s["name"] in whole or s["name"] not in idx.active:
            continue
        if not on_classic and s.get("type", "app") != "app":
            continue
        revisions.append({
            "name": s["name"],
            "revision": str(s["revision"]),
            "version": s.get("version", ""),
            "size": _size(s),
        })

    snapshots = _snapshots(state.get("snapshots") or [], set(idx.revisions), now, include_manual)

    total = (
        sum(i["size"] for i in runtimes + bases + revisions)
        + sum(i["size"] or 0 for i in snapshots if i["proposed"])
    )
    return {
        "schema": JSON_SCHEMA,
        "version": __version__,
        "generated": now.isoformat(),
        "on_classic": on_classic,
        "runtimes": runtimes,
        "bases": bases,
        "kept_bases": kept_bases,
        "revisions": revisions,
        "snapshots": snapshots,
        "review": review,
        "notes": notes,
        "total_bytes": total,
        "review_bytes": sum(i["size"] for i in review),
    }


def _snap_item(idx, snap, after):
    return {
        "name": snap["name"],
        "revision": str(snap["revision"]),
        "version": snap.get("version", ""),
        "base": snap.get("base") or None,
        "size": idx.total_size(snap["name"]),
        "old_revisions": idx.old_revisions(snap["name"]),
        "after": after,  # becomes unused only after these are removed
    }


def _snapshots(sets, installed, now, include_manual):
    items = []
    for snapshot_set in sets:
        for sn in snapshot_set.get("snapshots") or []:
            set_id = sn.get("set", snapshot_set.get("id"))
            when = parse_time(sn.get("time"))
            auto = bool(sn.get("auto"))
            expires = when + timedelta(days=DEFAULT_RETENTION_DAYS) if (auto and when) else None
            items.append({
                "set": set_id,
                "snap": sn.get("snap", "?"),
                "revision": str(sn.get("revision", "")),
                "version": sn.get("version", ""),
                "size": sn.get("size"),
                "time": when.isoformat() if when else sn.get("time"),
                "age_days": max(0, (now - when).days) if when else None,
                "auto": auto,
                "expires": expires.isoformat() if expires else None,
                "past_default_expiry": bool(expires and expires < now),
                "installed": sn.get("snap") in installed,
                "broken": sn.get("broken") or None,
                "proposed": auto or include_manual,
            })
    items.sort(key=lambda i: (str(i["set"]).zfill(10), i["snap"]))
    return items


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


class Style:
    def __init__(self, enabled):
        self.enabled = enabled

    def _wrap(self, code, text):
        return "\033[%sm%s\033[0m" % (code, text) if self.enabled else text

    def bold(self, t):
        return self._wrap("1", t)

    def dim(self, t):
        return self._wrap("2", t)

    def warn(self, t):
        return self._wrap("33", t)

    def good(self, t):
        return self._wrap("32", t)


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def render_report(r, st):
    out = []
    w = out.append
    rows = []  # (label, size, note) of every section, to share column widths
    sections = []

    rt_rows = []
    for i in r["runtimes"]:
        note = []
        if i["after"]:
            note.append("unused after removing " + ", ".join(i["after"]))
        if i["old_revisions"]:
            note.append("incl. " + _plural(len(i["old_revisions"]) + 1, "revision"))
        rt_rows.append((i["name"], i["size"], "; ".join(note)))
    sections.append(("Unused runtimes", "nothing installed connects to them", rt_rows))

    base_rows = []
    for i in r["bases"]:
        note = "unused after removing " + ", ".join(i["after"]) if i["after"] else ""
        base_rows.append((i["name"], i["size"], note))
    sections.append(("Unused bases", "no installed snap runs on them", base_rows))

    rev_rows = [("%s (rev %s)" % (i["name"], i["revision"]), i["size"], i["version"]) for i in r["revisions"]]
    sections.append(("Old disabled revisions", "kept for `snap revert`; removing them gives that up", rev_rows))

    snap_rows = []
    for i in r["snapshots"]:
        bits = []
        if i["age_days"] is not None:
            bits.append("today" if i["age_days"] == 0 else _plural(i["age_days"], "day") + " old")
        if i["auto"]:
            if i["past_default_expiry"]:
                bits.append("auto, kept past the usual %d days" % DEFAULT_RETENTION_DAYS)
            elif i["expires"]:
                bits.append("auto, snapd deletes ~%s" % i["expires"][:10])
            else:
                bits.append("auto")
        else:
            bits.append("manual" + ("" if i["proposed"] else ", kept (see --include-manual)"))
        if not i["installed"]:
            bits.append("app removed")
        if i["broken"]:
            bits.append("broken: " + i["broken"])
        snap_rows.append(("#%s %s" % (i["set"], i["snap"]), i["size"], " · ".join(bits)))
    sections.append(("Snapshots", "backups `snap remove` made automatically; see `snap saved`", snap_rows))

    for _, _, rs in sections:
        rows.extend(rs)
    review_rows = [(i["name"], i["size"], "commands: " + ", ".join(i["commands"][:3])
                    + (" …" if len(i["commands"]) > 3 else "")) for i in r["review"]]
    rows.extend(review_rows)
    width = min(max([len(x[0]) for x in rows] + [20]), 36)

    def fmt(row):
        label, size, note = row
        line = "  %-*s %10s" % (width, label, human_size(size))
        return line + ("   " + st.dim(note) if note else "")

    w(st.dim("snap-orphans %s · read-only report, nothing was changed" % __version__))
    for title, hint, rs in sections:
        w("")
        w("%s  %s" % (st.bold(title), st.dim(hint)))
        if rs:
            out.extend(fmt(x) for x in rs)
        else:
            w("  " + st.good("none found"))
        if title == "Unused bases" and r["kept_bases"]:
            kept = ", ".join(
                "%s (%s)" % (k["name"], ", ".join(k["used_by"][:2]) + (" +%d" % (len(k["used_by"]) - 2) if len(k["used_by"]) > 2 else ""))
                for k in r["kept_bases"]
            )
            out.extend(st.dim(x) for x in textwrap.wrap("kept, still in use: " + kept, 78,
                                                       initial_indent="  ", subsequent_indent="    ",
                                                       break_on_hyphens=False))

    if review_rows:
        w("")
        w("%s  %s" % (st.bold("Review"), st.dim("unused, but these also have commands, so they are not removed by default")))
        out.extend(fmt(x) for x in review_rows)
        w("  " + st.dim("to remove one: snap-orphans clean --include NAME"))

    if r["notes"]:
        w("")
        w(st.bold("Notes"))
        for n in r["notes"]:
            out.extend(textwrap.wrap(n, 78, initial_indent="  - ", subsequent_indent="    "))

    w("")
    if r["total_bytes"]:
        w(st.bold(st.good("You can free %s." % human_size(r["total_bytes"])))
          + "  Preview: snap-orphans clean --dry-run")
    else:
        w(st.good("Nothing to clean - no waste left behind by snapd."))
    if r["review_bytes"]:
        w(st.dim("(+%s more in Review)" % human_size(r["review_bytes"])))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# Cleaning
# --------------------------------------------------------------------------

GROUP_TITLES = {
    "revisions": "Old disabled revisions",
    "runtimes": "Unused runtimes",
    "review": "Included from Review",
    "bases": "Unused bases",
    "snapshots": "Snapshots",
}
GROUP_ORDER = ("revisions", "runtimes", "review", "bases", "snapshots")


class Action:
    def __init__(self, group, kind, name, argv, size, ref=""):
        self.group = group  # GROUP_ORDER entry
        self.kind = kind  # "remove", "remove-revision", "forget"
        self.name = name
        self.ref = ref  # revision or snapshot set id
        self.argv = argv
        self.size = size or 0

    @property
    def key(self):
        return (self.kind, self.name, self.ref)

    def __repr__(self):
        return "Action(%r)" % (self.argv,)


def plan_actions(report, categories=CATEGORIES, include=()):
    """The exact `snap` commands that would clean the report, in a safe order."""
    acts = []

    def revision(name, rev, size):
        acts.append(Action("revisions", "remove-revision", name,
                           ["snap", "remove", "--revision=" + rev, name], size, rev))

    if "revisions" in categories:
        for i in report["revisions"]:
            revision(i["name"], i["revision"], i["size"])
        # Old revisions of whole snaps we were not asked to remove.
        for cat in ("runtimes", "bases"):
            if cat not in categories:
                for i in report[cat]:
                    for rev in i["old_revisions"]:
                        revision(i["name"], rev, 0)
    if "runtimes" in categories:
        for i in report["runtimes"]:
            acts.append(Action("runtimes", "remove", i["name"], ["snap", "remove", "--purge", i["name"]], i["size"]))
    for i in report["review"]:
        if i["name"] in include:
            acts.append(Action("review", "remove", i["name"], ["snap", "remove", "--purge", i["name"]], i["size"]))
    if "bases" in categories:
        for i in report["bases"]:
            if i["after"] and "runtimes" not in categories:
                continue  # still needed until those runtimes go
            acts.append(Action("bases", "remove", i["name"], ["snap", "remove", "--purge", i["name"]], i["size"]))
    if "snapshots" in categories:
        for i in report["snapshots"]:
            if i["proposed"]:
                acts.append(Action("snapshots", "forget", i["snap"],
                                   ["snap", "forget", str(i["set"]), i["snap"]], i["size"], str(i["set"])))
    acts.sort(key=lambda a: GROUP_ORDER.index(a.group))
    return acts


def hard_guard(action, state):
    """Last check right before running a command, independent of analyze().
    Returns a reason to refuse, or None."""
    if action.kind == "forget":
        return None
    idx = _Index(state)
    name = action.name
    revs = idx.revisions.get(name, [])
    if not revs:
        return "%s is not installed any more" % name
    snap_type = revs[0].get("type", "app")
    if action.kind == "remove-revision":
        # Old revisions of snapd/core/bases are fine to drop on a desktop;
        # on Ubuntu Core only app revisions are touched (boot rollback).
        if (state.get("system-info") or {}).get("on-classic", True) is False and snap_type != "app":
            return "%s is a %s snap on Ubuntu Core" % (name, snap_type)
        if name not in idx.active:
            return "%s has no active revision (disabled snap)" % name
        target = [s for s in revs if str(s["revision"]) == action.ref]
        if not target:
            return "revision %s of %s is gone" % (action.ref, name)
        if target[0].get("status") == "active":
            return "revision %s of %s is the active one" % (action.ref, name)
        return None
    if name in NEVER_REMOVE or any(s.get("type") in PROTECTED_TYPES for s in revs):
        return "%s is protected and is never removed" % name
    if snap_type != "app" and snap_type != "base":
        return "%s is a %s snap" % (name, snap_type)
    users = idx.base_users(name)
    if users:
        return "%s is the base of %s" % (name, ", ".join(sorted(users)))
    users = idx.content_users(name)
    if users:
        return "%s is still used by %s" % (name, ", ".join(sorted(users)))
    return None


def run_command(argv):
    return subprocess.call(argv)


def cmd_clean(args, client, out, runner=run_command, ask=input, is_tty=None, euid=None):
    categories = tuple(args.only) if args.only else CATEGORIES
    include = tuple(args.include or ())
    now = getattr(client, "now", None)

    def plan_from(state):
        report = analyze(state, now=now, include_manual=args.include_manual)
        return report, plan_actions(report, categories, include)

    report, acts = plan_from(load_state(client))
    review_names = {i["name"] for i in report["review"]}
    for name in include:
        if name not in review_names:
            raise SnapOrphansError(
                "--include %s: not an unused provider in the Review list; refusing to remove it" % name
            )

    if not acts:
        out.write("Nothing to clean.\n")
        return EXIT_OK

    simulate = isinstance(client, FixtureClient)
    if simulate:
        # Never run real commands against recorded data (tests, demos).
        def runner(argv):
            out.write("      (fixtures: simulated, nothing run)\n")
            return 0
    use_sudo = (os.geteuid() if euid is None else euid) != 0
    prefix = ["sudo"] if use_sudo else []
    interactive = not (args.yes or args.dry_run or args.print_commands)
    if interactive and not (sys.stdin.isatty() if is_tty is None else is_tty):
        raise SnapOrphansError("not a terminal; use --yes to clean without questions, or --dry-run")

    if args.print_commands:
        out.write("#!/bin/sh\n# Generated by snap-orphans %s - review before running.\nset -e\n" % __version__)
        for a in acts:
            out.write(" ".join(shlex.quote(x) for x in prefix + a.argv) + "\n")
        return EXIT_OK

    groups = [(g, [a for a in acts if a.group == g]) for g in GROUP_ORDER]
    groups = [(g, items) for g, items in groups if items]
    for g, items in groups:
        out.write("\n%s - %s, %s\n" % (GROUP_TITLES[g], _plural(len(items), "item"),
                                         human_size(sum(a.size for a in items))))
        for a in items:
            out.write("  %s\n" % " ".join(shlex.quote(x) for x in prefix + a.argv))
    out.write("\n")

    if args.dry_run:
        out.write("Dry run: nothing was changed.\n")
        return EXIT_OK

    selected = []
    if args.yes:
        selected = acts
    else:
        for g, items in groups:
            answer = ask("Remove %s (%s)? [y/N] " % (GROUP_TITLES[g].lower(), human_size(sum(a.size for a in items))))
            if answer.strip().lower() in ("y", "yes"):
                selected.extend(items)
    if not selected:
        out.write("Nothing selected; nothing was changed.\n")
        return EXIT_OK

    if not shutil.which("snap") and runner is run_command:
        raise SnapOrphansError("the `snap` command was not found")
    if use_sudo and not simulate:
        if runner is run_command and not shutil.which("sudo"):
            raise SnapOrphansError("removing snaps needs root; run snap-orphans clean with sudo")
        out.write("Removing snaps needs root. sudo will ask for your password itself.\n")
        out.flush()
        if runner(["sudo", "-v"]) != 0:
            raise SnapOrphansError("sudo failed; nothing was changed")

    freed, failed, skipped = 0, 0, 0
    for a in selected:
        state = load_state(client)
        _, fresh = plan_from(state)
        reason = None
        if a.key not in {f.key for f in fresh}:
            reason = "no longer safe or no longer there (something changed)"
        else:
            reason = hard_guard(a, state)
        if reason:
            skipped += 1
            out.write("skip  %s: %s\n" % (" ".join(a.argv), reason))
            continue
        out.write("run   %s\n" % " ".join(prefix + a.argv))
        out.flush()
        rc = runner(prefix + a.argv)
        if rc == 0:
            freed += a.size
        else:
            failed += 1
            out.write("      failed (exit code %s)\n" % rc)

    out.write("\nDone: freed about %s" % human_size(freed))
    if skipped:
        out.write(", %s skipped" % _plural(skipped, "item"))
    if failed:
        out.write(", %s failed" % _plural(failed, "command"))
    out.write(".\n")
    return EXIT_ERROR if failed else EXIT_OK


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

COMMANDS = ("report", "clean")


def build_parser():
    p = argparse.ArgumentParser(
        prog="snap-orphans",
        description="Find and safely remove unused snap runtimes, unused bases, "
                    "old disabled revisions and leftover snapshots.",
        epilog="Run without a command for a read-only report. Exit codes: 0 ok, "
               "1 something to clean (report --exit-code only), 2 error.",
    )
    p.add_argument("--version", action="version", version="snap-orphans " + __version__)
    sub = p.add_subparsers(dest="command", metavar="{report,clean}")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--no-color", action="store_true", help="plain output")
    common.add_argument("--fixtures", metavar="DIR", help="read recorded API replies from DIR (tests, demos)")
    common.add_argument("--include-manual", action="store_true",
                        help="also propose manual snapshots (made with `snap save`)")

    r = sub.add_parser("report", parents=[common], help="show what can be cleaned (read-only, default)")
    r.add_argument("--json", action="store_true", help="machine-readable output")
    r.add_argument("--exit-code", action="store_true", help="exit 1 when there is something to clean")
    r.add_argument("--record-fixtures", metavar="DIR", help=argparse.SUPPRESS)

    c = sub.add_parser("clean", parents=[common], help="remove what the report found, after confirming",
                       description="Preview, confirm, then remove with the official snap command. "
                                   "Needs root: sudo asks for your password, snap-orphans never sees it.")
    c.add_argument("--only", metavar="LIST", type=_categories,
                   help="comma list of: " + ",".join(CATEGORIES) + " (default: all)")
    c.add_argument("--include", metavar="NAME", action="append",
                   help="also remove this snap from the Review list (repeatable)")
    c.add_argument("--dry-run", action="store_true", help="show the commands, change nothing")
    c.add_argument("--print-commands", action="store_true", help="print a shell script instead of running")
    c.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    return p


def _categories(text):
    items = [x.strip() for x in text.split(",") if x.strip()]
    bad = [x for x in items if x not in CATEGORIES]
    if bad or not items:
        raise argparse.ArgumentTypeError("choose from: " + ", ".join(CATEGORIES))
    return items


def main(argv=None, out=None):
    out = out or sys.stdout
    argv = list(sys.argv[1:] if argv is None else argv)
    if not any(a in COMMANDS for a in argv) and not any(a in ("-h", "--help", "--version") for a in argv):
        argv.insert(0, "report")
    args = build_parser().parse_args(argv)
    if args.command is None:
        args = build_parser().parse_args(["report"] + argv)

    color = (not args.no_color and "NO_COLOR" not in os.environ
             and os.environ.get("TERM") != "dumb" and out.isatty())
    try:
        client = FixtureClient(args.fixtures) if args.fixtures else SnapdClient()
        if args.command == "clean":
            return cmd_clean(args, client, out)
        if args.record_fixtures:
            record_fixtures(client, args.record_fixtures, out)
            return EXIT_OK
        report = analyze(load_state(client), now=client.now, include_manual=args.include_manual)
        if args.json:
            json.dump(report, out, indent=2)
            out.write("\n")
        else:
            out.write(render_report(report, Style(color)))
        return EXIT_FOUND if (args.exit_code and report["total_bytes"]) else EXIT_OK
    except SnapOrphansError as e:
        sys.stderr.write("snap-orphans: %s\n" % e)
        return EXIT_ERROR
    except KeyboardInterrupt:
        sys.stderr.write("\nInterrupted.\n")
        return 130


if __name__ == "__main__":
    sys.exit(main())
