#!/usr/bin/env bash
# Run patchguru.SpecInfer over every PR listed in $PR_LIST (default:
# ablation_list.txt, the RQ3 subset -- the main run over pr_list.txt is done).
#
# PRs within one project run sequentially: ClonedRepoManager keeps a single
# on-disk checkout state per project pool ("../clones/<project>") and resets
# it on every instantiation, so two concurrent SpecInfer runs for the same
# project would race on the same clone/container.
#
# Different projects run in parallel: each project has its own clone pool
# subdirectory and its own Docker containers (e.g. marshmallow-dev1..3 vs
# pandas-dev1..3), so they don't share any state.
#
# Repetitions: set REPS below (or via env). Each rep N >= 1 is fully
# isolated -- its own cache root .cache/rep<N>/ (oracles/ *and*
# PullRequestData/, nothing reused from rep 0 or another rep) and its own log
# dir logs/rep<N>/. Rep 0 is the finished main run (plain .cache/). Within a
# project the reps run one after another (they share its clones/containers);
# projects still run in parallel.
#
# Env overrides:
#   REPS      space-separated reps to run, e.g. REPS="1 2" (default: the REPS
#             line below; 0 = main run)
#   PR_LIST   PR list to run (default: ablation_list.txt next to this script;
#             pr_list.txt is the main-run list)
#   FORCE=1   rerun PRs whose results.json already exists in that rep's cache
#
# Comment out a project below to skip it.
set -uo pipefail

PROJECTS=(
    marshmallow
    pandas
    keras
    scipy
)

# Repetitions to run, in order: 1, 2, ... (0 = the finished main run). Edit
# here, or override per invocation with `REPS="1 2" bash run.sh`.
_REPS_ENV="${REPS:-}"
REPS=(1 2)
[[ -n "$_REPS_ENV" ]] && read -ra REPS <<< "$_REPS_ENV"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
PR_LIST="${PR_LIST:-$SCRIPT_DIR/ablation_list.txt}"
FORCE="${FORCE:-0}"
FORCE_FLAG=()
[[ "$FORCE" == 1 ]] && FORCE_FLAG=(--force)
STAMP="$(date +%Y%m%d-%H%M%S)"

for rep in "${REPS[@]}"; do
    if ! [[ "$rep" =~ ^(0|[1-9][0-9]*)$ ]]; then
        echo "REPS entries must be integers >= 1 (or 0 for the main run), got '$rep'" >&2
        exit 1
    fi
done

# Cache root (relative to REPO_ROOT, the cwd below) and log dir of rep $1.
rep_cache_dir() { [[ "$1" == 0 ]] && echo ".cache" || echo ".cache/rep$1"; }
rep_log_dir() { [[ "$1" == 0 ]] && echo "$REPO_ROOT/logs/run_$STAMP" || echo "$REPO_ROOT/logs/rep$1/run_$STAMP"; }

cd "$REPO_ROOT"

run_project() {
    local project="$1"
    shift
    local prs=("$@")

    for rep in "${REPS[@]}"; do
        local cache_dir log_dir
        cache_dir="$(rep_cache_dir "$rep")"
        log_dir="$(rep_log_dir "$rep")"
        mkdir -p "$log_dir"
        local log_file="$log_dir/${project}.log"
        # Read by patchguru.Config.CACHE_DIR; scoped to this project's runner.
        export PATCHGURU_CACHE_DIR="$cache_dir"

        echo "[$project][rep $rep] starting ${#prs[@]} PR(s), cache $cache_dir -> $log_file"
        for pr in "${prs[@]}"; do
            echo "[$project][rep $rep] PR #$pr: starting $(date '+%Y-%m-%d %H:%M:%S')" | tee -a "$log_file"
            if poetry run python3 -m patchguru.SpecInfer --project "$project" --pr_nb "$pr" "${FORCE_FLAG[@]}" >> "$log_file" 2>&1; then
                if [[ -f "$cache_dir/oracles/$project/$pr/skipped.json" ]]; then
                    echo "[$project][rep $rep] PR #$pr: SKIPPED (unsupported: not exactly one changed function) $(date '+%Y-%m-%d %H:%M:%S')" | tee -a "$log_file"
                elif [[ ! -f "$cache_dir/oracles/$project/$pr/results.json" ]]; then
                    # SpecInfer exits 0 even when PR retrieval fails (e.g. a broken clone)
                    echo "[$project][rep $rep] PR #$pr: FAILED (no results.json, see log) $(date '+%Y-%m-%d %H:%M:%S')" | tee -a "$log_file"
                else
                    echo "[$project][rep $rep] PR #$pr: done $(date '+%Y-%m-%d %H:%M:%S')" | tee -a "$log_file"
                fi
            else
                echo "[$project][rep $rep] PR #$pr: FAILED $(date '+%Y-%m-%d %H:%M:%S')" | tee -a "$log_file"
            fi
        done
        echo "[$project][rep $rep] all PR(s) finished"
    done
}

# Parse $PR_LIST: "[project]" section headers, one PR number per line,
# blank lines separate sections.
declare -A project_prs
current_project=""
while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
    line="$(echo "$raw_line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [[ -z "$line" ]] && continue
    if [[ "$line" =~ ^\[(.+)\]$ ]]; then
        current_project="${BASH_REMATCH[1]}"
        project_prs["$current_project"]=""
        continue
    fi
    [[ -n "$current_project" ]] && project_prs["$current_project"]+="$line "
done < "$PR_LIST"

pids=()
launched=()
for project in "${PROJECTS[@]}"; do
    read -ra prs <<< "${project_prs[$project]:-}"
    if [[ ${#prs[@]} -eq 0 ]]; then
        echo "[$project] no PRs found in $PR_LIST, skipping"
        continue
    fi
    run_project "$project" "${prs[@]}" &
    pids+=($!)
    launched+=("$project")
done

exit_code=0
for i in "${!pids[@]}"; do
    wait "${pids[$i]}" || { echo "[${launched[$i]}] runner exited non-zero"; exit_code=1; }
done

echo "All projects finished (reps: ${REPS[*]}). Logs under $REPO_ROOT/logs/{rep<N>/,}run_$STAMP"
exit $exit_code
