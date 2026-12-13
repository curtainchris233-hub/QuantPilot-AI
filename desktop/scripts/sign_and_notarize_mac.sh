#!/usr/bin/env bash
# QuantPilot AI 2.0 — macOS Bottom-Up Recursive Signing & Notarization Pipeline
# Implements ADR-01 / P7-T1:
#   1. Sign all nested Mach-O binaries inside python-sidecar/_internal (deepest-first)
#      plus any nested framework/bundle inside _internal (e.g. Python.framework).
#   2. Sign python-sidecar/quantpilot-local-api main binary (and any unpacked resource Mach-O).
#   3. Sign Electron frameworks (nested Libraries/Helpers/Resources first, then *.framework)
#      and Electron Helper *.app bundles explicitly bottom-up (never relying on `--deep`).
#   4. Sign outermost QuantPilot AI.app bundle.
#   5. Verify with `codesign --verify --deep --strict --verbose=2` and
#      `spctl --assess --type execute --verbose=4`.
#   6. Optionally submit to Apple Notarization (`xcrun notarytool submit --wait`) and
#      staple (`xcrun stapler staple`) when notarization env vars are configured.
#
# Fail-closed policy:
#   - Refuses to sign if APPLE_SIGNING_IDENTITY is unset/empty unless --dry-run is passed.
#   - Never embeds credentials, personal paths, or Apple Developer secrets.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ENTITLEMENTS="${SCRIPT_DIR}/../build/entitlements.mac.plist"

DRY_RUN=0
SKIP_NOTARIZE=0
ENTITLEMENTS_PLIST="${APPLE_ENTITLEMENTS_PATH:-${DEFAULT_ENTITLEMENTS}}"
APP_PATH=""

TMP_WORK_DIR=""
cleanup() {
  if [ -n "${TMP_WORK_DIR}" ] && [ -d "${TMP_WORK_DIR}" ]; then
    rm -rf "${TMP_WORK_DIR}"
  fi
}
trap cleanup EXIT

usage() {
  cat <<'EOF'
Usage:
  sign_and_notarize_mac.sh [--dry-run] [--skip-notarize] [--entitlements <plist>] <path-to-app>

Options:
  --dry-run                Inspect bundle layout, validate entitlements, and list/count
                           every Mach-O target in exact Bottom-Up signing order without
                           running codesign or requiring APPLE_SIGNING_IDENTITY.
  --skip-notarize          Sign and verify only; skip xcrun notarytool / stapler even if
                           notarization environment variables are set.
  --entitlements <plist>   Path to Hardened Runtime entitlements plist
                           (default: desktop/build/entitlements.mac.plist).
  -h, --help               Show this help message.

Environment variables (read-only, never stored in repository):
  APPLE_SIGNING_IDENTITY       Required for signing (e.g. "Developer ID Application: ...").
                               Script fails closed (exit 1) when unset unless --dry-run.
  APPLE_NOTARY_PROFILE         Optional keychain profile name for `xcrun notarytool`.
  APPLE_ID                     Optional Apple ID email (used with APPLE_TEAM_ID and
  APPLE_TEAM_ID                APPLE_APP_SPECIFIC_PASSWORD if APPLE_NOTARY_PROFILE is unset).
  APPLE_APP_SPECIFIC_PASSWORD  Optional app-specific password for `xcrun notarytool`.
EOF
}

log_info() {
  printf '[mac-sign] %s\n' "$*"
}

log_err() {
  printf '[mac-sign] ERROR: %s\n' "$*" >&2
}

require_cmd() {
  local cmd="$1"
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    log_err "Required macOS tool not found in PATH: ${cmd}"
    exit 1
  fi
}

# Sort newline-delimited paths deepest-first (path-component count desc, then lexical asc).
# Safe with spaces in path names and compatible with macOS stock Bash 3.2.
sort_deepest_first() {
  LC_ALL=C awk -F'/' 'NF > 0 { printf "%04d\t%s\n", NF, $0 }' \
    | LC_ALL=C sort -t $'\t' -k1,1nr -k2,2 \
    | cut -f2-
}

# Discover all regular Mach-O files under a root directory (excludes symlinks,
# handles single-arch and universal Mach-O binaries cleanly).
discover_macho_files() {
  local search_root="$1"
  if [ ! -d "${search_root}" ]; then
    return 0
  fi
  find "${search_root}" -type f -exec file -h -- {} + 2>/dev/null \
    | LC_ALL=C awk '/: [[:space:]]*Mach-O/ && !/\(for architecture / { sub(/: [[:space:]]*Mach-O.*$/, ""); print }' \
    | sort_deepest_first
}

# Sign a single Mach-O binary or bundle with Hardened Runtime + secure timestamp.
sign_target() {
  local target="$1"
  local use_entitlements="$2"

  if [ "${DRY_RUN}" -eq 1 ]; then
    return 0
  fi

  if [ "${use_entitlements}" = "with-entitlements" ]; then
    codesign \
      --force \
      --options runtime \
      --timestamp \
      --entitlements "${ENTITLEMENTS_PLIST}" \
      --sign "${APPLE_SIGNING_IDENTITY}" \
      "${target}"
  else
    codesign \
      --force \
      --options runtime \
      --timestamp \
      --sign "${APPLE_SIGNING_IDENTITY}" \
      "${target}"
  fi
}

# Parse CLI flags cleanly (supports flags before or after <path-to-app>).
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --skip-notarize)
      SKIP_NOTARIZE=1
      shift
      ;;
    --entitlements)
      if [ "$#" -lt 2 ]; then
        log_err "--entitlements requires a file path argument."
        exit 2
      fi
      ENTITLEMENTS_PLIST="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      log_err "Unknown option: $1"
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "${APP_PATH}" ]; then
        log_err "Unexpected extra positional argument: $1"
        exit 2
      fi
      APP_PATH="$1"
      shift
      ;;
  esac
done

if [ -z "${APP_PATH}" ]; then
  log_err "Missing required <path-to-app> argument."
  usage >&2
  exit 2
fi

# Strip trailing slash if present for consistent path matching.
APP_PATH="${APP_PATH%/}"

if [ ! -d "${APP_PATH}" ] || [ "${APP_PATH##*.}" != "app" ]; then
  log_err "Target must be an existing macOS .app bundle directory: ${APP_PATH}"
  exit 1
fi

if [ ! -f "${ENTITLEMENTS_PLIST}" ]; then
  log_err "Entitlements plist not found: ${ENTITLEMENTS_PLIST}"
  exit 1
fi

require_cmd file
require_cmd plutil

if ! plutil -lint "${ENTITLEMENTS_PLIST}" >/dev/null; then
  log_err "Entitlements plist failed XML validation: ${ENTITLEMENTS_PLIST}"
  exit 1
fi

# Validate expected QuantPilot AI app bundle layout.
SIDECAR_DIR="${APP_PATH}/Contents/Resources/python-sidecar"
SIDECAR_INTERNAL_DIR="${SIDECAR_DIR}/_internal"
SIDECAR_MAIN_BIN="${SIDECAR_DIR}/quantpilot-local-api"
FRAMEWORKS_DIR="${APP_PATH}/Contents/Frameworks"
MACOS_DIR="${APP_PATH}/Contents/MacOS"
INFO_PLIST="${APP_PATH}/Contents/Info.plist"

if [ ! -d "${MACOS_DIR}" ] || [ ! -f "${INFO_PLIST}" ]; then
  log_err "Invalid .app bundle structure (missing Contents/MacOS or Contents/Info.plist): ${APP_PATH}"
  exit 1
fi

if [ ! -d "${SIDECAR_INTERNAL_DIR}" ] || [ ! -f "${SIDECAR_MAIN_BIN}" ]; then
  log_err "Missing expected PyInstaller sidecar layout under: ${SIDECAR_DIR}"
  exit 1
fi

# Strict fail-closed identity check when not in --dry-run mode.
SIGNING_IDENTITY_TRIMMED="$(printf '%s' "${APPLE_SIGNING_IDENTITY:-}" | tr -d '[:space:]')"
if [ "${DRY_RUN}" -eq 0 ]; then
  if [ -z "${SIGNING_IDENTITY_TRIMMED}" ]; then
    log_err "APPLE_SIGNING_IDENTITY is not set. Failing closed (unsigned packages remain INTERNAL_TEST_BUILD)."
    log_err "Export APPLE_SIGNING_IDENTITY or pass --dry-run to inspect the signing plan."
    exit 1
  fi
  require_cmd codesign
  require_cmd spctl
fi

# Determine notarization configuration upfront (fail closed on partial credentials).
NOTARY_MODE="disabled"
if [ "${SKIP_NOTARIZE}" -eq 0 ]; then
  if [ -n "${APPLE_NOTARY_PROFILE:-}" ]; then
    NOTARY_MODE="keychain-profile"
  elif [ -n "${APPLE_ID:-}" ] || [ -n "${APPLE_TEAM_ID:-}" ] || [ -n "${APPLE_APP_SPECIFIC_PASSWORD:-}" ]; then
    if [ -z "${APPLE_ID:-}" ] || [ -z "${APPLE_TEAM_ID:-}" ] || [ -z "${APPLE_APP_SPECIFIC_PASSWORD:-}" ]; then
      log_err "Partial Apple notarization credentials detected. Set all of APPLE_ID, APPLE_TEAM_ID, and APPLE_APP_SPECIFIC_PASSWORD (or use APPLE_NOTARY_PROFILE)."
      exit 1
    fi
    NOTARY_MODE="apple-id"
  fi
fi

if [ "${DRY_RUN}" -eq 0 ] && [ "${NOTARY_MODE}" != "disabled" ]; then
  require_cmd xcrun
  require_cmd ditto
fi

log_info "Mode:         $([ "${DRY_RUN}" -eq 1 ] && echo "DRY-RUN (no mutations)" || echo "LIVE SIGNING")"
log_info "App bundle:   ${APP_PATH}"
log_info "Entitlements: ${ENTITLEMENTS_PLIST} (plutil OK)"
log_info "Notarization: ${NOTARY_MODE}"

# ---------------------------------------------------------------------------
# Stage 1: Nested Mach-O binaries & nested frameworks inside python-sidecar/_internal
# ---------------------------------------------------------------------------
log_info "Stage 1/5: Discovering nested Mach-O binaries inside python-sidecar/_internal (deepest-first)..."

INTERNAL_DYLIB_COUNT=0
INTERNAL_SO_COUNT=0
INTERNAL_OTHER_MACHO_COUNT=0
INTERNAL_BUNDLE_COUNT=0
TOTAL_SIGNED_COUNT=0

INTERNAL_MACHOS="$(discover_macho_files "${SIDECAR_INTERNAL_DIR}")"
if [ -n "${INTERNAL_MACHOS}" ]; then
  while IFS= read -r target; do
    [ -n "${target}" ] || continue
    case "${target}" in
      *.dylib) INTERNAL_DYLIB_COUNT=$((INTERNAL_DYLIB_COUNT + 1)) ;;
      *.so) INTERNAL_SO_COUNT=$((INTERNAL_SO_COUNT + 1)) ;;
      *) INTERNAL_OTHER_MACHO_COUNT=$((INTERNAL_OTHER_MACHO_COUNT + 1)) ;;
    esac
    sign_target "${target}" "with-entitlements"
    TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
  done <<EOF
${INTERNAL_MACHOS}
EOF
fi

# Seal any nested .framework / .bundle / .app inside _internal (e.g., Python.framework).
INTERNAL_BUNDLES="$(
  find "${SIDECAR_INTERNAL_DIR}" -type d \( -name "*.framework" -o -name "*.bundle" -o -name "*.app" \) 2>/dev/null \
    | sort_deepest_first
)"
if [ -n "${INTERNAL_BUNDLES}" ]; then
  while IFS= read -r bundle; do
    [ -n "${bundle}" ] || continue
    INTERNAL_BUNDLE_COUNT=$((INTERNAL_BUNDLE_COUNT + 1))
    if [ "${DRY_RUN}" -eq 1 ]; then
      log_info "  [dry-run] _internal bundle: ${bundle#"${APP_PATH}/"}"
    fi
    sign_target "${bundle}" "with-entitlements"
    TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
  done <<EOF
${INTERNAL_BUNDLES}
EOF
fi

INTERNAL_TOTAL_MACHO=$((INTERNAL_DYLIB_COUNT + INTERNAL_SO_COUNT + INTERNAL_OTHER_MACHO_COUNT))
log_info "Stage 1 summary: ${INTERNAL_TOTAL_MACHO} Mach-O files (${INTERNAL_DYLIB_COUNT} .dylib, ${INTERNAL_SO_COUNT} .so, ${INTERNAL_OTHER_MACHO_COUNT} other Mach-O) + ${INTERNAL_BUNDLE_COUNT} nested bundle(s)"

if [ "${INTERNAL_DYLIB_COUNT}" -eq 0 ] && [ "${INTERNAL_SO_COUNT}" -eq 0 ]; then
  log_err "No .dylib or .so binaries found inside ${SIDECAR_INTERNAL_DIR}; refusing to proceed on incomplete sidecar."
  exit 1
fi

# ---------------------------------------------------------------------------
# Stage 2: Sidecar main executable + any extra resource Mach-O files
# ---------------------------------------------------------------------------
log_info "Stage 2/5: Signing python-sidecar/quantpilot-local-api main binary..."

EXTRA_RESOURCE_MACHO_COUNT=0
EXTRA_RESOURCE_MACHOS="$(
  find "${APP_PATH}/Contents/Resources" -path "${SIDECAR_DIR}" -prune -o -type f -exec file -h -- {} + 2>/dev/null \
    | LC_ALL=C awk '/: [[:space:]]*Mach-O/ && !/\(for architecture / { sub(/: [[:space:]]*Mach-O.*$/, ""); print }' \
    | sort_deepest_first
)"
if [ -n "${EXTRA_RESOURCE_MACHOS}" ]; then
  while IFS= read -r target; do
    [ -n "${target}" ] || continue
    EXTRA_RESOURCE_MACHO_COUNT=$((EXTRA_RESOURCE_MACHO_COUNT + 1))
    if [ "${DRY_RUN}" -eq 1 ]; then
      log_info "  [dry-run] extra resource Mach-O: ${target#"${APP_PATH}/"}"
    fi
    sign_target "${target}" "with-entitlements"
    TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
  done <<EOF
${EXTRA_RESOURCE_MACHOS}
EOF
fi

if ! file -h -- "${SIDECAR_MAIN_BIN}" | grep -q "Mach-O"; then
  log_err "Sidecar binary is not a Mach-O executable: ${SIDECAR_MAIN_BIN}"
  exit 1
fi
if [ "${DRY_RUN}" -eq 1 ]; then
  log_info "  [dry-run] sidecar main binary: ${SIDECAR_MAIN_BIN#"${APP_PATH}/"}"
fi
sign_target "${SIDECAR_MAIN_BIN}" "with-entitlements"
TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
log_info "Stage 2 summary: 1 sidecar executable + ${EXTRA_RESOURCE_MACHO_COUNT} extra resource Mach-O file(s)"

# ---------------------------------------------------------------------------
# Stage 3: Electron Frameworks & Helper Apps (strict bottom-up, never --deep)
# ---------------------------------------------------------------------------
log_info "Stage 3/5: Signing Electron Frameworks and Helper apps bottom-up..."

FW_INNER_MACHO_COUNT=0
FW_BUNDLE_COUNT=0
HELPER_INNER_MACHO_COUNT=0
HELPER_APP_COUNT=0

if [ -d "${FRAMEWORKS_DIR}" ]; then
  # 3a. Sign nested Mach-O binaries inside *.framework (Libraries/*.dylib, Helpers/*, Resources/ShipIt),
  #     skipping each framework's main versioned binary which is sealed when signing the .framework bundle.
  FRAMEWORK_BUNDLES="$(
    find "${FRAMEWORKS_DIR}" -type d -name "*.framework" 2>/dev/null \
      | sort_deepest_first
  )"
  if [ -n "${FRAMEWORK_BUNDLES}" ]; then
    while IFS= read -r fw; do
      [ -n "${fw}" ] || continue
      fw_name="$(basename "${fw}" .framework)"
      fw_machos="$(discover_macho_files "${fw}")"
      if [ -n "${fw_machos}" ]; then
        while IFS= read -r inner; do
          [ -n "${inner}" ] || continue
          inner_base="$(basename "${inner}")"
          inner_parent_parent="$(basename "$(dirname "$(dirname "${inner}")")")"
          # Primary framework Mach-O lives at <Name>.framework/Versions/<Ver>/<Name>
          if [ "${inner_base}" = "${fw_name}" ] && [ "${inner_parent_parent}" = "Versions" ]; then
            continue
          fi
          FW_INNER_MACHO_COUNT=$((FW_INNER_MACHO_COUNT + 1))
          if [ "${DRY_RUN}" -eq 1 ]; then
            log_info "  [dry-run] framework inner Mach-O: ${inner#"${APP_PATH}/"}"
          fi
          sign_target "${inner}" "with-entitlements"
          TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
        done <<EOF
${fw_machos}
EOF
      fi
      FW_BUNDLE_COUNT=$((FW_BUNDLE_COUNT + 1))
      if [ "${DRY_RUN}" -eq 1 ]; then
        log_info "  [dry-run] framework bundle:       ${fw#"${APP_PATH}/"}"
      fi
      sign_target "${fw}" "with-entitlements"
      TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
    done <<EOF
${FRAMEWORK_BUNDLES}
EOF
  fi

  # 3b. Sign nested Helper *.app bundles inside Contents/Frameworks (deepest-first).
  HELPER_APPS="$(
    find "${FRAMEWORKS_DIR}" -type d -name "*.app" 2>/dev/null \
      | sort_deepest_first
  )"
  if [ -n "${HELPER_APPS}" ]; then
    while IFS= read -r helper_app; do
      [ -n "${helper_app}" ] || continue
      helper_exec=""
      if [ -f "${helper_app}/Contents/Info.plist" ] && [ -x "/usr/libexec/PlistBuddy" ]; then
        helper_exec="$(/usr/libexec/PlistBuddy -c "Print :CFBundleExecutable" "${helper_app}/Contents/Info.plist" 2>/dev/null || true)"
      fi
      helper_machos="$(discover_macho_files "${helper_app}")"
      if [ -n "${helper_machos}" ]; then
        while IFS= read -r h_inner; do
          [ -n "${h_inner}" ] || continue
          if [ -n "${helper_exec}" ] && [ "${h_inner}" = "${helper_app}/Contents/MacOS/${helper_exec}" ]; then
            continue
          fi
          HELPER_INNER_MACHO_COUNT=$((HELPER_INNER_MACHO_COUNT + 1))
          if [ "${DRY_RUN}" -eq 1 ]; then
            log_info "  [dry-run] helper inner Mach-O:    ${h_inner#"${APP_PATH}/"}"
          fi
          sign_target "${h_inner}" "with-entitlements"
          TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
        done <<EOF
${helper_machos}
EOF
      fi
      HELPER_APP_COUNT=$((HELPER_APP_COUNT + 1))
      if [ "${DRY_RUN}" -eq 1 ]; then
        log_info "  [dry-run] helper app bundle:      ${helper_app#"${APP_PATH}/"}"
      fi
      sign_target "${helper_app}" "with-entitlements"
      TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
    done <<EOF
${HELPER_APPS}
EOF
  fi
fi

log_info "Stage 3 summary: ${FW_INNER_MACHO_COUNT} framework nested Mach-O + ${FW_BUNDLE_COUNT} .framework bundle(s) + ${HELPER_INNER_MACHO_COUNT} helper nested Mach-O + ${HELPER_APP_COUNT} Helper .app bundle(s)"

# ---------------------------------------------------------------------------
# Stage 4: Outer QuantPilot AI.app bundle
# ---------------------------------------------------------------------------
log_info "Stage 4/5: Signing outer .app bundle..."

MAIN_BUNDLE_EXEC=""
if [ -x "/usr/libexec/PlistBuddy" ]; then
  MAIN_BUNDLE_EXEC="$(/usr/libexec/PlistBuddy -c "Print :CFBundleExecutable" "${INFO_PLIST}" 2>/dev/null || true)"
fi

AUX_MACOS_COUNT=0
MACOS_MACHOS="$(discover_macho_files "${MACOS_DIR}")"
if [ -n "${MACOS_MACHOS}" ]; then
  while IFS= read -r macos_bin; do
    [ -n "${macos_bin}" ] || continue
    if [ -n "${MAIN_BUNDLE_EXEC}" ] && [ "${macos_bin}" = "${MACOS_DIR}/${MAIN_BUNDLE_EXEC}" ]; then
      continue
    fi
    AUX_MACOS_COUNT=$((AUX_MACOS_COUNT + 1))
    if [ "${DRY_RUN}" -eq 1 ]; then
      log_info "  [dry-run] aux Contents/MacOS bin: ${macos_bin#"${APP_PATH}/"}"
    fi
    sign_target "${macos_bin}" "with-entitlements"
    TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))
  done <<EOF
${MACOS_MACHOS}
EOF
fi

if [ "${DRY_RUN}" -eq 1 ]; then
  log_info "  [dry-run] outer app bundle:       $(basename "${APP_PATH}") (executable: ${MAIN_BUNDLE_EXEC:-unknown})"
fi
sign_target "${APP_PATH}" "with-entitlements"
TOTAL_SIGNED_COUNT=$((TOTAL_SIGNED_COUNT + 1))

# Total distinct Mach-O inventory across entire .app for dry-run audit clarity.
ALL_APP_MACHO_COUNT="$(discover_macho_files "${APP_PATH}" | grep -c . || true)"
log_info "Stage 4 summary: outer bundle queued/signed (+${AUX_MACOS_COUNT} aux Contents/MacOS Mach-O); total codesign invocations=${TOTAL_SIGNED_COUNT}; total Mach-O files in .app=${ALL_APP_MACHO_COUNT}"

# ---------------------------------------------------------------------------
# Stage 5: Strict Signature & Gatekeeper Verification
# ---------------------------------------------------------------------------
if [ "${DRY_RUN}" -eq 1 ]; then
  log_info "Stage 5/5: [dry-run] Would run:"
  log_info "  codesign --verify --deep --strict --verbose=2 \"${APP_PATH}\""
  log_info "  spctl --assess --type execute --verbose=4 \"${APP_PATH}\""
  if [ "${NOTARY_MODE}" != "disabled" ]; then
    log_info "  xcrun notarytool submit <temp-zip> --wait (${NOTARY_MODE}) && xcrun stapler staple \"${APP_PATH}\""
  else
    log_info "  (optional notarization skipped: APPLE_NOTARY_PROFILE / APPLE_ID env vars not set)"
  fi
  log_info "DRY-RUN PASSED cleanly."
  exit 0
fi

log_info "Stage 5/5: Verifying code signature & Gatekeeper assessment..."
codesign --verify --deep --strict --verbose=2 "${APP_PATH}"
spctl --assess --type execute --verbose=4 "${APP_PATH}"
log_info "Verification PASSED (codesign --verify --deep --strict + spctl --assess)."

# ---------------------------------------------------------------------------
# Stage 6 (Optional): Apple Notarization & Stapling
# ---------------------------------------------------------------------------
if [ "${NOTARY_MODE}" = "disabled" ]; then
  log_info "Notarization skipped (APPLE_NOTARY_PROFILE / APPLE_ID credentials not configured or --skip-notarize passed)."
  exit 0
fi

TMP_WORK_DIR="$(mktemp -d -t quantpilot-notary-XXXXXX)"
NOTARY_ZIP="${TMP_WORK_DIR}/$(basename "${APP_PATH}").zip"

log_info "Creating notarization archive via ditto..."
ditto -c -k --keepParent "${APP_PATH}" "${NOTARY_ZIP}"

log_info "Submitting archive to Apple notary service (${NOTARY_MODE})..."
if [ "${NOTARY_MODE}" = "keychain-profile" ]; then
  xcrun notarytool submit "${NOTARY_ZIP}" \
    --keychain-profile "${APPLE_NOTARY_PROFILE}" \
    --wait
else
  xcrun notarytool submit "${NOTARY_ZIP}" \
    --apple-id "${APPLE_ID}" \
    --team-id "${APPLE_TEAM_ID}" \
    --password "${APPLE_APP_SPECIFIC_PASSWORD}" \
    --wait
fi

log_info "Stapling notarization ticket to ${APP_PATH}..."
xcrun stapler staple "${APP_PATH}"
xcrun stapler validate "${APP_PATH}"

log_info "Bottom-Up signing, verification, notarization, and stapling COMPLETED."
