# Release Guide

이 문서는 `agent-monitor`의 **dry-run 릴리스 준비**를 위한 최소 가이드입니다.

현재 저장소는 앱/패키지 배포 자동화보다 **로컬 도구 릴리스 준비**에 초점을 둡니다.

## Source of truth

- version: `VERSION`

현재 버전 확인:

```bash
monitor-version
```

## 권장 순서

### 1. smoke check

```bash
monitor-smoke
```

### 2. release dry-run check

```bash
monitor-release-check
```

확인 항목:

- `VERSION` semver 형식
- 핵심 파일 존재 여부
- bin 실행 가능 여부
- `.gitignore`에 generated artifact 무시 여부
- python compile
- smoke check 결과

### 3. source archive 준비

가장 쉬운 방법:

```bash
monitor-release --dry-run
monitor-release 0.1.1
```

`monitor-release`가 하는 일:

- `VERSION` 확인 또는 갱신
- `monitor-release-check` 실행
- `dist/release-notes-vX.Y.Z.md` 생성
- `dist/agent-monitor-vX.Y.Z.tar.gz` 생성
- `dist/agent-monitor-vX.Y.Z-manifest.json` 생성

### 4. GitHub draft release 준비

기본은 dry-run:

```bash
monitor-release-draft --repo owner/repo
```

특정 target branch/sha 지정:

```bash
monitor-release-draft --repo owner/repo --target main
```

실제 draft 생성:

```bash
monitor-release-draft --repo owner/repo --target main --create
```

전제 조건:

- `monitor-release`로 `dist/` 산출물이 먼저 생성되어 있어야 함
- `gh auth status` 통과
- `monitor-release-check` 통과

업로드 자산:

- `dist/agent-monitor-vX.Y.Z.tar.gz`
- `dist/agent-monitor-vX.Y.Z-manifest.json`

릴리스 노트:

- `dist/release-notes-vX.Y.Z.md`

직접 tar를 만들고 싶다면:

권장 tarball 예:

```bash
tar -czf "agent-monitor-v$(cat VERSION).tar.gz" \
  --exclude='.monitor-runs' \
  --exclude='data' \
  --exclude='viewer' \
  --exclude='prototype/__pycache__' \
  .
```

## 태그 규칙

- 권장 tag: `v$(cat VERSION)`

예:

- `0.1.0` → `v0.1.0`

## Release notes 템플릿

```md
# agent-monitor vX.Y.Z

## Highlights
- Codex wrapper + SQLite snapshot/live tail
- Claude runtime hook capture + real SubagentStart/SubagentStop validation
- SQLite event store + query CLI
- DB-backed viewer, lineage tree, compare, permalink, export, auto refresh

## Commands
- `codexm`
- `claudem`
- `monitor-sync-db`
- `monitor-viewer`
- `monitor-serve`
- `monitor-query`
- `monitor-smoke`

## Notes
- Generated paths (`.monitor-runs/`, `data/`, `viewer/`) are not part of the release archive.
- Review redaction/privacy needs before sharing raw logs.
```

실제 작성 시에는 `CHANGELOG.md`의 해당 버전 섹션을 source of truth처럼 사용하고,
`dist/release-notes-vX.Y.Z.md`는 GitHub Release 본문용으로 다듬는 것을 권장합니다.

## Changelog 운영 규칙

- 새 버전을 만들 때 `CHANGELOG.md`에 먼저 반영
- release notes는 changelog를 짧게 재가공
- 내부 리팩터링보다 **사용자가 체감하는 기능/명령/운영 개선**을 우선 적기

## 현재 범위

이 문서는 **publish 전 단계**까지 다룹니다.

아직 포함하지 않는 것:

- GitHub Release publish 후 Homebrew 연동 자동화
- Homebrew Formula/Cask
- signing / notarization

필요하면 다음 단계에서 추가합니다.
