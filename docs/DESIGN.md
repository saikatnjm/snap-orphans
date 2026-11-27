# snap-orphans — design

This is the plan that was approved on 2026-11-27 (license: MIT), kept as the design record.

**Changes made while building v0.1/v0.2:**
- Exit codes: the report exits `0` by default. `report --exit-code` exits `1` when there is
  something to clean. Errors exit `2`, the same code argparse uses for usage errors.
  (The plan said "2 = something to clean", which clashed with argparse.)
- *Review* needs a snap whose slots are **all** content slots. Otherwise apps like `cups`, with one
  stray content slot, would show up there.
- Only `/v2/snaps?select=all` is read (it already contains the active revisions).
- `--fixtures` mode never runs commands: `clean` is simulated there, which makes demos safe.
- Snapshots older than the default 31 days are shown as "kept past the usual 31 days"
  rather than with an expiry date in the past.
- Removing old revisions of `snapd`/`core`/bases is allowed on desktops (the active revision always
  stays). On Ubuntu Core only app revisions are touched.
- The unused `core` snap is never removed. A note explains how to remove it by hand.
- Added an `after-cleanup` fixture and `docs/demo.tape` for the README GIF.

---

Goal: a small, auditable tool for Ubuntu that **shows** the disk space snapd leaves
behind and **safely removes** it on request. It only reads unless you ask it to
clean, it needs no sudo to report, and every removal goes through the official
`snap` command.

Facts checked on this PC (snapd 2.78, Python 3.14.4, 2026-11-27):

- `/run/snapd.socket` is `srw-rw-rw-`, and `GET /v2/snaps`, `/v2/snaps?select=all`,
  `/v2/connections?select=all` and `/v2/snapshots` all work **without sudo**.
- `/v2/snaps/system/conf` needs root (401), so the snapshot retention setting can't be read
  without sudo. We assume the default and say that we did.
- Right now the PC has **8 disabled revisions (~1.84 GB)**: core20, core24, gnome-46-2404,
  opera, brave, code, snap-store and hwctl. It has no orphaned runtimes or bases and no snapshots, so the real-machine
  test will show only revisions. Everything else needs fixtures.
- `cups` has an unconnected content slot but is a normal app, and `mesa-2404` provides
  content and also has commands. So "has an unconnected content slot" is **not** enough
  to call something an orphan. The rules below take this into account.

---

## 1. What it detects, and how

All data comes from snapd's REST API: `/v2/snaps`, `/v2/snaps?select=all`,
`/v2/connections?select=all`, `/v2/snapshots` and `/v2/system-info`.

| Category | How it's detected | Size shown |
|---|---|---|
| **Orphaned runtimes** (e.g. `gnome-3-28-1804`, `gaming-graphics-core24`, `lxqt-support-core24`, `ffmpeg-2404`, `wine-platform-*`, `kf6-core24`, `mesa-2404`) | A snap counts as a content provider if it has at least 1 slot with `interface: content`. It's an orphan only when **all** of these are true: (a) **none** of its slots (any interface) has a connection; (b) **no installed snap's content plug** points at it, either by `default-provider` or by a matching `content` tag (this covers plugs someone disconnected on purpose); (c) its type is `app` and it isn't on the never-remove list. | `installed-size` |
| ↳ split by confidence | **No apps** means a pure runtime, so it's *proposed* for removal. **Has apps** (e.g. `mesa-2404`, `ffmpeg-2404`, `cups`) means it's listed under "Review" and **never removed by default**. You have to name it explicitly. | |
| **Unused bases** (`core18`, `core20`, …) | `type: base`, and not used as `base:` by **any installed revision**, active or disabled. An app with no `base:` field implicitly uses `core`. `core18` stays while `postman` uses it. | `installed-size` |
| ↳ cascade | If removing an orphaned runtime would leave its base unused, the base is listed as *"becomes unused after removing X"*. This repeats until nothing changes. | |
| **Disabled old revisions** | `/v2/snaps?select=all`, keeping entries whose `status` isn't `active`. Same data as `snap list --all` "disabled". | `installed-size` per revision |
| **Snapshots** | `/v2/snapshots`, grouped by set ID, showing snap, size, age and the `auto` flag. **Automatic** ones (made by `snap remove`) are proposed. **Manual** ones (`snap save`) are listed but kept unless you pass `--include-manual`. A note marks snapshots whose snap is no longer installed. | `size` |
| **Total** | The sum of proposed items: "You can free X". "Review" items are shown in a separate subtotal. | |

Being honest about snapshots: snapd **does** delete automatic snapshots after **31 days**
(`snapshots.automatic.retention`), but it never tells you they exist. The tool shows
"auto-expires around DATE (if the default 31-day retention applies)". Its value here is
visibility, plus getting e.g. 747 MB back today instead of in a month.

Being honest about revisions: snapd keeps them on purpose (`refresh.retain`, default 2)
so that `snap revert` works. The report says this, and the `--help` text says removing them gives up
the ability to revert.

## 2. Safety rules

1. **Read-only by default.** `snap-orphans` and `snap-orphans report` never change anything.
2. **Never-remove list** (hard-coded and checked again just before each removal): `snapd`, `bare`, `core`,
   any snap of type `snapd`/`os`/`kernel`/`gadget`, any base used by an installed revision,
   and anything with a connected slot. On **Ubuntu Core** (`on-classic: false` from
   `/v2/system-info`) the tool refuses to propose bases or runtimes at all.
3. **`clean` starts with a preview.** It prints the exact commands, then asks once for each
   category (`[y/N]`, default No). `--dry-run` prints the commands and exits. `--yes` skips
   the questions, for scripts.
4. **Recheck just before acting.** Right before each command it asks snapd again (is the
   slot still unconnected? is the revision still disabled?). If anything changed, it skips that item.
5. **Only the official CLI**, run as an argument list with no shell:
   `snap remove --purge NAME` (`--purge` so that removing a runtime doesn't create *another* snapshot),
   `snap remove --revision=R NAME`, and `snap forget SET-ID`.
6. **sudo:** if you aren't root, each command runs as `sudo snap …`. sudo asks for the password
   itself, on your terminal. The tool never reads, stores or passes a password.
   `--print-commands` produces a script you can review and run yourself.
7. snapd is a final safety net: it refuses to remove a base that something still uses.
   Removed runtimes come back with `snap install NAME` (or automatically via
   `default-provider`) if something needs them again.

## 3. Technology

**Python 3, standard library only, in a single file (`snap_orphans.py`, about 600–800 lines).**

- Python ships with every Ubuntu release, so there's nothing to install. The code targets **Python 3.8+**
  (avoiding `match` and `X | Y` types) so it also runs on 20.04, which is where old core18 leftovers pile up.
- **One file is easy to check.** A tool that removes things should be readable in one sitting
  before someone runs it with sudo. That builds trust and means more people will try it.
- The socket client is about 40 lines of `http.client` over `AF_UNIX`: send a GET and parse the JSON.
- **No CLI fallback** (that's a change from your sketch). The `snap` command talks to the same socket,
  so if the socket is down, `snap` doesn't work either. Parsing `snap` output would add code that breaks with
  every format change and doesn't buy anything. If the socket is missing, the tool prints a clear error.
- Output is a colour table (colour only when the output is a terminal) and **`--json`** (a stable, versioned schema).
  **No TUI** for now. The per-category `[y/N]` prompts are enough, and a TUI would roughly double the code.
  A GNOME extension or GUI could come after 1.0, since you've built extensions before.
- Alternatives I considered: Go (one binary, but needs a build pipeline and is harder for most people to read),
  and Bash + `jq` (needs `jq` installed, and the content-plug matching would be fragile). Python wins on both counts.

## 4. CLI design

```
snap-orphans [report]          read-only report (default)
snap-orphans clean             preview, then confirm, then remove
  --only runtimes,bases,revisions,snapshots   limit categories (default: all four)
  --include-manual             also propose manual snapshots
  --include NAME               also remove a "Review" item, e.g. mesa-2404
  --dry-run                    print what would run, change nothing
  --print-commands             print a shell script instead of running it
  -y, --yes                    no prompts (non-interactive)
global: --json  --no-color  --version  --fixtures DIR (testing/demo: read JSON files instead of the socket)
```

Example report:

```
$ snap-orphans
Unused runtimes (nothing connects to them)                       safe to remove
  gnome-3-28-1804          164.8 MB
  gaming-graphics-core24   512.0 MB
  lxqt-support-core24       88.1 MB
Unused bases
  core18                    58.2 MB   becomes unused after removing gnome-3-28-1804
  core20                    — kept: used by code, qbittorrent-arnatious
Old disabled revisions                                            no `snap revert` after removal
  code       rev 280       600.8 MB
  gnome-46-2404 rev 177    646.0 MB
  … 6 more                 596.1 MB
Snapshots left by `snap remove`
  #12 liveforspeed  747.3 MB  41 days old   auto (expires ~2026-12-02)
  #13 rambox         87.0 MB   3 days old   auto (expires ~2027-01-12)
Review (provide content but also have commands — not removed by default)
  ffmpeg-2404              141.6 MB   no installed snap uses it

You can free 3.0 GB (+141.6 MB in Review).   Run: snap-orphans clean
```

Exit codes: `0` nothing to clean, `1` error, `2` something to clean (handy for scripts and
reminders).

## 5. Testing

- **Unit tests use `unittest`** (standard library; pytest also runs them). They use recorded API fixtures in
  `tests/fixtures/<scenario>/{snaps,snaps-all,connections,snapshots,system-info}.json`.
  Scenarios:
  1. **`before-cleanup`**: your PC as it was (the 4 runtimes, postman on core18, 19 disabled
     revisions, liveforspeed/rambox auto snapshots), rebuilt from the real API format.
  2. **`this-pc-today`**: recorded live from this machine with a `--record-fixtures` dev helper.
  3. **`edge-cases`**: a plug disconnected on purpose (must keep), an app with a content slot (cups,
     must not propose), a cascading base, an app with no `base:` (keeps `core`), and manual and auto snapshots.
  4. **`ubuntu-core`**: `on-classic: false`, so no bases or runtimes are proposed.
- **Clean tests** inject a fake command runner and check the exact argument lists, the never-remove list,
  that changes found in the recheck are skipped, that `--dry-run` runs nothing, and that the prompt defaults to No.
- **Socket client test**: a tiny threaded HTTP server on a temporary UNIX socket (standard library), so the real
  HTTP code is tested without snapd.
- **On this PC:** `snap-orphans` (report), `--json` and `clean --dry-run` only. I won't run sudo; removing the
  8 revisions is your decision.
- **Manual end-to-end test (for you, in a throwaway environment):** an LXD container or Multipass VM:
  ```
  multipass launch 24.04 -n so-test && multipass shell so-test
  sudo snap install gnome-calculator            # pulls in gnome-46-2404, gtk-common-themes, core24, mesa-2404
  sudo snap remove gnome-calculator             # leaves orphaned runtimes + an auto snapshot
  sudo snap refresh core24 --channel=candidate  # creates a disabled revision (if candidate differs)
  ./snap_orphans.py; ./snap_orphans.py clean --dry-run; ./snap_orphans.py clean
  snap list --all; snap saved                   # confirm only the expected items are gone
  ```
  The full checklist goes in `docs/TESTING.md`.

## 6. Release and packaging

```
snap-orphans/
  snap_orphans.py          the whole tool (runs directly: ./snap_orphans.py)
  pyproject.toml           console script `snap-orphans` (pipx/PyPI)
  README.md  LICENSE  CHANGELOG.md  CONTRIBUTING.md  SECURITY.md
  tests/  tests/fixtures/
  docs/TESTING.md  docs/demo.gif (you record it)  docs/screenshot.png
  packaging/build-deb.sh   builds snap-orphans_X.Y.Z_all.deb with dpkg-deb
  .github/workflows/ci.yml        runs the tests on Python 3.8–3.14 (no snapd needed)
  .github/ISSUE_TEMPLATE/         bug report, wrong detection (asks for `--json` output), feature request
  RELEASE_NOTES/v0.2.0.md
```

- **License: you choose.** **MIT** (my suggestion: short, permissive, works for any user or
  distribution) or **GPL-3.0** (same license as snapd, and modified copies must stay open).
- **Install options:**
  - one-line `wget` of the single file from GitHub Releases
  - `pipx install snap-orphans` (the PyPI name is **free** as of today; `snaporphans`
    is free too)
  - a `.deb` attached to the release
  - a Launchpad **PPA** later (the native Ubuntu route, for v1.0)
- **A snap package of it: no.** It would need `snapd-control`, a super-privileged interface
  that the Snap Store grants only after manual review, and rarely. A strictly confined snap also can't
  run `sudo snap`, and classic confinement needs review too. It would also look odd: a snap with full
  control over all snaps. Better to explain this in the README FAQ than to fight the review.
- **Versioning:** SemVer. `CHANGELOG.md` follows the "Keep a Changelog" format. The `--json` output carries
  `"schema": 1`, so scripts don't break when the format changes.

## 7. Discoverability

- **Repo name** `snap-orphans`. **Description** (GitHub search and Google both use it):
  *"Find and safely remove unused snap runtimes, old disabled revisions and forgotten
  snapshots on Ubuntu — free the disk space snapd leaves behind."*
- **Topics:** `snap snapd snapcraft ubuntu disk-space cleanup cleaner orphan-packages linux cli python`.
- **README:** the first paragraph uses the phrases people actually type: *remove old snap revisions,
  snap disk space, unused snap runtimes, snap cleanup ubuntu, /var/lib/snapd too big*. A
  **FAQ written as literal questions** ("Can I remove gnome-3-28-1804?", "Why is core18
  still installed?", "What is `snap saved`?") because those headings rank in search. A before/after
  screenshot and the demo GIF go above the fold.
- **Demo GIF:** record with `vhs` or `asciinema` + `agg`, using `--fixtures tests/fixtures/before-cleanup`,
  so the demo shows a realistic messy system even though your PC is clean.
- **Where people already ask** (answer the question with the manual commands first, add the tool link second,
  and say you wrote it, because Ask Ubuntu requires that):
  - Ask Ubuntu "How to remove old snap versions / disabled revisions" (very high traffic)
  - [Ubuntu Discourse: How to remove unused snap apps (automatically)](https://discourse.ubuntu.com/t/how-to-remove-unused-snap-apps-automatically/69633)
  - [Snapcraft forum: Remove unused core and extension snaps](https://forum.snapcraft.io/t/remove-unused-core-and-extension-snaps/36953),
    [Auto-remove unused snaps](https://forum.snapcraft.io/t/auto-remove-unused-snaps/39790),
    [Can we expect a feature to remove unused dependencies?](https://forum.snapcraft.io/t/can-we-expect-a-feature-to-remove-unused-dependencies/38670)
  - Launchpad [bug 2017926 "Unused content snaps not autoremoved"](https://bugs.launchpad.net/bugs/2017926)
    (confirmed, "on the roadmap"): one polite comment offering it as a workaround.
- **Announce:** r/Ubuntu, r/linux (check the self-promotion rules), OMG! Ubuntu and It's FOSS tip forms,
  and a PR to a relevant awesome-list (check which ones are active at release time).
- **What makes it different from existing tools** (say so in the README):
  - [snapman](https://github.com/ersinakyuz/snapman) and the gist scripts only remove revisions.
  - The Bash/KDialog tools use a simple "no connections" rule and skip `core*`.
  - snap-orphans checks content plugs, knows about snapshots, only reads by default, needs no sudo
    to report, and has JSON output.
- **Contributing:** issue templates (a "wrong detection" template asks for `snap-orphans --json` output, which
  we can turn straight into a new fixture), `CONTRIBUTING.md` (run the tests, add a fixture for each bug),
  and good-first-issue labels.

## 8. Milestones

| Version | Scope | Effort |
|---|---|---|
| **v0.1** | Read-only report, `--json`, `--fixtures`, the 4 fixture scenarios, socket client test, run on this PC | ~½ day (this session) |
| **v0.2** | `clean`: preview, per-category confirm, `--dry-run`/`--print-commands`/`--yes`, recheck, never-remove list, sudo handling, tests | ~½ day (this session) |
| v0.3 | `.deb` build, CI, demo GIF, `docs/TESTING.md` done, PyPI-ready `pyproject.toml` (you publish) | ~2–3 h |
| **v1.0** | Feedback from real users on 20.04–26.04, Kubuntu and Ubuntu Core; JSON schema frozen; PPA; man page | 1–2 weekends spread over a few weeks |
| later | optional monthly reminder (systemd user timer + `notify-send`), GNOME extension | — |

In this session: v0.1 and v0.2, plus README, LICENSE, CHANGELOG, CONTRIBUTING, issue templates,
CI file, the `.deb` script and v0.2.0 release notes, all ready to publish.
No GitHub repo, no push, no PyPI upload, no commit unless you ask.
