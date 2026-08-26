#!/usr/bin/env bash
#
# Deploy the worker tier, and print the wiring it produces.
#
# Six `beam deploy` invocations, in a fixed order, from the repository root —
# and then the one `fly secrets set` line that tells the control plane where
# they are. The order is not cosmetic: the cpu deployments carry the surfaces a
# user meets first (validation on every upload, compress), so if the run dies
# halfway the half that landed is the half that matters most.
#
#   deploy/beam/deploy.sh                 deploy all six
#   deploy/beam/deploy.sh cpu whisper     deploy two, by `target`
#   deploy/beam/deploy.sh --print         print the plan and exit, no network
#
# What this does NOT do: create secrets, create volumes, upload weights, or set
# anything on Fly. It checks the secrets exist and refuses to run without them,
# it prints the command that wires the URLs, and it leaves both to a person.
# See README.md in this directory.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

# The cwd is load-bearing rather than a convenience. Beam serialises an
# `on_start=` hook as `<module>:<function name>`, where the module half is
# `os.path.relpath(module.__file__, start=os.getcwd())` — so a deploy run from
# `deploy/beam` records a module path that does not resolve inside the
# container, and every gated pool crash-loops before claiming a task. The
# failure appears at the first cold start, not at deploy time, which is why this
# is enforced here rather than documented.
cd "$ROOT"
test -f engine/beam_app.py || {
  echo "deploy.sh: engine/beam_app.py is not where it should be; is $ROOT the repository root?" >&2
  exit 1
}

print_only=false
wanted=()
for argument in "$@"; do
  case "$argument" in
    --print) print_only=true ;;
    -h|--help) sed -n '3,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "deploy.sh: unknown option $argument" >&2; exit 2 ;;
    *) wanted+=("$argument") ;;
  esac
done

# The manifest is Python, so it is read by Python. `plan` emits one
# tab-separated line per deployment to keep the shell out of the parsing
# business — a name with a space in it would be a bug in the manifest, and the
# test would have caught it before this ran.
plan() {
  python3 - "$@" <<'PYTHON'
import sys
sys.path.insert(0, "deploy/beam")
from deployments import DEPLOYMENTS, MODULE

wanted = set(sys.argv[1:])
known = {entry["target"] for entry in DEPLOYMENTS}
unknown = wanted - known
if unknown:
    sys.exit(f"deploy.sh: no deployment has target {', '.join(sorted(unknown))}; "
             f"known targets are {', '.join(sorted(known))}")

for entry in DEPLOYMENTS:
    if wanted and entry["target"] not in wanted:
        continue
    print("\t".join([MODULE, entry["handler"], entry["name"], entry["target"],
                     entry["url_env"], entry["does"]]))
PYTHON
}

secrets_expected() {
  python3 -c 'import sys; sys.path.insert(0, "deploy/beam"); import deployments; print("\n".join(deployments.WORKSPACE_SECRETS))'
}

# `beam deploy --json` answers with an object carrying deployment_id,
# deployment_name, invoke_url, version, warning and rollout_action. It is read
# out of the whole saved output rather than parsed as a stream, because the
# command also prints build logs and this should not depend on where they stop.
#
# A file rather than stdin or an argument: stdin belongs to the heredoc that
# carries this script, and an image build's logs are too big to be sure of
# fitting in an argument list.
invoke_url_from() {
  python3 - "$1" <<'PYTHON'
import json
import re
import sys

stream = open(sys.argv[1], encoding="utf-8", errors="replace").read()
found = None
for match in re.finditer(r"\{", stream):
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(stream[match.start():])
    except ValueError:
        continue
    if isinstance(value, dict) and value.get("invoke_url"):
        found = value
if found is None:
    sys.exit("deploy.sh: the deploy printed no invoke_url; read the output above")

url = found["invoke_url"].rstrip("/")
# The versioned URL pins the version it was deployed as; the same URL without
# the `-vN` label always resolves to the latest version of that deployment.
# The control plane must hold the second one, or the next deploy lands and
# every job keeps going to the build before it — which looks like the deploy
# having silently done nothing.
url = re.sub(r"^(https://[^/]*?)-v\d+(\.app\.beam\.cloud)", r"\1\2", url)
print(url)
if found.get("warning"):
    print(f"warning: {found['warning']}", file=sys.stderr)
PYTHON
}

# A read loop rather than `mapfile`, which is bash 4 and macOS ships 3.2.
rows=()
while IFS= read -r line; do
  rows+=("$line")
done < <(plan "${wanted[@]+"${wanted[@]}"}")
test "${#rows[@]}" -gt 0 || { echo "deploy.sh: nothing to deploy" >&2; exit 1; }

echo "From $ROOT, ${#rows[@]} deployment(s):"
for row in "${rows[@]}"; do
  IFS=$'\t' read -r module handler name target url_env does <<<"$row"
  printf '  %-28s %s:%s\n      %s\n      URL goes to %s\n' "$name" "$module" "$handler" "$does" "$url_env"
done

if $print_only; then
  exit 0
fi

command -v beam >/dev/null 2>&1 || {
  echo "deploy.sh: no 'beam' on PATH. pip install beam-client, then: beam config create default --token \$BEAM_TOKEN" >&2
  exit 1
}

# Checked before the first image is built, not after the sixth. A queue whose
# secrets are missing deploys perfectly and then fails every task on its first
# line — `get_r2_settings()` raising on the R2 four, a bare KeyError on the
# HIDEVIDEO_ three — and the cost of finding that out at the end is six image
# builds.
echo
echo "Checking the workspace secrets..."
if ! existing="$(beam secret list 2>&1)"; then
  # Distinguished from "a secret is missing" on purpose: an unauthenticated CLI
  # would otherwise report all seven as absent and send someone off to create
  # secrets that already exist.
  echo "deploy.sh: could not list secrets — is the CLI configured for this workspace?" >&2
  echo "$existing" >&2
  exit 1
fi
missing=()
while read -r secret; do
  test -n "$secret" || continue
  # -w rather than a substring test: R2_BUCKET must not be satisfied by an
  # R2_BUCKET_REGION that happens to exist, which is the false pass this check
  # exists to prevent.
  printf '%s\n' "$existing" | grep -qw -- "$secret" || missing+=("$secret")
done < <(secrets_expected)
if test "${#missing[@]}" -gt 0; then
  echo "deploy.sh: these secrets do not exist in this workspace:" >&2
  printf '  beam secret create %s <value>\n' "${missing[@]}" >&2
  echo "See deploy/beam/README.md for what each one is." >&2
  exit 1
fi
echo "  all present"

# The deploy output is kept only for as long as this run needs it: it is read
# back for the invoke URL, and it is the thing to look at when a deploy fails.
logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT

declare -a wiring=()
for row in "${rows[@]}"; do
  IFS=$'\t' read -r module handler name target url_env does <<<"$row"
  echo
  echo "=== $name  ($module:$handler)"
  # `--name` as well as the decorator's `name=`: the flag is what actually names
  # the deployment, and the manifest is what the test pins. Belt and braces on
  # the one value that is baked into the URL the control plane holds.
  log="$logs/$name.log"
  beam deploy "$module:$handler" --name "$name" --json 2>&1 | tee "$log"
  url="$(invoke_url_from "$log")"
  echo "    $url_env=$url"
  wiring+=("$url_env=$url")
done

echo
echo 'Now wire the control plane. One command, not six: every `fly secrets set`'
echo 'restarts the machine, and there is no reason to do that six times.'
echo
printf '  fly secrets set --app hidevideo-api \\\n'
printf '    %s \\\n' "${wiring[@]}"
printf '    HIDEVIDEO_BEAM_TOKEN=<the workspace token>\n'
echo
echo 'Then read the boot line that says which targets it can reach. There is no'
echo 'health field for this — an unreachable pool is a job that stays pending,'
echo 'not an unready app:'
echo
echo '  fly logs --app hidevideo-api | grep "dispatching to the task queue"'
