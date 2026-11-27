# Testing

## Automated (no snapd needed)

```bash
python3 -m unittest discover -s tests -v
```

The tests run against recorded snapd API replies in `tests/fixtures/`:

| Scenario | What it is |
|---|---|
| `before-cleanup` | The author's PC before the manual cleanup that started this project: 4 orphaned runtimes, `core18` kept for `postman`, 19 disabled revisions, 2 automatic snapshots |
| `after-cleanup` | The same PC after cleaning (for the README and demo) |
| `edge-cases` | Runtime and base cascades, plugs disconnected on purpose, an app with a stray content slot, a Review item, a `snap disable`d snap, a base used only by an old revision, manual vs automatic snapshots, odd time formats |
| `ubuntu-core` | `on-classic: false`: only app revisions and snapshots are proposed |
| `this-pc-2026-11` | Recorded live from a real Ubuntu 26.04 PC (snapd 2.78) |

`clean` is tested with a fake runner that records the exact commands. Nothing real runs.

## Manual end-to-end test in a throwaway VM

Do this before each release. Use a VM or container, not your own PC: these steps really
install and remove snaps.

```bash
multipass launch 24.04 --name so-test --disk 15G --memory 2G
multipass transfer snap_orphans.py so-test:
multipass shell so-test
```

(LXD works too: `lxc launch ubuntu:24.04 so-test`, then `lxc file push snap_orphans.py so-test/root/`.)

Inside the VM:

1. **Baseline.** `python3 snap_orphans.py` should show nothing (or only what the image ships with).
   Record it: `python3 snap_orphans.py report --record-fixtures fx-baseline`.
2. **Create orphans.**
   ```bash
   sudo snap install gnome-calculator          # pulls in gnome-46-2404, gtk-common-themes, mesa-2404, core24
   sudo snap install hello-world               # an app on the old `core` base
   sudo snap remove gnome-calculator           # leaves the runtimes AND makes an automatic snapshot
   snap saved                                  # should list gnome-calculator
   ```
3. **Check the snapshot fields.** The `auto` flag is what separates automatic from manual snapshots:
   ```bash
   curl -s --unix-socket /run/snapd.socket http://localhost/v2/snapshots | python3 -m json.tool
   ```
   Confirm the gnome-calculator entry has `"auto": true` and a `"size"`. Then make a manual one
   with `sudo snap save hello-world`; it should have no `auto`.
4. **Create a disabled revision.** `sudo snap refresh hello-world --channel=beta` (or any channel
   with a different revision), then `snap list --all` shows a *disabled* line.
5. **Report.** `python3 snap_orphans.py` should list:
   - unused runtimes: `gnome-46-2404` (and `mesa-2404` in Review, since it has a command)
   - the old `hello-world` revision
   - the automatic gnome-calculator snapshot (the manual hello-world one is shown but kept)
   - `gtk-common-themes` only if nothing else uses it
   Save it: `python3 snap_orphans.py report --record-fixtures fx-dirty` (a new fixture for the repo).
6. **Preview.** `python3 snap_orphans.py clean --dry-run` and `--print-commands`. Nothing changes:
   compare `snap list --all` before and after.
7. **Clean interactively.** `python3 snap_orphans.py clean`. Answer `n` to one category and `y` to the rest.
   Check: sudo asked for the password itself, only the confirmed categories were removed, and
   `snap saved` no longer shows the automatic snapshot.
8. **After.** `python3 snap_orphans.py` should show `Nothing to clean` (except what you said `n` to).
   `snap list` should still show `snapd`, `core`, `core24` (if anything uses it) and `hello-world`,
   and `hello-world` should still run.
9. **Safety checks.**
   - `python3 snap_orphans.py clean --include snapd` must refuse.
   - Reinstall gnome-calculator, then run `clean --dry-run`: `gnome-46-2404` must no longer be proposed.
10. **Ubuntu Core (optional).** On an Ubuntu Core VM, the report must not propose runtimes or bases.

Throw the VM away afterwards: `multipass delete --purge so-test`.

## On your own PC

Safe at any time: `snap-orphans`, `snap-orphans --json` and `snap-orphans clean --dry-run`.
Removing old revisions with `snap-orphans clean --only revisions` is the lowest-risk real
cleanup. You lose only `snap revert` for those snaps.
