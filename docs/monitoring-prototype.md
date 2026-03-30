# Monitoring Prototype Notes

## 생성물

- schema: `schemas/monitor-event.schema.json`
- collector: `prototype/collector.py`
- wrapper: `prototype/monitor_wrap.py`
- Codex DB adapter: `prototype/codex_state_adapter.py`
- Codex live tailer: `prototype/codex_live_tail.py`
- timeline viewer builder: `prototype/build_timeline_viewer.py`
- raw fixtures: `samples/raw/*`
- normalized fixtures: `samples/normalized/*`

## 지원 입력 포맷

- `codex-jsonl`
  - 대상: `codex exec --json` 출력
- `claude-stream-json`
  - 대상: `claude -p --verbose --output-format stream-json` 출력
- `claude-hook-json`
  - 대상: Claude hook command stdin payload를 파일로 append한 JSONL

## 사용 예시

### Codex

```bash
python3 prototype/monitor_wrap.py codex-exec \
  --runs-dir .monitor-runs \
  --cwd "$PWD" \
  --prompt 'Reply with the single token OK. Do not use any tools.'
```

또는 collector만 직접 호출:

```bash
python3 prototype/collector.py \
  --input-format codex-jsonl \
  --input samples/raw/codex-ok.jsonl \
  --output samples/normalized/codex-ok.normalized.jsonl
```

### Claude stream-json

```bash
python3 prototype/monitor_wrap.py claude-print \
  --runs-dir .monitor-runs \
  --cwd "$PWD" \
  --prompt 'Reply with the single token OK. Do not use any tools.'
```

실제 subagent lifecycle 검증용 예시:

```bash
python3 prototype/monitor_wrap.py claude-print \
  --runs-dir .monitor-runs \
  --cwd "$PWD" \
  --max-turns 8 \
  --allowed-tools all \
  --permission-mode bypassPermissions \
  --add-dir "$PWD" \
  --prompt "Immediately use the Task tool to dispatch exactly two fresh subagents..."
```

또는 collector만 직접 호출:

```bash
python3 prototype/collector.py \
  --input-format claude-stream-json \
  --input samples/raw/claude-ok.stream.jsonl \
  --output samples/normalized/claude-ok.normalized.jsonl
```

### Claude hook payload

```bash
python3 prototype/monitor_wrap.py claude-hook-sink \
  --raw-file /tmp/claude-hook.raw.jsonl \
  --normalized-file /tmp/claude-hook.normalized.jsonl < hook-payload.json
```

또는 collector만 직접 호출:

```bash
python3 prototype/collector.py \
  --input-format claude-hook-json \
  --input samples/raw/claude-subagent-start.hook.jsonl \
  --output samples/normalized/claude-subagent-start.normalized.jsonl
```

## 공통 스키마 핵심 필드

- `product`
- `surface`
- `raw_event_type`
- `category`
- `action`
- `status`
- `session.product_session_id`
- `lineage.child_product_session_ids`
- `lineage.child_agent_ids`
- `entity.id`
- `entity.kind`
- `context.*`
- `summary`
- `data`
- `raw`

## 현재 한계

1. Codex interactive TUI 자체 stdout은 아직 직접 수집하지 않는다.
2. Claude child **session id**는 hook payload만으로는 직접 안 보일 수 있고, 현재는 `agent_id`와 `agent_transcript_path` 중심으로 잡는다.
3. process tree / PID / shell command root는 wrapper 단계에서 채워야 한다.
4. privacy redaction은 현재 `summary` preview만 축약하고 `raw`는 원문을 보존한다. 실제 운영 전 redaction 정책이 필요하다.

## Codex SQLite snapshot adapter

```bash
python3 prototype/codex_state_adapter.py \
  --state-db ~/.codex/state_5.sqlite \
  --logs-db ~/.codex/logs_1.sqlite \
  --thread-limit 10 \
  --log-limit 20 \
  --output samples/normalized/codex-state-snapshot.normalized.jsonl
```

이 adapter는 아래를 공통 스키마로 변환한다.

- `threads`
- `thread_spawn_edges`
- `logs`

현재 로컬 DB 기준 검증 결과:

- thread 10개
- edge 0개
- log 20개

즉, **wrapper가 없어도** Codex 쪽은 state DB에서 최근 세션/로그 snapshot을 부분 복원할 수 있다.

## Codex SQLite live tail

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

핵심 동작:

- `threads.rowid`
- `thread_spawn_edges.rowid`
- `logs.id`

를 cursor로 유지하며 새 레코드만 append한다.

### 실제 검증

1. baseline cursor 생성
2. `codex exec`를 **non-ephemeral** 로 1회 실행
3. 같은 cursor로 live tail 재실행

결과:

- 새 thread 1개 감지
- 새 log 4개 감지
- 총 5개 새 normalized event append

실제 캡처된 new thread 예:

- `019d3a20-0e61-7871-904e-4854ab3f2cd9`

즉, Codex는 이제

- stdout wrapper 경로
- SQLite snapshot 경로
- SQLite live tail 경로

를 모두 갖는다.

## Unified timeline viewer

```bash
python3 prototype/build_timeline_viewer.py \
  --runs-dir .monitor-runs \
  --output viewer/index.html
```

출력:

- `viewer/index.html`

특징:

- standalone HTML
- run 목록 / tool filter / search
- event table
- raw JSON details 펼쳐보기

현재 샘플 기준:

- run 12개를 하나의 viewer로 합쳐서 볼 수 있다.

## 실제 wrapper smoke test

- Codex wrapper 실행 성공
  - run dir 예시: `.monitor-runs/20260329T134527Z-codex-exec-codex-20260329T134527Z-d238c3ea`
  - `meta/metadata.json`, `raw/stdout.jsonl`, `normalized/events.jsonl` 생성 확인
- Claude wrapper 실행 성공
  - 현재 권장 경로는 `--plugin-dir`로 주입하는 **runtime hook plugin**
  - run dir 예시: `.monitor-runs/20260329T135941Z-claude-print-claude-20260329T135941Z-9d829402`
  - `meta/metadata.json`, `raw/stdout.jsonl`, `normalized/events.jsonl` 생성 확인
  - `hooks/hooks.raw.jsonl`, `hooks/hooks.normalized.jsonl` 생성 확인
  - 실제 검증된 hook payload:
    - `SessionStart`
    - `SessionEnd`
- Claude 실제 subagent lifecycle 검증 성공
  - run dir 예시: `.monitor-runs/20260329T140618Z-claude-print-claude-20260329T140618Z-842b4b8e`
  - `hook_event_count=20`
  - 실제 `SubagentStart` 2건, `SubagentStop` 2건 캡처
  - 캡처된 child agent id 예시:
    - `a62234d8939fd26d4`
    - `ae8e0f5d2900eb3e6`
  - subagent 실행에는 `--allowed-tools all`, `--permission-mode bypassPermissions`, `--add-dir`가 유용했다.
- Claude hook sink는 synthetic stdin payload로 append + normalize 동작을 확인했다.

## Claude hook injection 방식

- 실패했던 방식: `--settings` 기반 direct hook 설정
- 실제 동작한 방식: `--plugin-dir <runtime-plugin>`
  - wrapper가 run 디렉터리 내부에 임시 plugin을 생성한다.
  - plugin 구조:
    - `.claude-plugin/plugin.json`
    - `hooks/hooks.json`
  - hook command는 `prototype/monitor_wrap.py claude-hook-sink`를 호출한다.

즉, 현재 wrapper에서 Claude hook capture는 **runtime plugin 방식**을 표준 경로로 사용한다.

또한 hook normalized 이벤트에는 이제 `session.monitor_session_id`도 채워진다.

## 다음 단계

- wrapper(`codexm`, `claudem`)에서 `monitor_session_id`, PID, cwd, git sha를 함께 기록
- Claude hook command를 실제 append-only raw log로 연결
- Codex `state_*.sqlite`의 `threads`, `thread_spawn_edges`, `logs`를 **live tail**하는 adapter 고도화 (dedupe / archival / edge-rich session 검증)
- normalized event store(SQLite or DuckDB)와 타임라인 뷰 고도화
