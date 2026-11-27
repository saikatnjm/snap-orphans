#!/usr/bin/env python3
"""Regenerate the synthetic fixture scenarios in tests/fixtures/.

The JSON mirrors the shape of real snapd replies (see this-pc-2026-11/, which
was recorded with `snap-orphans report --record-fixtures DIR`), trimmed to the
fields snap-orphans reads. Sizes are realistic, not exact.

    python3 tests/make_fixtures.py
"""

import json
import os

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
MB = 1000 * 1000


class Scenario:
    def __init__(self, name, now, on_classic=True):
        self.name, self.now, self.on_classic = name, now, on_classic
        self.snaps, self.plugs, self.slots, self.sets = [], [], [], []

    def snap(self, name, type="app", base=None, rev=1, size=10, apps=(), status="active", version="1.0"):
        s = {"name": name, "type": type, "revision": str(rev), "version": version,
             "status": status, "installed-size": int(size * MB), "confinement": "strict"}
        if base:
            s["base"] = base
        if apps:
            s["apps"] = [{"snap": name, "name": a, **({"daemon": "simple"} if a.endswith("d") else {})}
                         for a in apps]
        self.snaps.append(s)
        return self

    def old(self, name, rev, size, **kw):
        # A disabled revision: same snap, status "installed".
        active = [s for s in self.snaps if s["name"] == name and s["status"] == "active"]
        base = kw.pop("base", active[0].get("base") if active else None)
        typ = kw.pop("type", active[0]["type"] if active else "app")
        return self.snap(name, type=typ, base=base, rev=rev, size=size, status="installed", **kw)

    def slot(self, snap, slot, content=None, used_by=(), interface="content"):
        s = {"snap": snap, "slot": slot, "interface": interface, "attrs": {}}
        if interface == "content":
            s["attrs"]["content"] = content or slot
        if used_by:
            s["connections"] = [{"snap": u, "plug": content or slot} for u in used_by]
        self.slots.append(s)
        for u in used_by:  # matching connected plug on the consumer
            self.plug(u, content or slot, provider=snap, connected=snap, slot=slot)
        return self

    def plug(self, snap, plug, content=None, provider=None, connected=None, slot=None):
        p = {"snap": snap, "plug": plug, "interface": "content",
             "attrs": {"content": content or plug, "target": "$SNAP/" + plug}}
        if provider:
            p["attrs"]["default-provider"] = provider
        if connected:
            p["connections"] = [{"snap": connected, "slot": slot or plug}]
        self.plugs.append(p)
        return self

    def snapshot(self, set_id, snap, time, size, auto=True, rev="1", version="1.0"):
        sn = {"set": set_id, "time": time, "snap": snap, "revision": rev, "version": version,
              "epoch": {"read": [0], "write": [0]}, "size": int(size * MB),
              "sha3-384": {"archive.tgz": "0" * 96}}
        if auto:
            sn["auto"] = True
        for s in self.sets:
            if s["id"] == set_id:
                s["snapshots"].append(sn)
                return self
        self.sets.append({"id": set_id, "snapshots": [sn]})
        return self

    def write(self):
        d = os.path.join(HERE, self.name)
        os.makedirs(d, exist_ok=True)
        files = {
            "snaps": self.snaps,
            "connections": {"plugs": self.plugs, "slots": self.slots, "established": []},
            "snapshots": self.sets,
            "system-info": {"on-classic": self.on_classic, "series": "16", "version": "2.78"},
            "meta": {"now": self.now, "synthetic": True},
        }
        for key, data in files.items():
            with open(os.path.join(d, key + ".json"), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, sort_keys=True)
                f.write("\n")


def before_cleanup():
    """The author's PC before the manual cleanup that started this project."""
    s = Scenario("before-cleanup", "2026-11-20T10:00:00Z")
    (s.snap("snapd", type="snapd", rev=24792, size=34)
      .snap("bare", type="base", rev=5, size=0.004)
      .snap("core18", type="base", rev=2855, size=58.2)
      .snap("core20", type="base", rev=2599, size=66.9)
      .snap("core22", type="base", rev=2045, size=77.6)
      .snap("core24", type="base", rev=1196, size=70.0)
      .snap("postman", base="core18", rev=360, size=182.9, apps=["postman"])
      .snap("code", base="core20", rev=281, size=607.1, apps=["code", "url-handler"])
      .snap("brave", base="core22", rev=713, size=242.2, apps=["brave"])
      .snap("vlc", base="core24", rev=4472, size=277.6, apps=["vlc"])
      .snap("snap-store", base="core24", rev=1509, size=12.4, apps=["snap-store"])
      .snap("firmware-updater", base="core24", rev=262, size=13.3, apps=["firmware-updater"])
      .snap("gtk-common-themes", base="bare", rev=1535, size=96.1)
      .snap("gnome-42-2204", base="core22", rev=263, size=557.3)
      .snap("gnome-46-2404", base="core24", rev=184, size=646.0)
      .snap("gnome-3-28-1804", base="core18", rev=198, size=164.8)
      .snap("gaming-graphics-core24", base="core24", rev=34, size=512.0)
      .snap("lxqt-support-core24", base="core24", rev=12, size=88.1)
      .snap("ffmpeg-2404", base="core24", rev=86, size=141.6)
      .snap("mesa-2404", base="core24", rev=1839, size=421.5, apps=["component-monitor"])
      .snap("kf6-core24", base="core24", rev=69, size=1744.2))
    # 19 disabled revisions (3 belong to runtimes that are orphaned anyway).
    for name, rev, size in [
        ("snapd", 24505, 33.9), ("core18", 2846, 58.1), ("core20", 2582, 66.8), ("core22", 2010, 77.5),
        ("core24", 1055, 69.9), ("postman", 359, 182.5), ("code", 280, 600.8), ("brave", 711, 242.1),
        ("vlc", 4470, 277.0), ("snap-store", 1489, 12.3), ("firmware-updater", 260, 13.2),
        ("gtk-common-themes", 1534, 96.0), ("gnome-42-2204", 202, 556.9), ("gnome-46-2404", 177, 646.0),
        ("mesa-2404", 1734, 420.1), ("kf6-core24", 62, 1740.0),
        ("gnome-3-28-1804", 194, 164.7), ("lxqt-support-core24", 10, 88.0), ("ffmpeg-2404", 80, 140.9),
    ]:
        s.old(name, rev, size)
    (s.slot("gnome-42-2204", "gnome-42-2204", used_by=["brave"])
      .slot("gnome-46-2404", "gnome-46-2404", used_by=["snap-store", "firmware-updater"])
      .slot("gtk-common-themes", "gtk-3-themes", used_by=["brave", "vlc", "snap-store", "postman"])
      .slot("gtk-common-themes", "icon-themes", used_by=["brave", "vlc", "snap-store"])
      .slot("mesa-2404", "gpu-2404", used_by=["vlc", "snap-store", "firmware-updater"])
      .slot("kf6-core24", "kf6-core24")
      .slot("kf6-core24", "kf6-core24-slot", content="kf6-core24-all", used_by=["vlc"])
      .slot("gnome-3-28-1804", "gnome-3-28-1804")
      .slot("gaming-graphics-core24", "gaming-mesa", content="gaming-mesa-2404")
      .slot("lxqt-support-core24", "lxqt-support-core24")
      .slot("ffmpeg-2404", "ffmpeg-2404"))
    (s.snapshot(12, "liveforspeed", "2026-10-25T18:22:41.902113456+06:00", 747.3, rev="x1", version="0.7F")
      .snapshot(13, "rambox", "2026-11-17T09:05:12.5Z", 87.0, rev="38", version="2.4.1"))
    s.write()
    return s


def after_cleanup(before):
    """The same PC after `snap-orphans clean` (for the README / demo)."""
    gone = {"gnome-3-28-1804", "gaming-graphics-core24", "lxqt-support-core24", "ffmpeg-2404"}
    s = Scenario("after-cleanup", before.now)
    s.snaps = [x for x in before.snaps if x["status"] == "active" and x["name"] not in gone]
    s.plugs = [x for x in before.plugs if x["snap"] not in gone]
    s.slots = [x for x in before.slots if x["snap"] not in gone]
    s.write()


def edge_cases():
    s = Scenario("edge-cases", "2026-11-20T10:00:00Z")
    (s.snap("snapd", type="snapd", rev=100, size=34)
      .snap("bare", type="base", rev=5, size=0.004)
      .snap("core", type="os", rev=17200, size=105.0)
      .snap("core18", type="base", rev=2855, size=58.2)
      .snap("core20", type="base", rev=2599, size=66.9)
      .snap("core22", type="base", rev=2045, size=77.6)
      .snap("legacy-app", rev=3, size=5.0, apps=["legacy-app"])            # no base: -> core
      # Orphan runtime on core18 -> core18 becomes unused after it (cascade).
      .snap("gnome-3-28-1804", base="core18", rev=198, size=164.8)
      # Runtime used only by gnome-3-28-1804 -> orphan after it (runtime cascade).
      .snap("theme-pack", base="core22", rev=7, size=20.0)
      # Referenced by a disconnected plug's default-provider -> keep.
      .snap("wine-platform-runtime-core22", base="core22", rev=40, size=300.0)
      .snap("winegame", base="core22", rev=2, size=50.0, apps=["winegame"])
      # Referenced only by a disconnected plug's content tag -> keep.
      .snap("wine-platform-7-devel-core22", base="core22", rev=11, size=900.0)
      .snap("lutris-ish", base="core22", rev=9, size=30.0, apps=["lutris-ish"])
      # App with a stray unconnected content slot plus a non-content slot -> ignore.
      .snap("printer-app", base="core22", rev=77, size=53.2, apps=["printerd", "lp"])
      # Content-only provider that also has a command -> Review, not proposed.
      .snap("ffmpeg-2404", base="core22", rev=86, size=141.6, apps=["ffmpeg"])
      # core20 is used only by an old revision of oldapp.
      .snap("oldapp", base="core22", rev=5, size=40.0, apps=["oldapp"])
      .old("oldapp", 4, 39.0, base="core20")
      # Turned off with `snap disable`: only an inactive revision.
      .snap("sleepy", base="core22", rev=3, size=12.0, apps=["sleepy"], status="installed"))
    (s.slot("gnome-3-28-1804", "gnome-3-28-1804")
      .slot("theme-pack", "themes", used_by=["gnome-3-28-1804"])
      .slot("wine-platform-runtime-core22", "wine-runtime", content="wine-runtime")
      .plug("winegame", "wine-runtime", provider="wine-platform-runtime-core22")
      .slot("wine-platform-7-devel-core22", "wine-7-devel")
      .plug("lutris-ish", "wine-7-devel")
      .slot("printer-app", "printer", interface="cups")
      .slot("printer-app", "install-runtime-dependency")
      .slot("ffmpeg-2404", "ffmpeg-2404"))
    (s.snapshot(3, "oldapp", "2026-11-01T08:00:00+00:00", 2.5, auto=False, rev="4")
      .snapshot(7, "game", "2026-09-01T12:00:00Z", 1200.0)
      .snapshot(9, "chat", "2026-11-19T23:59:59.999999999-05:00", 15.0)
      .snapshot(9, "notes", "2026-11-19T23:59:59.999999999-05:00", 1.0))
    s.write()


def ubuntu_core():
    s = Scenario("ubuntu-core", "2026-11-20T10:00:00Z", on_classic=False)
    (s.snap("snapd", type="snapd", rev=100, size=34)
      .snap("pc-kernel", type="kernel", rev=2000, size=300.0)
      .old("pc-kernel", 1990, 299.0)
      .snap("pc", type="gadget", rev=150, size=10.0)
      .snap("core22", type="base", rev=2045, size=77.6)
      .old("core22", 2010, 77.5)
      .snap("core24", type="base", rev=1196, size=70.0)   # unused, but Ubuntu Core: keep
      .snap("myapp", base="core22", rev=12, size=20.0, apps=["myappd"])
      .old("myapp", 11, 19.0)
      .snap("unused-runtime", base="core22", rev=1, size=50.0))
    s.slot("unused-runtime", "unused-runtime")
    s.snapshot(1, "removed-app", "2026-11-18T10:00:00Z", 5.0)
    s.write()


if __name__ == "__main__":
    after_cleanup(before_cleanup())
    edge_cases()
    ubuntu_core()
    print("fixtures written to", HERE)
