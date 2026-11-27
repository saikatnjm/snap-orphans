# Contributing

Thanks for helping! snap-orphans deletes things, so being correct matters more than adding
features. Please keep it a single readable file with no dependencies outside the standard library.

## It flagged something it shouldn't (or missed something)

Open a **Wrong detection** issue and attach the output of:

```bash
snap-orphans --json > report.json
snap-orphans report --record-fixtures snap-orphans-fixture   # saves snapd's raw replies
```

The second command writes a few JSON files describing your installed snaps and their
connections. They contain no personal files, but they do list which snaps you have installed;
look through them before attaching. Each such report becomes a fixture and a test.

## Development

```bash
python3 -m unittest discover -s tests -v      # all tests, no snapd needed
python3 snap_orphans.py --fixtures tests/fixtures/edge-cases
python3 snap_orphans.py clean --fixtures tests/fixtures/edge-cases --yes   # simulated
python3 tests/make_fixtures.py                # regenerate synthetic fixtures
```

- Target **Python 3.8+**: no `match`, no `X | Y` type unions, no `str.removeprefix`.
- Every bug fix comes with a fixture or test that fails without it.
- New removal logic must also be covered by `hard_guard()` (the final check before a command runs).
- Keep the output plain and honest: say what is kept and why.

## Pull requests

Small, focused PRs please. Describe how you tested, and if you tested on real hardware, give
the Ubuntu version and the snapd version (`snap version`).
