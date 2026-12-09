#!/usr/bin/env python3
"""List all PRs where PatchGuru found a BUG warning.

Usage:
    python3 -m patchguru.experiments.list_bugs
    python3 -m patchguru.experiments.list_bugs --projects marshmallow,pandas
    python3 -m patchguru.experiments.list_bugs --detail
    python3 -m patchguru.experiments.list_bugs --dump marshmallow:2731
    python3 -m patchguru.experiments.list_bugs --dump pandas:66200 --phase phase2
"""

import argparse
import json
import os

# Max chars of the execution error message to keep. Build/install logs prefix
# the real AssertionError traceback; we keep only the tail so the verifier
# sees the actual failing assertion and traceback, not pip-install noise.
_ERROR_TAIL_CHARS = 2000

DEFAULT_PROJECTS = ["marshmallow", "pandas", "scipy", "keras"]

_MAPPING = {
    "pandas": "Pandas",
    "scipy": "SciPy",
    "keras": "Keras",
    "marshmallow": "Marshmallow",
}


def _load_results(path):
    """Load a results.json file, returning None if missing or invalid."""
    if not os.path.exists(path):
        return None
    with open(path, "r") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return None


def _is_bug(data):
    return (
        data is not None
        and data.get("stage") == "completed"
        and data.get("review_conclusion") == "BUG"
    )


def _last_error_message(data, tail_chars=_ERROR_TAIL_CHARS):
    """Return the tail of the last execution_status error_message (the real traceback)."""
    status = data.get("execution_status") or [{}]
    if not status:
        return ""
    msg = status[-1].get("error_message", "") or ""
    return msg[-tail_chars:]


def _phase_dir(pr_dir, phase):
    return pr_dir if phase == "phase1" else os.path.join(pr_dir, "phase2")


def dump_bug_context(project, pr_nb, phase="phase1"):
    """Print the full verification context for a single BUG conclusion as JSON.

    ``phase`` is ``phase1`` (results.json) or ``phase2`` (phase2/results.json).
    Exits non-zero (with a message on stderr) if no BUG conclusion is found
    for that PR/phase.
    """
    pr_dir = f".cache/oracles/{project}/{pr_nb}"
    phase_dir = _phase_dir(pr_dir, phase)
    results_path = os.path.join(phase_dir, "results.json")

    data = _load_results(results_path)
    if not _is_bug(data):
        raise SystemExit(f"No BUG conclusion found under {pr_dir} for phase={phase}.")

    exec_status = data.get("execution_status") or [{}]
    context = {
        "project": project,
        "pr_nb": str(pr_nb),
        "phase": phase,
        "cache_dir": phase_dir,
        "results_path": results_path,
        "review_conclusion": data.get("review_conclusion"),
        "review_reasoning": data.get("review_reasoning", ""),
        "specification": data.get("specification", ""),
        "intent_analysis_reasoning": data.get("reasoning", ""),
        "hypothesis": data.get("hypothesis", ""),
        "error_message": _last_error_message(data),
        "execution_exit_code": exec_status[-1].get("exit_code") if exec_status else None,
        "llm_queries": data.get("llm_queries"),
        "review_traces": data.get("review_traces", []),
    }
    print(json.dumps(context, indent=2))


def _sort_key(name):
    """Sort PR directory names numerically when possible."""
    return (0, int(name)) if name.isdigit() else (1, name)


def _enumerate_bugs(project):
    """Return a list of (pr_nb, phase, error_message) for every BUG conclusion
    in a project, across phase1 and (if present) phase2."""
    result_dir = f".cache/oracles/{project}"
    bugs = []
    if not os.path.isdir(result_dir):
        return bugs
    for pr_nb in sorted(os.listdir(result_dir), key=_sort_key):
        pr_dir = os.path.join(result_dir, pr_nb)
        if not os.path.isdir(pr_dir):
            continue

        data = _load_results(os.path.join(pr_dir, "results.json"))
        if _is_bug(data):
            bugs.append((pr_nb, "phase1", _last_error_message(data)[:120]))

        phase2_data = _load_results(os.path.join(pr_dir, "phase2", "results.json"))
        if _is_bug(phase2_data):
            bugs.append((pr_nb, "phase2", _last_error_message(phase2_data)[:120]))
    return bugs


def main():
    parser = argparse.ArgumentParser(description="List PRs where PatchGuru found a BUG warning")
    parser.add_argument("--projects", default=",".join(DEFAULT_PROJECTS),
                        help="Comma-separated project names (default: all)")
    parser.add_argument("--detail", action="store_true",
                        help="Show error message for each BUG")
    parser.add_argument("--dump", metavar="PROJECT:PR",
                        help="Print full verification context JSON for a single BUG conclusion")
    parser.add_argument("--phase", default="phase1", choices=["phase1", "phase2"],
                        help="Which phase to dump (only used with --dump; default: phase1)")
    args = parser.parse_args()

    # --dump: emit full context for one BUG conclusion and exit.
    if args.dump:
        if ":" not in args.dump:
            raise SystemExit("Invalid --dump value; expected PROJECT:PR (e.g. marshmallow:2731).")
        project, pr_nb = args.dump.split(":", 1)
        dump_bug_context(project.strip(), pr_nb.strip(), phase=args.phase)
        return

    projects = [p.strip() for p in args.projects.split(",") if p.strip()]

    for project in projects:
        bugs = _enumerate_bugs(project)
        if not bugs and not os.path.isdir(f".cache/oracles/{project}"):
            print(f"[{project}] No cache directory found at .cache/oracles/{project}")
            continue

        label = _MAPPING.get(project, project)
        if bugs:
            print(f"\n=== {label} ({len(bugs)} BUG{'S' if len(bugs) > 1 else ''}) ===")
            for pr_nb, phase, msg in bugs:
                if args.detail:
                    print(f"  PR #{pr_nb} ({phase})")
                    print(f"      {msg}")
                else:
                    print(f"  PR #{pr_nb} ({phase})")
        else:
            print(f"\n=== {label} (0 BUGS) ===")


if __name__ == "__main__":
    main()
