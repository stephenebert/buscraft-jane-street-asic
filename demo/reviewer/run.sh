#!/usr/bin/env bash
# Reproduce the committed reviewer package; never mount the live checkout.
set -euo pipefail

fresh_runtime=0
hardware_profile=legacy-v1
output_arg=
while [[ $# -gt 0 ]]; do
    case "$1" in
        --hardware-profile)
            [[ $# -ge 2 && ( "$2" == legacy-v1 || "$2" == flex-v2 || "$2" == flex-v3 ) ]] || { printf 'Choose legacy-v1, flex-v2 or flex-v3.\n' >&2; exit 2; }
            hardware_profile=$2; shift 2 ;;
        --fresh-runtime) fresh_runtime=1; shift ;;
        --output)
            [[ $# -ge 2 && -n "$2" && -z "$output_arg" ]] || { printf 'Supply one fresh output directory.\n' >&2; exit 2; }
            output_arg=$2; shift 2 ;;
        *) printf 'Usage: %s [--hardware-profile legacy-v1|flex-v2|flex-v3] [--fresh-runtime] [--output FRESH_DIRECTORY]\n' "$0" >&2; exit 2 ;;
    esac
done

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo_dir=$(CDPATH= cd -- "$script_dir/../.." && pwd -P)
# Ignore personal Git hooks, filters and remote configuration during cloning.
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_NO_REPLACE_OBJECTS=1
revision=$(git -C "$repo_dir" rev-parse --verify HEAD)

for path in demo/reviewer/run.sh demo/reviewer/run.py demo/reviewer/Dockerfile \
    demo/reviewer/runtime-manifest.json demo/reviewer/install-runtime.py \
    demo/reviewer/vvp-base-python.sh demo/mcp23017-effect/build_page.py \
    tools/check_mcp23017_effect.py tools/audit_mcp23017_effect.py \
    experiments/mcp23017_debugfs_source.py experiments/mcp23017_debugfs_shim.c \
    experiments/mcp23017_effect_firmware.py experiments/mcp23017_effect_model.py \
    test/test_mcp23017_effect_integration.py \
    experiments/mcp23017_autonomous/run.py experiments/mcp23017_autonomous/audit.py \
    experiments/mcp23017_autonomous/viewer.py experiments/mcp23017_autonomous/plan.json \
    experiments/mcp23017_autonomous/native.py experiments/mcp23017_autonomous/shim.c \
    experiments/mcp23017_autonomous/program.py experiments/mcp23017_autonomous/bench.py \
    experiments/mcp23017_autonomous/peer.py experiments/mcp23017_autonomous/tb.v \
    experiments/robust_trigger/reviewer.py experiments/robust_trigger/reviewer_audit.py \
    experiments/robust_trigger/viewer.py experiments/robust_trigger/program.py \
    experiments/robust_trigger/native_bench.py experiments/robust_trigger/native_gate.py \
    experiments/robust_trigger/native_audit.py experiments/robust_trigger/audit.py \
    experiments/robust_trigger/run.py experiments/robust_trigger/stimulus.py \
    experiments/robust_trigger/plan.json experiments/robust_trigger/LICENSE.GPL-2.0 \
    experiments/transaction_lifetime/program.py experiments/transaction_lifetime/repair-plan.json \
    experiments/transaction_lifetime/reviewer.py experiments/transaction_lifetime/reviewer_audit.py \
    experiments/transaction_lifetime/viewer.py experiments/witness_reduction/reviewer.py \
    experiments/witness_reduction/reviewer_audit.py experiments/witness_reduction/viewer.py \
    experiments/witness_reduction/plan.json experiments/witness_reduction/grammar.py \
    experiments/witness_reduction/reduce.py experiments/witness_reduction/replay.py \
    experiments/witness_reduction/audit.py \
    experiments/recipe_preflight/reviewer.py experiments/recipe_preflight/reviewer_audit.py \
    experiments/recipe_preflight/viewer.py experiments/repair_routed/run.py \
    experiments/repair_routed/audit.py experiments/repair_routed/physical_inputs/manifest.json \
    demo/judge_walkthrough/build_page.py; do
    if ! git -C "$repo_dir" cat-file -e "$revision:$path" 2>/dev/null; then
        printf 'Commit the reviewer package first; HEAD lacks %s.\n' "$path" >&2
        exit 2
    fi
done
if ! git -C "$repo_dir" cat-file -e 'c8b3645^{commit}' 2>/dev/null ||
   ! git -C "$repo_dir" merge-base --is-ancestor c8b3645 "$revision"; then
    printf 'The committed history must include UART declaration c8b3645. Use a complete local checkout.\n' >&2
    exit 2
fi
if ! git -C "$repo_dir" cat-file -e '4c62b91^{commit}' 2>/dev/null ||
   ! git -C "$repo_dir" merge-base --is-ancestor 4c62b91 "$revision"; then
    printf 'The committed history must include EEPROM declaration 4c62b91. Use a complete local checkout.\n' >&2
    exit 2
fi

# Unrelated work may remain in the checkout. Relevant tracked changes must be
# committed so the command cannot silently demonstrate an older implementation.
inputs=(experiments/pin_routing tools/check_routing_submission.py tools/check_routing_evidence.py results/pin_routing_qualification results/pin_routing_physical.json src/flex_core.v src/flex_loader.v src/flex_top.v src/config.json info.yaml tools/check_flex_submission.py experiments/flexibility tools/hardware_profile.py tools/check_flex_timing_migration.py test/flex_timing_pins.py test/flex_timing_tb.v test/test_flex_timing_isa.py experiments/recipe_preflight experiments/repair_routed demo/judge_walkthrough
    README.md NOTICE docs/judges-brief.md docs/archive/reviews/final-release-review.md docs/reviewer-walkthrough.md
    tools/package_final_release.py test/test_package_final_release.py
    experiments/transaction_lifetime experiments/witness_reduction experiments/robust_trigger experiments/mcp23017_autonomous demo/reviewer demo/capability/run.py demo/uart-ft232r/run.py demo/eeprom-breakpoint
    demo/mcp23017-effect experiments/mcp23017_debugfs_source.py experiments/mcp23017_debugfs_shim.c
    experiments/mcp23017_effect_firmware.py experiments/mcp23017_effect_model.py experiments/mcp23x17_source.py
    test/test_mcp23017_effect_integration.py test/test_mcp23017_effect_viewer.py
    test/test_mcp23017_effect_model.py test/test_mcp23017_debugfs_source.py
    tools/check_mcp23017_effect.py tools/audit_mcp23017_effect.py
    experiments/eeprom_breakpoint.py experiments/at24_driver_source.py experiments/at24_driver_shim.c
    test/test_eeprom_breakpoint.py tools/check_eeprom_breakpoint.py
    tools/audit_eeprom_driver_source.py tools/audit_eeprom_breakpoint_traces.py
    test/test_programmable_output.py test/tb.v test/requirements.txt tools/uart_program.py
    docs/archive/peripherals/eeprom-breakpoint-plan.md test/test_at24_driver_source.py test/test_reviewer_runner.py
    'experiments/spi_g6_*' experiments/rtl/spi_g6_tb.v
    experiments/spi_capability_proof.py experiments/spi_capability_gate.py
    experiments/firmware_capability_gate.py 'experiments/uart_ft232r_*'
    experiments/rtl/uart_ft232r_tb.v src/project.v src/programmable_output.v
    tools/program_timing.py tools/spi_timing_contract.py tools/protocol_program.py
    docs/spi-g6-capability-plan.md docs/spi-capability-review.md docs/uart-ft232r-plan.md
    test/test_capability_runner.py test/test_uart_ft232r_runner.py)
if ! git -C "$repo_dir" diff --quiet HEAD -- "${inputs[@]}"; then
    printf 'Commit or preserve elsewhere the tracked reviewer-input changes before running:\n' >&2
    git -C "$repo_dir" diff --name-only HEAD -- "${inputs[@]}" >&2
    exit 2
fi
if [[ -n $(git -C "$repo_dir" status --porcelain --untracked-files=normal) ]]; then
    printf 'Notice: uncommitted and untracked work is omitted; only committed HEAD is tested.\n'
fi
printf 'Committed source revision: %s\n' "$revision"

command -v docker >/dev/null 2>&1 || { printf 'Docker is required.\n' >&2; exit 2; }
docker_context=$(docker context show)
docker_endpoint=$(docker context inspect "$docker_context" --format '{{.Endpoints.docker.Host}}')
case "$docker_endpoint" in
    unix://*) ;;
    *) printf 'A local Unix-socket Docker context is required; remote Docker/SSH is not used.\n' >&2; exit 2 ;;
esac
docker_cli=(docker --context "$docker_context")
"${docker_cli[@]}" info >/dev/null

if [[ -n "$output_arg" ]]; then
    # mkdir is also the atomic existing-directory refusal.
    mkdir -- "$output_arg"
    output=$(CDPATH= cd -- "$output_arg" && pwd -P)
else
    mkdir -p -- "$repo_dir/build"
    output=$(mktemp -d "$repo_dir/build/reviewer-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
fi
printf 'Fresh evidence directory: %s\n' "$output"
container_name="protocol-reviewer-$(date -u +%Y%m%d%H%M%S)-$$"
container_created=0
active_pid=
tee_pid=
interrupted=0
fifo="$output/.console-pipe"

cleanup() {
    local code=$?
    trap - EXIT INT TERM HUP
    if [[ $container_created -eq 1 ]]; then
        "${docker_cli[@]}" stop --time 10 "$container_name" >>"$output/lifecycle.log" 2>&1 || true
        "${docker_cli[@]}" inspect "$container_name" >"$output/container-final.json" 2>>"$output/lifecycle.log" || true
        "${docker_cli[@]}" rm --force "$container_name" >>"$output/lifecycle.log" 2>&1 || true
    fi
    if [[ -n $active_pid ]]; then
        kill -TERM "$active_pid" 2>/dev/null || true
        wait "$active_pid" 2>/dev/null || true
    fi
    if [[ -n $tee_pid ]]; then
        kill -TERM "$tee_pid" 2>/dev/null || true
        wait "$tee_pid" 2>/dev/null || true
    fi
    rm -f -- "$fifo"
    local status=error
    if [[ $code -eq 0 ]]; then status=complete; fi
    if [[ $interrupted -eq 1 ]]; then status=interrupted; fi
    printf 'status=%s\nexit_code=%s\nsource_revision=%s\n' "$status" "$code" "$revision" >"$output/host-status.txt"
    if [[ $code -ne 0 ]]; then
        printf '\nReviewer run stopped (%s); logs and partial evidence remain in %s\n' "$status" "$output" >&2
    fi
    exit "$code"
}
trap cleanup EXIT
trap 'interrupted=1; exit 130' INT
trap 'interrupted=1; exit 143' TERM
trap 'interrupted=1; exit 129' HUP

# Separate Docker and tee PIDs keep exit status and interruption handling clear.
run_logged() {
    local log=$1 code=0 tee_code=0
    shift
    mkfifo -- "$fifo"
    tee "$log" <"$fifo" &
    tee_pid=$!
    "$@" >"$fifo" 2>&1 &
    active_pid=$!
    wait "$active_pid" || code=$?
    active_pid=
    wait "$tee_pid" || tee_code=$?
    tee_pid=
    rm -- "$fifo"
    if [[ $code -eq 0 ]]; then code=$tee_code; fi
    return "$code"
}

printf '%s\n' "$revision" >"$output/source-revision.txt"
printf 'context=%s\nendpoint=%s\nplatform=linux/arm64\nfresh_runtime=%s\n' "$docker_context" "$docker_endpoint" "$fresh_runtime" >"$output/host-runtime.txt"
"${docker_cli[@]}" version >"$output/docker-version.txt"
run_logged "$output/clone.log" git -c core.hooksPath=/dev/null -c protocol.allow=never \
    -c protocol.file.allow=always clone --local --no-hardlinks --no-checkout -- "$repo_dir" "$output/source"
git -C "$output/source" config core.hooksPath /dev/null
git -C "$output/source" remote remove origin
run_logged "$output/checkout.log" git -C "$output/source" checkout --detach "$revision"
git -C "$output/source" cat-file -e 'c8b3645^{commit}'
git -C "$output/source" ls-tree -r "$revision" >"$output/source-tree.txt"
# Docker needs the child mountpoint before it makes the source bind read-only.
# This empty, ignored directory is covered by a fresh tmpfs during execution.
mkdir -- "$output/source/build"

image_name="protocol-emulator-reviewer:${revision:0:12}-arm64"
printf '\nBuilding pinned runtime; log: %s/build.log\n' "$output"
build_command=("${docker_cli[@]}" build)
if [[ $fresh_runtime -eq 1 ]]; then build_command+=(--no-cache --pull); fi
run_logged "$output/build.log" "${build_command[@]}" --platform linux/arm64 --progress plain \
    --file "$output/source/demo/reviewer/Dockerfile" --tag "$image_name" "$output/source/demo/reviewer"
image_ids=$("${docker_cli[@]}" image ls --no-trunc --filter "reference=$image_name" --format '{{.ID}}' | sort -u)
if [[ ! $image_ids =~ ^sha256:[0-9a-f]{64}$ ]]; then
    printf 'Built image must resolve to exactly one immutable local ID.\n' >&2
    exit 2
fi
image_id=$image_ids
"${docker_cli[@]}" image inspect "$image_id" >"$output/container-image.json"
printf '%s\n' "$image_id" >"$output/container-image-id.txt"

# Mark the attempt before create so an interrupt immediately after creation
# still removes the uniquely named container.
container_created=1
"${docker_cli[@]}" create --name "$container_name" --platform linux/arm64 --init \
    --user "$(id -u):$(id -g)" --network none --read-only \
    --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
    --tmpfs /work/build:rw,nosuid,nodev,size=2g,mode=1777 \
    --mount "type=bind,source=$output/source,target=/work,readonly" \
    --mount "type=bind,source=$output,target=/work/build/reviewer-output" \
    --mount "type=bind,source=$output/source,target=/work/build/reviewer-output/source,readonly" \
    --workdir /work --env "REVIEWER_HARDWARE_PROFILE=$hardware_profile" --env PYTHONDONTWRITEBYTECODE=1 --env PYTHONUNBUFFERED=1 \
    --env GIT_CONFIG_NOSYSTEM=1 --env GIT_CONFIG_GLOBAL=/dev/null --env GIT_OPTIONAL_LOCKS=0 \
    --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory --env GIT_CONFIG_VALUE_0=/work \
    --entrypoint /bin/sh "$image_id" -ec \
    'mkdir -p /work/build/tools; ln -s /opt/oss-cad-suite /work/build/tools/oss-cad-suite; exec /usr/local/bin/python3 /work/demo/reviewer/run.py --hardware-profile "$REVIEWER_HARDWARE_PROFILE" --output /work/build/reviewer-output/result' \
    >"$output/container-id.txt"
"${docker_cli[@]}" inspect "$container_name" >"$output/container-config.json"
printf '\nRunning without network access; log: %s/run.log\n' "$output"
run_logged "$output/run.log" "${docker_cli[@]}" start --attach "$container_name"
container_exit=$("${docker_cli[@]}" inspect "$container_name" --format '{{.State.ExitCode}}')
if [[ $container_exit -ne 0 ]]; then exit "$container_exit"; fi
printf '\nReviewer report: %s/result/index.html\n' "$output"
printf 'Machine-readable evidence: %s/result/report.json\n' "$output"
