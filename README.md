# snap-orphans

**Find and safely remove the disk space snapd leaves behind on Ubuntu:** unused snap
runtimes, unused base snaps, old disabled revisions and forgotten snapshots.

If `/var/lib/snapd` is too big, `snap list --all` shows lots of *disabled* revisions, or you
still have `gnome-3-28-1804`, `core18`, `wine-platform-*` or `kf6-core24` installed and don't
know what uses them, this tool tells you exactly what is safe to remove and how much space you'll get back.

![snap-orphans demo](docs/demo.gif)

```
$ snap-orphans
Unused runtimes  nothing installed connects to them
  ffmpeg-2404                    282.5 MB   incl. 2 revisions
  gaming-graphics-core24         512.0 MB
  gnome-3-28-1804                329.5 MB   incl. 2 revisions
  lxqt-support-core24            176.1 MB   incl. 2 revisions

Unused bases  no installed snap runs on them
  none found
  kept, still in use: core18 (postman), core20 (code), core22 (brave, gnome-42-2204), …

Old disabled revisions  kept for `snap revert`; removing them gives that up
  code (rev 280)                 600.8 MB
  gnome-46-2404 (rev 177)        646.0 MB
  kf6-core24 (rev 62)              1.7 GB
  … 13 more

Snapshots  backups `snap remove` made automatically; see `snap saved`
  #12 liveforspeed               747.3 MB   25 days old · auto, snapd deletes ~2026-11-25 · app removed
  #13 rambox                      87.0 MB   3 days old · auto, snapd deletes ~2026-12-18 · app removed

You can free 7.2 GB.  Preview: snap-orphans clean --dry-run
```

After `snap-orphans clean`: `Nothing to clean - no waste left behind by snapd.`

## Why

snapd never removes things that were installed only *for* another snap. Remove an app, and
the GNOME or KDE runtime it pulled in (often hundreds of MB) stays forever. Remove the last
app on `core18`, and `core18` stays too. `snap remove` also quietly saves a **snapshot** of
the app's data, and most people never know it exists. This is a [known gap in
snapd](https://bugs.launchpad.net/bugs/2017926).

## Install

Single file, Python 3.8+ standard library only, nothing else to install:

```bash
mkdir -p ~/.local/bin && wget -qO ~/.local/bin/snap-orphans https://github.com/saikatnjm/snap-orphans/releases/latest/download/snap-orphans && chmod +x ~/.local/bin/snap-orphans
```

Other options:

```bash
pipx install snap-orphans
```

```bash
sudo apt install ./snap-orphans_0.2.0_all.deb   # from the GitHub release page
```

Or just run `python3 snap_orphans.py` from a clone. It's one file you can read before you trust it.

## Use

```bash
snap-orphans                  # read-only report, no sudo needed
snap-orphans --json           # the same, for scripts
snap-orphans clean --dry-run  # show the exact commands, change nothing
snap-orphans clean            # preview, then ask per category [y/N], then remove
```

`clean` options:

| Option | What it does |
|---|---|
| `--only revisions,runtimes,bases,snapshots` | limit to some categories |
| `--include NAME` | also remove a snap from the *Review* list (see below) |
| `--include-manual` | also remove snapshots you made yourself with `snap save` |
| `--print-commands` | print a shell script instead of running anything |
| `-y`, `--yes` | don't ask for confirmation (for scripts) |

Run it as your normal user. When it needs root it runs `sudo snap …`, and **sudo asks for your
password itself**; snap-orphans never sees it. (Running `sudo snap-orphans` also works, but sudo
may not find it in `~/.local/bin`.)

Exit codes: `0` ok, `2` error. With `report --exit-code`, it returns `1` when there is something to clean.

## How it decides (and what it never touches)

Everything comes from snapd's own REST API (`/run/snapd.socket`), the same one the `snap`
command uses. Reading it needs no root.

- **Unused runtime:** a snap with content slots and no commands of its own, where **no** slot is
  connected and **no** installed snap has a content plug pointing at it (even a disconnected one).
  If removing one runtime leaves another unused, the report says so.
- **Review:** the same, but the snap also has commands (e.g. `mesa-2404`, `ffmpeg-2404`). You
  might use those directly, so they're only removed if you name them with `--include`.
- **Unused base:** `core18`, `core20`, … that no installed revision (active *or* old) uses as its `base:`.
- **Old revision:** a revision snapd marks *disabled*. snapd keeps these (setting
  `refresh.retain`, default 2) so that `snap revert` works. Removing them gives that up.
- **Snapshot:** what `snap saved` lists. Automatic ones (made by `snap remove`) are proposed.
  snapd deletes them after 31 days by default, but until then they can be large. Manual
  `snap save` snapshots are listed but kept unless you pass `--include-manual`.

**Never removed:** `snapd`, `bare`, `core`, kernel and gadget snaps, the active revision of
anything, any base still in use, anything still connected, and snaps you turned off with
`snap disable`. On **Ubuntu Core** it doesn't propose runtimes or bases at all.

Right before each command it asks snapd again. If anything changed, that item is skipped.
Removals use the official commands: `snap remove --purge NAME` (`--purge`, so removing a
runtime doesn't create yet another snapshot), `snap remove --revision=N NAME`, and
`snap forget SET NAME`.

If you remove a runtime and later install an app that needs it, snapd installs it again
automatically.

## FAQ

**How do I remove old snap revisions?**
`snap-orphans clean --only revisions`. By hand: `snap list --all`, then
`sudo snap remove --revision=N NAME` for each *disabled* line. To keep fewer in the
future: `sudo snap set system refresh.retain=2` (2 is the minimum).

**Can I remove gnome-3-28-1804 / gnome-42-2204 / kf5 / kf6 / wine-platform?**
Only if nothing uses it. `snap-orphans` checks every content connection and plug for you.
By hand: `snap connections --all | grep NAME`.

**Why is core18 (or core20) still installed?**
Some installed snap still uses it as its base. The report shows which one under "kept".

**What is `snap saved`, and why is my disk full after removing a snap?**
`snap remove` saves a backup of the app's data (a *snapshot*), and snapd keeps it for 31 days.
Free it now with `snap-orphans clean --only snapshots` or `sudo snap forget SET`. Turn the
feature off with `sudo snap set system snapshots.automatic.retention=no`.

**Why isn't snap-orphans itself a snap?**
To manage other snaps, a snap needs the `snapd-control` interface. That gives it full control of
snapd, and the Snap Store grants it only after manual review. A small script you can read is the
more trustworthy tool here.

**Does it work on Kubuntu / Xubuntu / Ubuntu 20.04–26.04 / other distros with snapd?**
It only needs Python 3.8+ and snapd's socket, so it should. Please
[report](../../issues/new/choose) anything it gets wrong.

## Similar tools

[snapman](https://github.com/ersinakyuz/snapman) and the many `snap list --all | awk …` scripts
remove old revisions only. snap-orphans adds content-aware detection of unused runtimes and
bases, snapshots, a read-only default and JSON output.

## Contributing

Bug reports with `snap-orphans --json` output are gold: they become test fixtures. See
[CONTRIBUTING.md](CONTRIBUTING.md). Tests: `python3 -m unittest discover -s tests`.

## License

[MIT](LICENSE)
