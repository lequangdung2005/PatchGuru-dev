#!/usr/bin/env bash
# Score PatchGuru's oracles against patchguru4py's held-out mutant pools
# (patchguru.experiments.HoldoutMutationAnalysis) for every PR in $PR_LIST.
#
# Prerequisite: the pools have been copied in from patchguru4py with its
# scripts/copy_holdout_mutants_to_patchguru.sh (-> .cache/holdout_mutants/).
#
# One process per project, PRs sequential inside it: ClonedRepoManager keeps a
# single checkout state per project pool and resets it on instantiation, so two
# runs for the same project would race on the same clones/containers. Projects
# run in parallel, each on its own clones and <project>-dev{1,2,3} containers.
#
# Results: .cache/mutation_testing/patchguru_holdout/<source>/<project>/<pr>/<phase>/mutation_results.json
# (only the final oracle is scored: phase2 when it completed, else phase1)
#
# Env overrides:
#   PR_LIST   PR list to run (default: pr_list.txt next to this script)
#   SOURCES   held-out pools to score, e.g. SOURCES="intent" (default: "intent syntactic")
#   FORCE=1   re-execute mutants that already have a result
#
# Comment out a project below to skip it.
set -uo pipefail

PROJECTS=(
    marshmallow
    pandas
    keras
    scipy
)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
PR_LIST="${PR_LIST:-$SCRIPT_DIR/pr_list.txt}"
read -ra SOURCES <<< "${SOURCES:-intent syntactic}"
FORCE_FLAG=()
[[ "${FORCE:-0}" == 1 ]] && FORCE_FLAG=(--force)
LOG_DIR="$REPO_ROOT/logs/mutant_eval_$(date +%Y%m%d-%H%M%S)"

cd "$REPO_ROOT"

if [[ ! -d .cache/holdout_mutants ]]; then
    echo "No held-out pools at $REPO_ROOT/.cache/holdout_mutants -- run patchguru4py's scripts/copy_holdout_mutants_to_patchguru.sh first" >&2
    exit 1
fi
mkdir -p "$LOG_DIR"

pids=()
launched=()
for project in "${PROJECTS[@]}"; do
    log_file="$LOG_DIR/${project}.log"
    echo "[$project] starting (sources: ${SOURCES[*]}) -> $log_file"
    poetry run python3 -m patchguru.experiments.HoldoutMutationAnalysis \
        --project "$project" --pr-list "$PR_LIST" --source "${SOURCES[@]}" "${FORCE_FLAG[@]}" \
        > "$log_file" 2>&1 &
    pids+=($!)
    launched+=("$project")
done

exit_code=0
for i in "${!pids[@]}"; do
    if wait "${pids[$i]}"; then
        echo "[${launched[$i]}] done"
    else
        echo "[${launched[$i]}] exited non-zero, see $LOG_DIR/${launched[$i]}.log"
        exit_code=1
    fi
done

echo "All projects finished. Logs under $LOG_DIR"
exit $exit_code
