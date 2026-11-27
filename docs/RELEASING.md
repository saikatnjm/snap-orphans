# Releasing and getting it found

A checklist for the first public release (v0.2.0) to https://github.com/saikatnjm/snap-orphans.
Done so far: the repo exists (empty), the `origin` remote is set locally, and all links use `saikatnjm`.

## 1. Before publishing

- [ ] Decide on `tests/fixtures/this-pc-2026-11/`. It lists the snaps installed on your PC
  (no personal files or paths). Keep it as real-world test data, or delete the folder and the
  `ThisPcTest` class in `tests/test_snap_orphans.py`.
- [ ] Run the VM test in [TESTING.md](TESTING.md) and add its recorded `fx-dirty` folder as a fixture.
- [ ] Record the demo: install [VHS](https://github.com/charmbracelet/vhs), then `vhs docs/demo.tape`.
  This creates `docs/demo.gif`, which the README already embeds. Also take a screenshot of a real
  report (`docs/screenshot.png`) if you like.
- [ ] `python3 -m unittest discover -s tests` passes. Check the date in `CHANGELOG.md`.

## 2. GitHub

The repo already exists and is empty, so the first push just fills it:

```bash
git add -A && git commit -m "snap-orphans 0.2.0" && git push -u origin main
```

Description and topics (they matter most for search). Paste them in the repo's ⚙ "About" box, or:

```bash
gh repo edit saikatnjm/snap-orphans --homepage "https://github.com/saikatnjm/snap-orphans#readme" --description "Find and safely remove unused snap runtimes, old disabled revisions and forgotten snapshots on Ubuntu — free the disk space snapd leaves behind."
```

```bash
gh repo edit saikatnjm/snap-orphans --add-topic snap,snapd,snapcraft,ubuntu,disk-space,cleanup,cleaner,orphan-packages,linux,cli,python
```

```bash
git tag -a v0.2.0 -m "snap-orphans 0.2.0" && git push origin v0.2.0
```

```bash
sh packaging/build-deb.sh && gh release create v0.2.0 dist/snap-orphans dist/snap-orphans_0.2.0_all.deb --title "snap-orphans 0.2.0" --notes-file release-notes/v0.2.0.md
```

The README's one-line install downloads the `snap-orphans` asset from the latest release, so
keep that file name. In the repo settings, enable **Private vulnerability reporting**
(SECURITY.md points to it), and add a social preview image (a cropped demo frame works).

## 3. PyPI (optional)

```bash
sudo apt install python3-build twine
```

```bash
rm -rf dist/*.whl dist/*.tar.gz && python3 -m build && twine upload dist/*.whl dist/*.tar.gz
```

The name `snap-orphans` was free on PyPI on 2026-11-27. For later releases, PyPI
"trusted publishing" from a GitHub Actions workflow avoids storing a token.
(Note: the GIF in the README shows on GitHub, but not on PyPI, because of the relative path.)

## 4. Where people will find it

The words people actually search for: *remove old snap revisions*, *snap disk space*,
*unused snap runtimes*, *snap cleanup ubuntu*, */var/lib/snapd too big*, *remove core18*,
*snap saved / snap snapshots*. They're in the repo description, the README's first paragraph,
and the FAQ headings.

Answer existing questions; don't just drop links. Give the manual commands first, the tool
second, and **say you wrote it** (Ask Ubuntu requires that disclosure).

- Ask Ubuntu: search "remove old snap revisions", "disabled snaps", "remove unused snaps" and
  "snap takes too much space". Answer the top 2–3 questions that are still active.
- Ubuntu Discourse: [How to remove unused snap apps (automatically)](https://discourse.ubuntu.com/t/how-to-remove-unused-snap-apps-automatically/69633)
- Snapcraft forum: [Remove unused core and extension snaps](https://forum.snapcraft.io/t/remove-unused-core-and-extension-snaps/36953),
  [Auto-remove unused snaps](https://forum.snapcraft.io/t/auto-remove-unused-snaps/39790),
  [Can we expect a feature to remove unused dependencies?](https://forum.snapcraft.io/t/can-we-expect-a-feature-to-remove-unused-dependencies/38670)
- Launchpad: one short, polite comment on [bug 2017926 "Unused content snaps not autoremoved"](https://bugs.launchpad.net/bugs/2017926)
  offering it as a workaround until snapd handles this itself.
- Announce: r/Ubuntu, r/linux (read the self-promotion rules first; a "Show-off Saturday"-style
  thread may be the right place), and the tip forms of OMG! Ubuntu and It's FOSS.
- Lists: open a PR to an active "awesome" list for Linux or Ubuntu software (check which ones
  are still maintained at release time).

### Draft: forum / Ask Ubuntu answer

> snapd doesn't remove runtimes that were only installed for an app you've since removed, and
> `snap remove` also keeps an automatic snapshot of the app's data (`snap saved`).
>
> By hand: `snap list --all` shows *disabled* old revisions (`sudo snap remove --revision=N NAME`).
> `snap connections --all | grep NAME` tells you whether a runtime like `gnome-3-28-1804` is still
> used, and `sudo snap forget SET` deletes a snapshot.
>
> I got tired of checking that by hand, so I wrote a small read-only checker that does it and
> shows the sizes: https://github.com/saikatnjm/snap-orphans (one Python file, MIT).
> `snap-orphans clean --dry-run` prints the exact `snap` commands before anything is removed.

### Draft: Reddit post title

> I made snap-orphans: it finds the unused snap runtimes, old revisions and hidden `snap remove`
> backups that snapd never cleans up (freed 1.5 GB+ on my PC)

## 5. After the release

- Label incoming detection bugs `detection`. Turn each attached `--json` / fixture into a test.
- v1.0 once a few people on 20.04–26.04 and Kubuntu have confirmed it works: freeze the JSON
  schema, add a man page, consider a Launchpad PPA.
