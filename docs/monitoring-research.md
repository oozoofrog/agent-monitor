# Monitoring Research: Codex + Claude Hidden Session Flow

작성일: 2026-03-29

## 1. 문제 정의

사용자는 메인 터미널 세션에서 보이는 출력만으로는 다음 흐름을 추적하기 어렵다.

- Codex/Claude가 생성한 subagent / sub session / task
- 세션 간 parent-child 관계
- 어떤 tool/process가 어느 세션에서 실행되었는지
- 세션 종료 후 무엇이 남았는지

목표는 **upstream 바이너리 패치 없이**, 로컬에서 **세션 계보 + 이벤트 타임라인 + 재생 가능한 raw log**를 남기는 방법을 설계하는 것이다.

## 2. round 1 핵심 가설

> native structured stream + existing local state store + hooks 만으로도 monitor MVP를 만들 수 있다.

판정: **keep**

## 3. 증거 요약

### 3.1 Codex에서 확인한 관측 표면

1. `codex exec --json`은 stdout으로 JSONL 이벤트를 출력한다.
   - 로컬 smoke test에서 `thread.started`, `turn.started`, `item.completed`, `turn.completed`를 확인했다.
   - 최소한 non-interactive 실행은 wrapper만으로 이벤트를 바로 수집할 수 있다.
2. `openai/codex` 공개 소스의 `event_processor_with_jsonl_output.rs`는 JSON 출력이 단순 최종 응답이 아니라 아래 항목을 포함하도록 매핑한다.
   - `commandExecution`
   - `fileChange`
   - `mcpToolCall`
   - `collabAgentToolCall`
   - `webSearch`
   - turn 시작/완료/실패
3. app-server protocol schema는 세션/스레드 자체에 lineage 단서를 넣고 있다.
   - `ThreadListResponse`의 `source.subAgent.thread_spawn.parent_thread_id`, `depth`, `agent_nickname`, `agent_role`
   - `ThreadStartResponse`/`ThreadForkResponse`의 `collabAgentToolCall`, `receiverThreadIds`, `senderThreadId`
4. 로컬 `~/.codex`에는 이미 상태 저장소가 있다.
   - `state_5.sqlite`
   - `logs_1.sqlite`
   - `session_index.jsonl`, `history.jsonl`
5. 로컬 SQLite schema에서 lineage 전용 테이블을 확인했다.
   - `threads`
   - `thread_spawn_edges`
   - `agent_jobs`
   - `logs`
6. `openai/codex` 소스에는 notification hook와 OTEL exporter도 존재한다.
   - turn 완료 notify payload에 `thread_id`, `turn_id`, `cwd`, `input_messages`, `last_assistant_message`
   - OTEL log/trace/metrics exporter 지원

### 3.2 Claude에서 확인한 관측 표면

1. Claude CLI는 `-p --verbose --output-format stream-json`으로 machine-readable 이벤트를 출력한다.
2. 로컬 smoke test에서 아래 event type을 확인했다.
   - `system/hook_started`
   - `system/hook_response`
   - `assistant`
   - `result`
   - 각 이벤트에 `session_id` 포함
3. Claude Code 공식 hook 문서는 lifecycle event를 폭넓게 노출한다.
   - `PreToolUse`, `PostToolUse`, `Notification`, `ConfigChange`
   - `SubagentStart`, `SubagentStop`
   - `TaskCreated`, `TaskCompleted`
   - `SessionStart`, `SessionEnd`, `TeammateIdle`
4. Claude CLI는 `--debug-file`, `--session-id`, `--continue`, `--resume`, `--worktree`, `--teammate-mode` 등을 제공한다.
5. 로컬 `~/.claude`에도 디버그/세션/telemetry/hook 관련 상태 저장소가 이미 존재한다.
   - `debug/`
   - `sessions/`
   - `telemetry/`
   - `history.jsonl`
   - `session-env/`

## 4. baseline 평가

현재 baseline은 **2/8**이다.

| 축 | 점수 | 이유 |
|---|---:|---|
| session identity | 1 | 제품별 session id는 있지만 사용자가 통합해서 보기 어렵다 |
| parent-child lineage | 0 | 세션 계보를 한곳에서 재구성할 도구가 없다 |
| tool/process visibility | 1 | 일부 로그/디버그는 존재하지만 사용자 친화적이지 않다 |
| persistent replayability | 0 | raw log가 흩어져 있고 normalize된 replay artifact가 없다 |

## 5. round 1 이후 best-known state

현재 가장 유망한 방향은 **wrapper + hooks + state tail** 3층 구조다.

### Layer A. Invocation wrapper

`codex`와 `claude`를 직접 부르지 않고 아래 wrapper를 통해 실행한다.

- `codexm ...`
  - non-interactive는 `codex exec --json` 강제
  - interactive는 실행 전후 메타데이터와 PID, cwd, git sha 기록
- `claudem ...`
  - automation은 `claude -p --verbose --output-format stream-json`
  - interactive는 `--debug-file`와 hook config를 함께 적용

wrapper 책임:

- `monitor_session_id` 발급
- `parent_monitor_session_id` 전달
- raw stdout/stderr 캡처
- process tree root PID 저장
- 실행 메타데이터(JSON) 기록

### Layer B. Tool-native collectors

#### Codex adapter

우선순위:

1. `exec --json` stdout 수집
2. `state_*.sqlite`의 `threads`, `thread_spawn_edges`, `agent_jobs` 조회
3. `logs_*.sqlite` tail
4. 필요 시 notify hook / OTEL exporter 활용

#### Claude adapter

우선순위:

1. `stream-json` stdout 수집
2. hooks (`SubagentStart`, `SubagentStop`, `PreToolUse`, `PostToolUse`, `TaskCreated`, `TaskCompleted`, `Notification`)를 collector로 전송
3. `--debug-file` 및 `~/.claude/debug`, `~/.claude/telemetry` 보조 사용

### Layer C. Normalizer + store

raw event를 공통 이벤트로 변환한다.

권장 공통 필드:

- `ts`
- `tool_family` (`codex` | `claude`)
- `surface` (`stdout_json`, `hook`, `sqlite`, `debug_file`, `otel`, `process_observer`)
- `monitor_session_id`
- `product_session_id`
- `parent_product_session_id`
- `event_type`
- `event_status`
- `agent_role`
- `agent_nickname`
- `turn_id`
- `tool_call_id`
- `process_id`
- `cwd`
- `model`
- `payload_ref`
- `payload_preview`
- `privacy_level`

raw payload는 append-only로 보존하고, normalized event는 별도 SQLite/Parquet/JSONL에 저장한다.

## 6. 옵션 비교

| 옵션 | 장점 | 단점 | round 1 판정 |
|---|---|---|---|
| wrapper-only | 가장 단순, 빠르게 시작 가능 | interactive lineage 누락 가능 | 보조 수단으로 keep |
| wrapper + hooks/state tail | 제품 고유 lifecycle을 더 잘 포착 | adapter가 2개 필요 | **권장안** |
| OS-level process observer 중심 | 제품 비의존, 숨은 child process 감시 가능 | 의미론 부족, noisy | tie-breaker용 보조층 |

## 7. 권장 MVP

### MVP scope

1. `codex exec --json`와 `claude stream-json` 수집기 구현
2. Claude hooks를 로컬 collector endpoint 또는 append-only file로 연결
3. Codex `thread_spawn_edges` + `threads` 조회기로 lineage 복원
4. 세션 트리 + 타임라인을 그리는 간단한 TUI 또는 웹 UI

### MVP hard gates 대응

- machine-readable stream: 충족
- parent-child lineage: Codex는 직접 근거 있음, Claude는 hook + session wrapper로 보강 가능
- binary patch 없음: 충족
- persistent replay artifact: raw JSONL + normalized store로 충족 가능

## 8. 남은 리스크

1. Codex interactive TUI는 `exec --json`만큼 직접적인 stdout JSON이 없을 수 있다.
2. Claude는 hook/plugin가 많아 noise filtering 규칙이 필요하다.
3. prompt 원문 수집은 privacy 문제가 크므로 기본 redaction/hash 정책이 필요하다.
4. 두 제품 모두 내부 schema drift 가능성이 있으므로 raw payload 보존이 필수다.

## 9. 다음 실험 제안

### round 2 후보

가설:

> 공통 normalized event schema를 먼저 고정하면 wrapper와 adapter 구현 복잡도를 크게 줄일 수 있다.

변경:

- `schemas/monitor-event.schema.json` 초안 작성
- `prototype/collector.py` 입력 포맷 2종(`codex-jsonl`, `claude-stream-json`)만 우선 파싱

평가:

- event 10종 이상을 schema 하나로 무손실 매핑 가능한가
- lineage 필드가 비지 않는가
- raw payload ref와 normalized summary가 함께 남는가

## 10. 로컬 smoke test 메모

### Codex

실행:

`codex exec --json --skip-git-repo-check --ephemeral 'Reply with the single token OK. Do not use any tools.'`

관측:

- `thread.started`
- `turn.started`
- `item.completed(agent_message)`
- `turn.completed(usage)`

### Claude

실행:

`claude -p --verbose --output-format stream-json --max-turns 1 --max-budget-usd 0.05 'Reply with the single token OK. Do not use any tools.'`

관측:

- `hook_started`
- `hook_response`
- `assistant`
- `result`
- 모든 event에 `session_id`

부가 관찰:

- hook/plugin loading이 생각보다 많아 noise normalization이 필요하다.
- budget 관련 결과는 마지막 `result` 이벤트에서 별도로 반환될 수 있다.

## 11. 참고 링크

- OpenAI Codex CLI repo: https://github.com/openai/codex
- Codex config docs: https://github.com/openai/codex/blob/main/docs/config.md
- Codex JSONL event processor: https://github.com/openai/codex/blob/main/codex-rs/exec/src/event_processor_with_jsonl_output.rs
- Codex thread list schema: https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/schema/json/v2/ThreadListResponse.json
- Codex thread start schema: https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/schema/json/v2/ThreadStartResponse.json
- Codex legacy notify hook: https://github.com/openai/codex/blob/main/codex-rs/hooks/src/legacy_notify.rs
- Codex OTEL provider: https://github.com/openai/codex/blob/main/codex-rs/otel/src/provider.rs
- Claude CLI reference: https://code.claude.com/docs/en/cli-reference
- Claude hooks guide: https://code.claude.com/docs/en/hooks-guide
- Claude hooks reference: https://code.claude.com/docs/en/hooks


## 12. round 2 결과 — 공통 스키마와 collector prototype

### 가설

> 공통 normalized event schema를 먼저 고정하면 wrapper와 adapter 구현 복잡도를 줄이고, 서로 다른 제품 로그를 같은 타임라인으로 재생할 수 있다.

판정: **keep**

### 구현

- `schemas/monitor-event.schema.json`
- `prototype/collector.py`
- `samples/raw/*`
- `samples/normalized/*`
- `docs/monitoring-prototype.md`

### 검증 포인트

1. Codex `exec --json` 샘플 4개 이벤트를 공통 스키마로 변환했다.
2. Codex synthetic `collab_tool_call` 샘플에서 `lineage.child_product_session_ids=["thread-child-1"]`를 보존했다.
3. Claude `stream-json` 샘플 4개 이벤트를 공통 스키마로 변환했다.
4. Claude hook synthetic `SubagentStart`/`SubagentStop` 샘플에서 `entity.id=agent-abc123`, `category=agent`, `action=started/stopped`를 보존했다.
5. 파이썬 최소 검증(assertions)로 normalization 결과를 확인했다.

### 왜 의미가 있는가

- 이제 raw event와 normalized event가 분리되었다.
- Codex는 child **thread id**, Claude는 child **agent id**를 공통 lineage 필드로 수용할 수 있음을 보였다.
- 실제 수집기(wrapper/hook appender)가 붙으면 바로 동일 schema로 저장 가능하다.

### 남은 차이

- Codex는 child thread id가 직접 보이는 편이다.
- Claude는 hook payload에서 `agent_id`와 `agent_transcript_path`가 먼저 보이고, child session id는 직접적이지 않을 수 있다.
- 따라서 공통 schema는 `child_product_session_ids`와 `child_agent_ids`를 둘 다 유지해야 한다.

## 13. round 3 결과 — wrapper prototype

### 가설

> 실제 CLI 실행을 감싸는 wrapper를 두면 raw/normalized 이벤트와 실행 메타데이터를 같은 run 디렉터리에 묶어 저장할 수 있다.

판정: **keep**

### 구현

- `prototype/monitor_wrap.py`
- `.monitor-runs/<timestamp>-<tool>-<monitor_session_id>/`
  - `meta/metadata.json`
  - `raw/stdout.jsonl`
  - `raw/stderr.log`
  - `normalized/events.jsonl`
  - Claude의 경우 `meta/claude-settings.json`, `hooks/` 하위 경로 추가

### 검증 포인트

1. Codex wrapper로 실제 `codex exec --json` 실행을 감쌌다.
2. wrapper가 `monitor_session_id`, PID, exit code, command, cwd를 `metadata.json`에 남겼다.
3. Codex normalized event에 `session.monitor_session_id`가 실제로 채워졌다.
4. Claude wrapper는 현재 인증 실패로 끝났지만, 실패 상황에서도 raw/normalized 로그와 run metadata를 일관되게 남겼다.
5. Claude hook sink는 synthetic stdin payload를 받아 raw append + normalized append를 수행했다.

### 왜 의미가 있는가

- 이제 “실행 단위(run)”가 파일시스템에서 독립된 묶음으로 보존된다.
- 세션 내부 `product_session_id`와 외부 wrapper의 `monitor_session_id`가 분리되었다.
- 이후 SQLite tail, hook append, process tree observer가 붙어도 같은 run 디렉터리 구조를 그대로 재사용할 수 있다.

### 한계

- Claude hook이 실제 interactive/session run에서 end-to-end로 기록되는지는 아직 미검증이다.
- Codex interactive TUI 자체를 wrapper 하나만으로 fully observable 하게 만들지는 못했다.
- wrapper는 현재 non-interactive happy path 중심이다.

## 14. round 4 결과 — Codex SQLite snapshot adapter

### 가설

> Codex는 wrapper 없이도 로컬 SQLite 상태 저장소만으로 최근 세션/로그 snapshot을 공통 스키마로 복원할 수 있다.

판정: **keep**

### 구현

- `prototype/codex_state_adapter.py`
- 출력 샘플: `samples/normalized/codex-state-snapshot.normalized.jsonl`

### 검증 포인트

1. 실제 `~/.codex/state_5.sqlite`와 `~/.codex/logs_1.sqlite`를 읽었다.
2. 최근 thread 10개와 log 20개를 공통 스키마로 변환했다.
3. 각 thread event에 `cwd`, `model`, `approval_mode`, `rollout_path`가 들어갔다.
4. log event는 `thread_id`와 `process_uuid`를 보존했다.
5. 현재 샘플 DB에는 `thread_spawn_edges`가 없어서 edge count는 0이었지만, adapter 경로 자체는 준비되었다.

### 왜 의미가 있는가

- Codex는 hidden session 관측에서 **stdout wrapper + state DB snapshot/tail**의 이중 경로를 확보했다.
- interactive TUI처럼 stdout이 구조화되지 않더라도 state DB에서 최근 session inventory를 복원할 수 있다.
- 이후 live tail만 붙이면 Codex 쪽은 실제 모니터에 상당히 가까워진다.

### 새로 확인한 리스크

- state DB에는 `title`, `first_user_message` 등 민감한 텍스트가 평문으로 들어갈 수 있어 redaction 정책이 더 중요하다.
- 현재 DB 샘플에는 spawn edge가 없어 lineage 복원 검증은 synthetic/향후 실제 subagent 세션으로 보강해야 한다.
