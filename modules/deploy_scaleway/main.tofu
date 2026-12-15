locals {
  use_github_ssh    = trimspace(var.github_ssh_private_key) != ""
  github_repo_url   = local.use_github_ssh ? "git@github.com:${var.github_owner}/${var.github_repo}.git" : "https://github.com/${var.github_owner}/${var.github_repo}.git"
  github_https_auth = var.github_token == "" ? "" : base64encode("x-access-token:${var.github_token}")
  github_auth       = local.use_github_ssh ? var.github_ssh_private_key : local.github_https_auth
}

locals {
  git_clone_cmd_https = <<-EOC
    if [ -z "$DF12_GITHUB_AUTH" ]; then
      echo "github_token must be provided when github_ssh_private_key is empty" >&2
      exit 1
    fi
    cat >"$DIR/git.cfg" <<EOF
    [http]
        extraheader = AUTHORIZATION: Basic $DF12_GITHUB_AUTH
    EOF
    export GIT_TERMINAL_PROMPT=0
    git -c include.path="$DIR/git.cfg" \
        clone --quiet --depth 1 --branch "${var.github_branch}" "${local.github_repo_url}" "$REPO_DIR" >/dev/null
  EOC

  git_clone_cmd_ssh = <<-EOC
    if [ -z "$DF12_GITHUB_AUTH" ]; then
      echo "github_ssh_private_key must be provided when github_token is empty" >&2
      exit 1
    fi
    command -v ssh >/dev/null 2>&1 || { echo "ssh not found on PATH" >&2; exit 1; }
    if [ -z "${var.github_known_hosts}" ]; then
      command -v ssh-keyscan >/dev/null 2>&1 || { echo "ssh-keyscan not found on PATH" >&2; exit 1; }
      ssh-keyscan github.com >"$DIR/known_hosts" 2>/dev/null
    else
      cat >"$DIR/known_hosts" <<'EOF'
    ${var.github_known_hosts}
    EOF
    fi
    printf '%s\n' "$DF12_GITHUB_AUTH" >"$DIR/github_key"
    chmod 600 "$DIR/github_key"
    cat >"$DIR/ssh_config" <<EOF
    Host github.com
      HostName github.com
      IdentityFile "$DIR/github_key"
      StrictHostKeyChecking yes
      UserKnownHostsFile "$DIR/known_hosts"
    EOF
    export GIT_TERMINAL_PROMPT=0
    GIT_SSH_COMMAND="ssh -F \"$DIR/ssh_config\"" \
        git clone --quiet --depth 1 --branch "${var.github_branch}" "${local.github_repo_url}" "$REPO_DIR" >/dev/null
  EOC

  git_clone_cmd = local.use_github_ssh ? local.git_clone_cmd_ssh : local.git_clone_cmd_https
}

data "external" "git_sync" {
  program = ["bash", "-c", <<EOT
    set -euo pipefail
    command -v bash >/dev/null 2>&1 || { echo "bash not found on PATH" >&2; exit 1; }
    command -v git >/dev/null 2>&1 || { echo "git not found on PATH" >&2; exit 1; }
    DIR=$(mktemp -d)
    REPO_DIR="$DIR/repo"
    trap 'rm -rf "$DIR"' EXIT
    DF12_GITHUB_AUTH=$(cat <<'AUTH'
${local.github_auth}
AUTH
    )
    ${local.git_clone_cmd}
    cd "$REPO_DIR"
    echo "{\"commit\":\"$(git rev-parse HEAD)\"}"
  EOT
  ]
}

resource "null_resource" "deploy" {
  triggers = {
    commit = data.external.git_sync.result.commit
  }

  # OpenTofu redacts every line from the credential-bearing provisioner.
  # Keep the public status message separate and independent of its inputs.
  provisioner "local-exec" {
    quiet   = true
    command = "echo 'Building the site, syncing to Scaleway and purging the Cloudflare cache. Detailed output is hidden to protect credentials.'"
  }

  provisioner "local-exec" {
    interpreter = ["bash", "-c"]
    command     = <<EOT
      set -euo pipefail
      command -v aws >/dev/null 2>&1 || { echo "aws CLI not found on PATH" >&2; exit 1; }
      command -v git >/dev/null 2>&1 || { echo "git not found on PATH" >&2; exit 1; }
      command -v curl >/dev/null 2>&1 || { echo "curl not found on PATH" >&2; exit 1; }
      command -v bun >/dev/null 2>&1 || { echo "bun not found on PATH" >&2; exit 1; }
      DIR=$(mktemp -d)
      REPO_DIR="$DIR/repo"
      trap 'rm -rf "$DIR"' EXIT
      # Keep auth out of the command OpenTofu prints on failure and out of
      # the environment inherited by the build.
      export -n DF12_GITHUB_AUTH
      ${local.git_clone_cmd}
      unset DF12_GITHUB_AUTH
      git -C "$REPO_DIR" checkout -q "${data.external.git_sync.result.commit}"
      # OpenTofu may replay raw output in failure diagnostics.
      run_bun() {
        local stage="$1" status
        shift
        bun "$@" >/dev/null 2>&1 || {
          status=$?
          echo "$stage failed (exit $status)" >&2
          return "$status"
        }
      }
      run_bun "Dependency installation" install --cwd "$REPO_DIR"
      run_bun "Site build" run --cwd "$REPO_DIR" build
      test -d "$REPO_DIR/${var.site_path}" || { echo "Site path '$REPO_DIR/${var.site_path}' not found" >&2; exit 1; }
      test -f "$REPO_DIR/${var.site_path}/index.html" || { echo "Expected index.html at '$REPO_DIR/${var.site_path}/index.html'" >&2; exit 1; }
      test -d "$REPO_DIR/${var.site_path}/assets" || { echo "Expected assets directory at '$REPO_DIR/${var.site_path}/assets'" >&2; exit 1; }
      test -d "$REPO_DIR/${var.site_path}/images" || { echo "Expected images directory at '$REPO_DIR/${var.site_path}/images'" >&2; exit 1; }
      if ! env | grep -q '^MIN_SITE_FILES='; then
        MIN_SITE_FILES=10
      fi
      FILE_COUNT="$(find "$REPO_DIR/${var.site_path}" -type f ! -name '.DS_Store' ! -name '.*' 2>/dev/null | wc -l || echo 0)"
      if [ "$FILE_COUNT" -lt "$MIN_SITE_FILES" ]; then
        echo "Refusing to sync: only $FILE_COUNT files under '$REPO_DIR/${var.site_path}' (minimum $MIN_SITE_FILES required)" >&2
        exit 1
      fi
      S3_DELETE_FLAG="--delete"
      if env | grep -q '^DRY_RUN='; then
        if [ "$DRY_RUN" != "0" ]; then
          echo "DRY_RUN enabled; running S3 sync without --delete"
          S3_DELETE_FLAG=""
        fi
      fi
      sync_to_s3() {
        local cache_control="$1"
        shift
        local cmd=(aws --endpoint-url "$AWS_S3_ENDPOINT" s3 sync "$REPO_DIR/${var.site_path}/" "s3://${var.bucket_name}")
        if [ -n "$S3_DELETE_FLAG" ]; then
          cmd+=("$S3_DELETE_FLAG")
        fi
        if [ "$#" -gt 0 ]; then
          local args=("$@")
          cmd+=("$${args[@]}")
        fi
        cmd+=(--only-show-errors --cache-control "$cache_control" --acl public-read)
        "$${cmd[@]}"
      }
      sync_to_s3 "public, max-age=31536000, immutable" \
        --exclude ".DS_Store" \
        --exclude "*.html" \
        --exclude "assets/site.css"
      sync_to_s3 "public, max-age=0, must-revalidate" \
        --exclude ".DS_Store" \
        --exclude "*" \
        --include "index.html" \
        --include "*.html" \
        --include "assets/site.css"
      CF_RESP_FILE="$DIR/cf_purge_response.json"
      CF_HEADER_FILE="$DIR/cf_purge_headers.txt"
      curl -sS -o "$CF_RESP_FILE" -D "$CF_HEADER_FILE" \
        -X POST "https://api.cloudflare.com/client/v4/zones/${var.cloudflare_zone_id}/purge_cache" \
        -H "Authorization: Bearer $CF_API_TOKEN" \
        -H "Content-Type: application/json" \
        --data '{"purge_everything":true}'
      CF_STATUS="$(awk 'NR==1 {print $2}' "$CF_HEADER_FILE")"
      if [ -z "$CF_API_TOKEN" ]; then
        echo "CF_API_TOKEN not set; skipping Cloudflare purge"
      else
        command -v python3 >/dev/null 2>&1 || { echo "python3 not found; cannot validate Cloudflare response" >&2; exit 1; }
        python3 - "$CF_RESP_FILE" "$CF_STATUS" <<'PY'
import json
import sys
from typing import Any

response_path, status_text = sys.argv[1], sys.argv[2]

try:
    status_code = int(status_text)
except ValueError:
    print(f"Invalid HTTP status from curl: {status_text!r}", file=sys.stderr)
    sys.exit(1)

try:
    with open(response_path, encoding="utf-8") as handle:
        payload: dict[str, Any] = json.load(handle)
except Exception as exc:  # pragma: no cover - diagnostic path
    print(f"Failed to parse Cloudflare response JSON: {exc!r}", file=sys.stderr)
    sys.exit(1)

success = payload.get("success")
errors = payload.get("errors") or []

if status_code != 200 or not success or errors:
    print(
        f"Cloudflare purge failed with status {status_code}: {payload!r}",
        file=sys.stderr,
    )
    sys.exit(0)
PY
      fi
    EOT
    working_dir = path.module
    environment = {
      DF12_GITHUB_AUTH      = local.github_auth
      AWS_ACCESS_KEY_ID     = var.scaleway_access_key
      AWS_SECRET_ACCESS_KEY = var.scaleway_secret_key
      AWS_DEFAULT_REGION    = var.bucket_region
      AWS_S3_ENDPOINT       = "https://s3.${var.bucket_region}.scw.cloud"
      CF_API_TOKEN          = var.cloudflare_api_token
    }
  }
}
