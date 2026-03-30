#!/usr/bin/env bash
set -euo pipefail

step() { echo; echo "==> $1"; }
info() { echo "    $1"; }
err()  { echo "오류: $1" >&2; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

VERSION_FILE="${REPO_ROOT}/VERSION"
DIST_DIR="${REPO_ROOT}/dist"
DRY_RUN=0
SKIP_CHECKS=0
NEW_VERSION=""

usage() {
  cat <<EOF
Usage:
  ./scripts/release.sh [--dry-run] [--skip-checks] [version]

Examples:
  ./scripts/release.sh --dry-run
  ./scripts/release.sh --dry-run 0.1.1
  ./scripts/release.sh 0.1.1

Options:
  --dry-run       상태 변경 없이 실행 계획만 출력
  --skip-checks   monitor-release-check 실행 생략
  -h, --help      도움말 출력

Notes:
  - version 인자를 주면 VERSION 파일을 그 버전으로 갱신합니다.
  - 산출물은 dist/ 아래에 생성됩니다.
EOF
}

run() {
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    info "[dry-run] $*"
  else
    "$@"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --skip-checks)
      SKIP_CHECKS=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      if [[ -n "${NEW_VERSION}" ]]; then
        err "버전 인자는 하나만 허용됩니다."
      fi
      NEW_VERSION="$1"
      shift
      ;;
  esac
done

[[ -f "${VERSION_FILE}" ]] || err "VERSION 파일이 없습니다: ${VERSION_FILE}"

CURRENT_VERSION="$(tr -d '[:space:]' < "${VERSION_FILE}")"
[[ "${CURRENT_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || err "현재 VERSION 형식이 semver가 아닙니다: ${CURRENT_VERSION}"

TARGET_VERSION="${NEW_VERSION:-${CURRENT_VERSION}}"
[[ "${TARGET_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || err "대상 버전 형식이 semver가 아닙니다: ${TARGET_VERSION}"

RELEASE_TAG="v${TARGET_VERSION}"
ARCHIVE_BASENAME="agent-monitor-${RELEASE_TAG}"
ARCHIVE_PATH="${DIST_DIR}/${ARCHIVE_BASENAME}.tar.gz"
NOTES_PATH="${DIST_DIR}/release-notes-${RELEASE_TAG}.md"
MANIFEST_PATH="${DIST_DIR}/${ARCHIVE_BASENAME}-manifest.json"
RELEASE_DATE_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

step "Release mode"
info "project type: CLI / local tooling"
info "current version: ${CURRENT_VERSION}"
info "target version: ${TARGET_VERSION}"
info "release tag: ${RELEASE_TAG}"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  info "mode: dry-run"
else
  info "mode: local archive build"
fi

step "Preflight"
command -v python3 >/dev/null 2>&1 || err "python3 가 필요합니다"
command -v tar >/dev/null 2>&1 || err "tar 가 필요합니다"
command -v shasum >/dev/null 2>&1 || err "shasum 이 필요합니다"

if [[ "${SKIP_CHECKS}" -eq 0 ]]; then
  info "monitor-release-check 실행"
  "${REPO_ROOT}/bin/monitor-release-check" >/dev/null || err "monitor-release-check 실패"
else
  info "release checks 생략"
fi

step "Version source of truth"
if [[ "${TARGET_VERSION}" != "${CURRENT_VERSION}" ]]; then
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    info "[dry-run] VERSION: ${CURRENT_VERSION} -> ${TARGET_VERSION}"
  else
    printf '%s\n' "${TARGET_VERSION}" > "${VERSION_FILE}"
    info "VERSION 갱신 완료: ${TARGET_VERSION}"
  fi
else
  info "VERSION 유지: ${TARGET_VERSION}"
fi

step "Prepare dist"
run mkdir -p "${DIST_DIR}"

step "Generate release notes"
RELEASE_NOTES_CONTENT=$(cat <<EOF
# agent-monitor ${RELEASE_TAG}

- release_date_utc: ${RELEASE_DATE_UTC}
- version: ${TARGET_VERSION}

## Highlights
- Codex wrapper + SQLite snapshot/live tail
- Claude runtime hook capture + real SubagentStart/SubagentStop validation
- SQLite event store + query CLI
- DB-backed viewer with lineage tree, compare, permalink, export, auto refresh

## Commands
- codexm
- claudem
- monitor-sync-db
- monitor-db-stats
- monitor-query
- monitor-viewer
- monitor-serve
- monitor-smoke

## Notes
- Generated paths (.monitor-runs/, data/, viewer/) are excluded from source archive.
- Review redaction/privacy needs before sharing raw logs.
EOF
)

if [[ "${DRY_RUN}" -eq 1 ]]; then
  info "[dry-run] release notes -> ${NOTES_PATH}"
else
  printf '%s\n' "${RELEASE_NOTES_CONTENT}" > "${NOTES_PATH}"
  info "release notes 생성: ${NOTES_PATH}"
fi

step "Create source archive"
TAR_ARGS=(
  -czf "${ARCHIVE_PATH}"
  --exclude='.monitor-runs'
  --exclude='data'
  --exclude='viewer'
  --exclude='prototype/__pycache__'
  --exclude='dist'
  --exclude='.DS_Store'
  -C "${REPO_ROOT}"
  .
)
run tar "${TAR_ARGS[@]}"

step "Create manifest"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  info "[dry-run] manifest -> ${MANIFEST_PATH}"
  info "[dry-run] sha256 will be computed from ${ARCHIVE_PATH}"
else
  SHA256="$(shasum -a 256 "${ARCHIVE_PATH}" | awk '{print $1}')"
  cat > "${MANIFEST_PATH}" <<EOF
{
  "name": "agent-monitor",
  "version": "${TARGET_VERSION}",
  "tag": "${RELEASE_TAG}",
  "created_at_utc": "${RELEASE_DATE_UTC}",
  "source_archive": "$(basename "${ARCHIVE_PATH}")",
  "sha256": "${SHA256}",
  "release_notes": "$(basename "${NOTES_PATH}")"
}
EOF
  info "manifest 생성: ${MANIFEST_PATH}"
  info "sha256: ${SHA256}"
fi

step "Summary"
info "release kind: local source archive"
info "version source: VERSION"
info "archive: ${ARCHIVE_PATH}"
info "release notes: ${NOTES_PATH}"
info "manifest: ${MANIFEST_PATH}"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  info "dry-run 완료"
else
  info "local release archive 생성 완료"
fi
