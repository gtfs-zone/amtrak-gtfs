# AGENTS.md

Mirrors Amtrak's GTFS into `upstream/` and publishes a repaired copy to
GitHub Pages. Consumers: rt-pollers (`SOURCE=amtrak` resolves live trains
against it) and rt-archive.

## Commands

```bash
uv run amtrak-gtfs fetch   # mirror Amtrak's zip into upstream/, Gold Runner's into partners/
uv run amtrak-gtfs build   # apply fixes, write dist/amtrak_gtfs.zip
scripts/check.sh           # lint, dead code, tests
```

## Fixes

- Each fix is a module in `src/amtrak_gtfs/fixes/` with
  `apply(feed, previous)`, listed in order in `fixes/__init__.py`. `previous`
  holds earlier upstream versions read from git history, newest first.
  Upstream is replaced every few hours, so a fix must be a rerunnable
  transformation, never a hand edit of `upstream/`.
- Keep `trip_short_name` (train number) and `stop_id` (station code) as
  Amtrak's: rt-pollers matches live trains and stops on them. Every other ID
  is rewritten by `stable_ids` (last step before `feed_info`) as
  `<label>-<hash of the content>`, so earlier fixes may name new rows freely.
- `upstream/` and `partners/` (other agencies' feeds merged in) are never
  edited by hand; the workflow commits them.
- Each fix is a candidate cleaning tool for the editor: add what it does,
  generalised beyond Amtrak, under "Cleanup rows" in
  `../gtfs-zone-editor/CURRENT_PLAN.md`.
- `Feed` holds every table as strings; there is no schema layer.

## Conventions

- **Commits**: Conventional Commits, enforced by the `commit-msg` hook. Never
  add Co-Authored-By trailers.
- **Logging**: module loggers are named `log`, never `logger`.
- **Plans**: write plans to `CURRENT_PLAN.md` at the repo root as a checklist
  (`- [ ]`), ticked off as work lands. Never stage or commit it.
