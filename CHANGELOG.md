# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). The `--json` output has its own
`"schema"` number, which changes only when the format breaks.

## [0.2.0] - 2026-11-27

First public release.

### Added
- `snap-orphans clean`: preview, then confirm per category (default No), then remove with
  `snap remove --purge`, `snap remove --revision=N` and `snap forget SET NAME`.
- `--dry-run`, `--print-commands`, `--yes`, `--only`, `--include NAME` (Review items) and
  `--include-manual` (manual snapshots).
- Rechecks state with snapd and runs a separate safety check right before every command.
  Items that changed are skipped.
- Uses `sudo` only for the `snap` commands; sudo asks for the password itself.
- `--fixtures DIR` mode never runs real commands (simulated, for demos).

## [0.1.0] - 2026-11-27

Internal milestone (not released separately).

### Added
- Read-only report of unused runtimes (content-aware, with cascade), unused bases, old
  disabled revisions and snapshots, with sizes and a total.
- `--json` (schema 1), `--exit-code`, `--no-color`, `NO_COLOR` support.
- Reads snapd's REST API over `/run/snapd.socket`; no root needed.
- Test fixtures: before/after the author's cleanup, edge cases, Ubuntu Core, and a recorded real system.

[0.2.0]: https://github.com/saikatnjm/snap-orphans/releases/tag/v0.2.0
[0.1.0]: https://github.com/saikatnjm/snap-orphans/commits/v0.2.0
