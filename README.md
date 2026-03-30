# agent-monitor

Current version: `0.1.0`

Codex / Claude의 **숨은 세션, subagent, tool 실행 흐름**을 로컬에서 수집·정규화·조회·시각화하는 프로토타입입니다.

핵심 목표:

- 메인 화면에 보이지 않는 hidden session 흐름을 잡기
- run 단위 raw/normalized 로그를 남기기
- Codex / Claude를 공통 스키마로 묶기
- session / subagent lineage를 추적하기

---

## 현재 지원 범위

- Codex
  - `codex exec --json` wrapper
  - SQLite snapshot adapter
  - SQLite live tail
- Claude
  - `stream-json` wrapper
  - runtime plugin 기반 hook capture
  - 실제 `SubagentStart` / `SubagentStop` 검증 완료
- 공통
  - normalized event schema
  - SQLite event store
  - query CLI
  - standalone HTML viewer
  - local web server viewer

---

## Quickstart

### 1. PATH 추가

```bash
export PATH="/Volumes/eyedisk/develop/oozoofrog/agent-monitor/bin:$PATH"
```

원하면 `~/.zshrc`에 넣으세요.

### 2. 수집

Codex:

```bash
codexm -- "Reply with the single token OK. Do not use any tools."
```

Claude:

```bash
claudem -- "Reply with the single token OK. Do not use any tools."
```

### 3. 적재

```bash
monitor-sync-db
```

### 4. 보기

정적 viewer:

```bash
monitor-viewer
```

서버 모드:

```bash
monitor-serve
```

브라우저:

```text
http://127.0.0.1:8765/
```

---

## 자주 쓰는 명령

### 최근 run 보기

```bash
monitor-query runs --limit 10
```

### subagent lifecycle 보기

```bash
monitor-query subagents --limit 20
```

### 특정 session 요약 보기

```bash
monitor-query session --product-session-id <SESSION_ID>
```

### 오래된 run 정리

```bash
monitor-prune --keep 20 --dry-run
monitor-prune --keep 20
```

### 릴리스 준비

```bash
monitor-version
monitor-release-check
monitor-release --dry-run
```

---

## Viewer 기능

현재 viewer는 다음을 지원합니다.

- tool filter
- search
- raw event type 다중 선택
- status 선택
- session 선택
- since / until 날짜-시간 입력
- important only 토글
- lineage tree
- session / agent focus
- run 비교
- selected event detail
- permalink
- CSV / Markdown export
- server mode auto refresh

---

## 아키텍처

### Wrappers

- `bin/codexm`
- `bin/claudem`

실행을 감싸고 `.monitor-runs/<run>/` 아래에 아티팩트를 남깁니다.

### Adapters / Collectors

- `prototype/collector.py`
- `prototype/codex_state_adapter.py`
- `prototype/codex_live_tail.py`
- `prototype/monitor_wrap.py`

### Storage

- schema: `schemas/monitor-event.schema.json`
- db ingest: `prototype/sqlite_event_store.py`
- db query: `prototype/query_event_store.py`

### Viewer / Server

- html builder: `prototype/build_timeline_viewer.py`
- local server: `prototype/serve_monitor.py`

---

## 저장 구조

### `.monitor-runs/<run>/`

- `meta/metadata.json`
- `raw/stdout.jsonl`
- `raw/stderr.log`
- `normalized/events.jsonl`
- `hooks/hooks.raw.jsonl` (Claude)
- `hooks/hooks.normalized.jsonl` (Claude)
- `runtime-plugin/` (Claude)

### Generated artifacts

- `data/monitor.db`
- `viewer/*.html`

---

## 주의사항

- raw 로그에는 prompt / title / session metadata가 들어갈 수 있습니다.
- Codex SQLite에는 `title`, `first_user_message` 같은 민감한 텍스트가 남을 수 있습니다.
- 공유 전에는 redaction 전략을 먼저 두는 것이 좋습니다.

---

## 상세 문서

- 운영 명령: `docs/operations.md`
- 릴리스 준비: `docs/release.md`
- 변경 이력: `CHANGELOG.md`
- 연구 기록: `docs/monitoring-research.md`
- 프로토타입 노트: `docs/monitoring-prototype.md`

---

## 현재 권장 흐름

```bash
codexm -- "..."
claudem -- "..."
monitor-sync-db
monitor-viewer --open
```

또는

```bash
monitor-serve
```

그 뒤 브라우저에서 필터/lineage/permalink/export로 탐색합니다.
