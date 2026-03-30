#!/usr/bin/env bash
set -euo pipefail

step() { echo; echo "==> $1"; }
info() { echo "    $1"; }
err()  { echo "오류: $1" >&2; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

VERSION_FILE="${REPO_ROOT}/VERSION"
DIST_DIR="${REPO_ROOT}/dist"
CREATE=0
DRY_RUN=1
REPO=""
TARGET=""
TAG=""
TITLE=""

usage() {
  cat <<EOF
Usage:
  ./scripts/release-draft.sh --repo owner/repo [--target branch-or-sha] [--create]

Examples:
  ./scripts/release-draft.sh --repo oozoofrog/agent-monitor
  ./scripts/release-draft.sh --repo oozoofrog/agent-monitor --target main
  ./scripts/release-draft.sh --repo oozoofrog/agent-monitor --create

Defaults:
  - 기본 동작은 dry-run
  - --create 를 줄 때만 실제 GitHub draft release 생성
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)
      REPO="${2:-}"; shift 2 ;;
    --target)
      TARGET="${2:-}"; shift 2 ;;
    --tag)
      TAG="${2:-}"; shift 2 ;;
    --title)
      TITLE="${2:-}"; shift 2 ;;
    --create)
      CREATE=1
      DRY_RUN=0
      shift ;;
    --dry-run)
      CREATE=0
      DRY_RUN=1
      shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      err "알 수 없는 인자: $1" ;;
  esac
done

[[ -n "${REPO}" ]] || err "--repo owner/repo 가 필요합니다"
[[ -f "${VERSION_FILE}" ]] || err "VERSION 파일이 없습니다"

VERSION="$(tr -d '[:space:]' < "${VERSION_FILE}")"
[[ "${VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || err "VERSION 형식이 semver가 아닙니다: ${VERSION}"

TAG="${TAG:-v${VERSION}}"
TITLE="${TITLE:-agent-monitor ${TAG}}"
ARCHIVE_PATH="${DIST_DIR}/agent-monitor-${TAG}.tar.gz"
NOTES_PATH="${DIST_DIR}/release-notes-${TAG}.md"
MANIFEST_PATH="${DIST_DIR}/agent-monitor-${TAG}-manifest.json"

step "Preflight"
command -v gh >/dev/null 2>&1 || err "gh CLI 가 필요합니다"
gh auth status >/dev/null 2>&1 || err "gh auth status 실패"
"${REPO_ROOT}/bin/monitor-release-check" >/dev/null || err "monitor-release-check 실패"
[[ -f "${ARCHIVE_PATH}" ]] || err "source archive가 없습니다: ${ARCHIVE_PATH} (먼저 monitor-release 실행)"
[[ -f "${NOTES_PATH}" ]] || err "release notes가 없습니다: ${NOTES_PATH}"
[[ -f "${MANIFEST_PATH}" ]] || err "manifest가 없습니다: ${MANIFEST_PATH}"

step "Draft release plan"
info "repo: ${REPO}"
info "tag: ${TAG}"
info "title: ${TITLE}"
info "archive: ${ARCHIVE_PATH}"
info "notes: ${NOTES_PATH}"
info "manifest: ${MANIFEST_PATH}"
if [[ -n "${TARGET}" ]]; then
  info "target: ${TARGET}"
fi
if [[ "${DRY_RUN}" -eq 1 ]]; then
  info "mode: dry-run"
else
  info "mode: create draft"
fi

CMD=(
  gh release create "${TAG}"
  "${ARCHIVE_PATH}"
  "${MANIFEST_PATH}"
  --repo "${REPO}"
  --draft
  --title "${TITLE}"
  --notes-file "${NOTES_PATH}"
)
if [[ -n "${TARGET}" ]]; then
  CMD+=(--target "${TARGET}")
fi

step "Command"
printf '    %q ' "${CMD[@]}"
echo

if [[ "${DRY_RUN}" -eq 1 ]]; then
  step "Done"
  info "dry-run 완료"
  exit 0
fi

step "Create draft release"
"${CMD[@]}"

step "Done"
info "GitHub draft release 생성 완료"
