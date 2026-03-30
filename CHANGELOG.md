# Changelog

## v0.1.0

첫 번째 공개 가능한 로컬 프로토타입 버전.

### Highlights

- **Codex monitoring**
  - `codex exec --json` wrapper
  - SQLite snapshot adapter
  - SQLite live tail
- **Claude monitoring**
  - `stream-json` wrapper
  - runtime hook plugin capture
  - 실제 `SubagentStart` / `SubagentStop` 검증 완료
- **Common event pipeline**
  - normalized schema
  - collector
  - SQLite event store
  - query CLI
- **Viewer**
  - standalone HTML viewer
  - local web server viewer
  - lineage tree
  - session / agent focus
  - compare runs
  - permalink
  - CSV / Markdown export
  - auto refresh (server mode)
- **Operations / release**
  - `monitor-smoke`
  - `monitor-release-check`
  - local source archive release
  - GitHub draft release dry-run

### Commands

- `codexm`
- `claudem`
- `monitor-sync-db`
- `monitor-db-stats`
- `monitor-query`
- `monitor-viewer`
- `monitor-serve`
- `monitor-prune`
- `monitor-smoke`
- `monitor-version`
- `monitor-release-check`
- `monitor-release`
- `monitor-release-draft`

### Notes

- generated artifact directories (`.monitor-runs/`, `data/`, `viewer/`, `dist/`) are not part of the source archive
- raw logs and SQLite state may contain prompt/title/session metadata; review redaction/privacy before sharing
