# Operations Guide

## 목적

이 문서는 `agent-monitor`를 **일상적으로 실행 가능한 로컬 도구**처럼 쓰는 방법을 정리합니다.

## PATH 추가

```bash
export PATH="/Volumes/eyedisk/develop/oozoofrog/agent-monitor/bin:$PATH"
```

원하면 `~/.zshrc`에 추가하세요.

## 주요 명령

### 1. Codex monitored wrapper

```bash
codexm -- "Reply with the single token OK. Do not use any tools."
```

특징:

- 내부적으로 `prototype/monitor_wrap.py codex-exec` 호출
- 기본값은 `--no-ephemeral`
- 결과는 `.monitor-runs/`에 저장

### 2. Claude monitored wrapper

```bash
claudem -- "Reply with the single token OK. Do not use any tools."
```

특징:

- 내부적으로 `prototype/monitor_wrap.py claude-print` 호출
- runtime hook plugin 자동 주입
- 결과는 `.monitor-runs/`에 저장

실제 subagent 테스트 예시:

```bash
claudem \
  --max-turns 8 \
  --allowed-tools all \
  --permission-mode bypassPermissions \
  --add-dir "$PWD" \
  -- "Immediately use the Task tool to dispatch exactly two fresh subagents..."
```

### 3. Viewer 생성

```bash
monitor-viewer
```

출력:

- `viewer/index.html`

기능:

- run 목록
- tool filter / 검색
- raw event type 다중 선택
- status 선택
- session 선택
- since / until 날짜-시간 입력
- important only 토글
- lineage 패널
- lineage tree 렌더
- lineage node 클릭으로 session/agent focus
- 중요 이벤트 강조
- run 비교 모드
- selected event 상세 패널
- permalink copy / hash 복원
- CSV / Markdown export
- server mode auto refresh
- raw JSON 펼쳐보기

동작 방식:

- `data/monitor.db`가 있으면 **SQLite 기반**으로 viewer 생성
- 없으면 `.monitor-runs/` JSONL 기반으로 fallback

macOS에서 바로 열기:

```bash
monitor-viewer --open
```

필터된 viewer 생성 예시:

```bash
monitor-viewer --tool claude-print --raw-event-type SubagentStart --output viewer/subagent-starts.html
monitor-viewer --important-only --output viewer/important-only.html
monitor-viewer --status completed --product-session-id c89bdc86-8800-41d9-ba8b-30e2686aba10 --output viewer/session-focus.html
monitor-viewer --since 2026-03-29 --until 2026-03-29 --output viewer/day-2026-03-29.html
monitor-viewer --since 2026-03-29T14:00:00+00:00 --until 2026-03-29T15:00:00+00:00 --output viewer/hour-window.html
```

### 4. 오래된 run 정리

최근 20개만 유지:

```bash
monitor-prune --keep 20
```

dry-run:

```bash
monitor-prune --keep 20 --dry-run
```

### 5. Codex live tail

```bash
python3 prototype/codex_live_tail.py \
  --state-db ~/.codex/state_5.sqlite \
  --logs-db ~/.codex/logs_1.sqlite \
  --cursor .monitor-runs/live-tail/cursor.json \
  --output .monitor-runs/live-tail/events.jsonl \
  --monitor-session-id codex-live-tail \
  --follow \
  --poll-interval 1.0 \
  --max-polls 60
```

### 6. SQLite 저장소 적재

```bash
monitor-sync-db
```

출력:

- `data/monitor.db`

### 7. SQLite 통계 보기

```bash
monitor-db-stats
```

### 8. SQLite 조회 CLI

최근 run:

```bash
monitor-query runs --limit 10
```

특정 session 요약:

```bash
monitor-query session --product-session-id <SESSION_ID>
```

subagent lifecycle:

```bash
monitor-query subagents --limit 20
```

필터된 event:

```bash
monitor-query events --raw-event-type SubagentStart --limit 20
```

### 9. 로컬 웹 서버

```bash
monitor-serve
```

기본 주소:

- `http://127.0.0.1:8765/`

유용한 URL 예시:

```text
http://127.0.0.1:8765/
http://127.0.0.1:8765/?tool=claude-print&raw_event_type=SubagentStart
http://127.0.0.1:8765/?important_only=1
http://127.0.0.1:8765/?product_session_id=c89bdc86-8800-41d9-ba8b-30e2686aba10
http://127.0.0.1:8765/?since=2026-03-29&until=2026-03-29
http://127.0.0.1:8765/?since=2026-03-29T14:00:00%2B00:00&until=2026-03-29T15:00:00%2B00:00
```

JSON endpoint:

- `/api/payload`
- `/api/stats`
- `/api/config`
- `/healthz`

브라우저에서 서버 모드로 열면:

- `Refresh now`
- `auto refresh`
- `5s / 15s / 30s / 60s`

를 사용할 수 있습니다.

### 10. Smoke check

```bash
monitor-smoke
```

확인 항목:

- `codex`, `claude` 설치 여부
- wrapper 스크립트 존재 여부
- 핵심 파일 존재 여부
- `monitor.db` 존재 여부
- `monitor-db-stats` 동작 여부
- `monitor-query runs` 동작 여부
- `monitor-viewer` 생성 가능 여부

### 11. Local release archive

dry-run:

```bash
monitor-release --dry-run
```

실제 source archive 생성:

```bash
monitor-release 0.1.1
```

### 12. GitHub draft release

dry-run:

```bash
monitor-release-draft --repo owner/repo
```

실제 draft 생성:

```bash
monitor-release-draft --repo owner/repo --target main --create
```

## 저장 구조

### `.monitor-runs/<run>/`

- `meta/metadata.json`
- `raw/stdout.jsonl`
- `raw/stderr.log`
- `normalized/events.jsonl`
- `hooks/hooks.raw.jsonl` (Claude)
- `hooks/hooks.normalized.jsonl` (Claude)
- `runtime-plugin/` (Claude hook plugin)

### `viewer/index.html`

- `.monitor-runs/` 전체를 읽어 standalone HTML로 표시

## 운영 팁

1. **Codex live tail까지 보려면** `codexm` 기본값인 non-ephemeral을 유지하세요.
2. Claude subagent lifecycle을 보려면 `claudem` 실행 시
   - `--allowed-tools all`
   - `--permission-mode bypassPermissions`
   - 필요한 `--add-dir`
   조합이 유용합니다.
3. viewer는 정적 HTML이므로 새 run 뒤에는 다시 `monitor-viewer`를 실행해 갱신하세요.
4. Codex hidden session을 실시간에 가깝게 보려면 `codexm`를 non-ephemeral로 실행하고 live tailer를 함께 돌리세요.
5. run 수가 많아지면 먼저 `monitor-sync-db`로 SQLite에 적재하고, 이후 viewer를 DB 기반으로 바꾸는 것이 유리합니다.
