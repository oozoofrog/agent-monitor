# Subagent Test Plan

## Goal

실제 Claude runtime hook이 `SubagentStart`와 `SubagentStop`를 기록하는지 검증한다.

## Task 1

`docs/monitoring-research.md`를 읽고 현재 best-known architecture를 한 문장으로 요약한다.

## Task 2

`prototype/` 디렉터리의 핵심 파일들을 분류한다.

- Codex 관련
- Claude 관련
- 공통 스키마/수집기

## Constraints

- 파일 수정 금지
- 각 작업은 별도 subagent에 위임
- 최종 응답은 두 개의 bullet만 출력
