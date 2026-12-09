"""Score PatchGuru's oracles against patchguru4py's held-out mutant pools.

``MutationAnalysis.py`` scores each oracle against mutants PatchGuru generates
itself. This script instead reads the *held-out* pools patchguru4py generated
for its own RQ2 evaluation, so both tools (and the developers' tests) are
scored against one fixed mutant population per PR. It never generates mutants.

Pools are copied in from patchguru4py by its
``scripts/copy_holdout_mutants_to_patchguru.sh`` and are laid out as::

    <pool-dir>/<project>/pr<N>/mutants_<source>_holdout/<entry_point_slug>/
        manifest.json          # entry_point + one record per mutant
        <source>_NNN.py        # `header_lines` comment lines, then the mutated function

Per PR (and per mutant source) the steps are:

1. Pick the final oracle: ``phase2/specification.py`` if phase 2 completed,
   else the phase-1 ``specification.py`` if that completed.
2. Resolve PatchGuru's function under test to a fully-qualified name (module +
   enclosing class + function) on both the pre and the post side. When the two
   differ, PatchGuru extracted the wrong function on one side (e.g. a different
   class's ``__init__``) and the PR is recorded as ``fut_mismatch``.
3. Match that name to a pool's ``entry_point`` (``no_pool`` if none).
4. Per phase, rebuild the spec from freshly extracted pre/post code exactly as
   ``MutationAnalysis.py`` does, and run it unmutated: if it does not pass,
   every mutant would look killed, so that phase is recorded as ``baseline_failed``.
   Two exceptions keep a broken container from erasing results: a failure
   because the project's own package cannot be imported writes nothing, and
   without ``--force`` an earlier ``completed`` result is kept.
5. Splice each mutant (renamed to ``post_<name>``) into the
   ``## After Pull Request`` block and run it. Any non-zero exit kills the
   mutant -- the same rule patchguru4py applies to its own oracles.

Results go to ``<CACHE_DIR>/mutation_testing/patchguru_holdout/<source>/<project>/<pr>/<phase>/mutation_results.json``
with ``<phase>`` the final oracle's phase, ``phase1`` or ``phase2``.
Mutants already executed against the same file and body (``body_sha1``) are reused
unless ``--force``.

Usage::

    python3 -m patchguru.experiments.HoldoutMutationAnalysis --project marshmallow \\
        [--source intent syntactic] [--pr 1480 1500] [--force]
"""

import argparse
import hashlib
import json
import os
import re
import traceback

from patchguru import Config
from patchguru.analysis.PRRetriever import get_repo
from patchguru.execution.DockerExecutor import DockerExecutor
from patchguru.utils.PullRequest import PullRequest
from patchguru.utils.PythonCodeUtil import update_function_name

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PR_LIST = os.path.join(SCRIPT_DIR, "pr_list.txt")
DEFAULT_POOL_DIR = os.path.join(".cache", "holdout_mutants")
SOURCES = ("intent", "syntactic")
TIMEOUT_SECONDS = 300
OUTPUT_TAIL_CHARS = 2000


def read_pr_list(path, project):
    """Return the PR numbers listed under ``[project]`` in *path*."""
    prs, current = [], None
    with open(path) as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            match = re.fullmatch(r"\[(.+)\]", line)
            if match:
                current = match.group(1)
            elif current == project:
                prs.append(int(line))
    return prs


def completed_specs(oracle_dir):
    """Return ``[(phase, spec_path)]`` for every completed phase, phase 1 first."""
    specs = []
    for phase, sub in (("phase1", ""), ("phase2", "phase2")):
        results = os.path.join(oracle_dir, sub, "results.json")
        spec = os.path.join(oracle_dir, sub, "specification.py")
        if not (os.path.exists(results) and os.path.exists(spec)):
            continue
        with open(results) as f:
            if json.load(f).get("stage") == "completed":
                specs.append((phase, spec))
    return specs


def qualified_name(fut_name, fut_info):
    """Return module + enclosing class + function for one ``*_fut_info`` entry.

    PatchGuru keys functions as ``<module>.<function>`` and records the
    enclosing class separately in ``context_class`` as
    ``### <module>.<Class>#<start>-<end>`` (``None`` for module-level code).
    """
    context_class = fut_info.get("context_class")
    if not context_class:
        return fut_name
    class_qualname = context_class.lstrip("#").strip().split("#")[0]
    return f"{class_qualname}.{fut_name.rsplit('.', 1)[1]}"


def find_pool(pool_root, entry_point):
    """Return the pool directory under *pool_root* whose manifest names *entry_point*.

    Falls back to a unique pool nested deeper under the same class (PatchGuru
    records only the outermost class, so ``URL._regex_generator`` may be our
    ``URL.RegexMemoizer._regex_generator``).
    """
    if not os.path.isdir(pool_root):
        return None
    prefix, short = entry_point.rsplit(".", 1)
    exact, nested = [], []
    for slug in sorted(os.listdir(pool_root)):
        manifest_path = os.path.join(pool_root, slug, "manifest.json")
        if not os.path.exists(manifest_path):
            continue
        with open(manifest_path) as f:
            pool_entry = json.load(f).get("entry_point", "")
        if pool_entry == entry_point:
            exact.append(os.path.join(pool_root, slug))
        elif pool_entry.startswith(prefix + ".") and pool_entry.endswith("." + short):
            nested.append(os.path.join(pool_root, slug))
    if exact:
        return exact[0]
    return nested[0] if len(nested) == 1 else None


def load_pool(pool_dir):
    """Return ``(entry_point, [mutant record + "code"])`` for one pool directory.

    Raises ``ValueError`` when a body no longer matches the manifest's
    ``body_sha1`` -- a truncated or edited pool must not be scored silently.
    """
    with open(os.path.join(pool_dir, "manifest.json")) as f:
        manifest = json.load(f)
    mutants = []
    for record in manifest["mutants"]:
        with open(os.path.join(pool_dir, record["file"])) as f:
            text = f.read()
        code = "\n".join(text.split("\n")[int(record.get("header_lines") or 0):])
        digest = record.get("body_sha1")
        if digest and hashlib.sha1(code.encode("utf-8")).hexdigest() != digest:
            raise ValueError(f"{record['file']} does not match its manifest body_sha1")
        mutants.append({**record, "code": code})
    return manifest["entry_point"], mutants


def prefixed_code(fut_info, prefix):
    """Return the single function in *fut_info*, renamed to ``<prefix><name>``."""
    assert len(fut_info) == 1, "Only single function change is supported in this analysis."
    fct_name, fct_info = next(iter(fut_info.items()))
    only_name = fct_name.split(".")[-1]
    return update_function_name(fct_info["code"], only_name, f"{prefix}{only_name}")


def build_spec(spec, pre_code, post_code):
    """Rebuild *spec* around freshly extracted pre/post code, as ``MutationAnalysis.py`` does."""
    before = spec.split("## Before Pull Request")[0]
    after = spec.split("# Specification")[1]
    return f"{before}## Before Pull Request\n{pre_code}\n## After Pull Request\n{post_code}\n# Formal Specification{after}"


def splice_mutant(spec, mutant_code):
    """Replace the post-PR function in a spec built by :func:`build_spec`."""
    before = spec.split("## After Pull Request")[0]
    after = spec.split("# Formal Specification")[1]
    return f"{before}## After Pull Request\n{mutant_code}\n# Formal Specification{after}"


def classify(exit_code, output):
    if exit_code == 0:
        return "pass"
    return "fail_assert" if "AssertionError" in output else "fail_other"


def result_path(project, pr_id, source, phase):
    return os.path.join(
        Config.CACHE_DIR,
        "mutation_testing",
        "patchguru_holdout",
        source,
        project,
        str(pr_id),
        phase,
        "mutation_results.json",
    )


def write_result(project, pr_id, source, result):
    path = result_path(project, pr_id, source, result["phase"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(result, f, indent=4)


def load_previous(project, pr_id, source, phase):
    """Return earlier mutant records keyed by ``(file, body_sha1)``.

    The file name is part of the key because a pool can hold two mutants with
    identical bodies.
    """
    path = result_path(project, pr_id, source, phase)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        previous = json.load(f)
    return {(m["file"], m["body_sha1"]): m for m in previous.get("mutants", []) if m.get("body_sha1")}


def summarize(base, mutants):
    executed = [m for m in mutants if m["status"] != "invalid"]
    killed = sum(1 for m in executed if m["status"] != "pass")
    return {
        **base,
        "status": "completed",
        "total_mutants": len(executed),
        "n_invalid": len(mutants) - len(executed),
        "n_mutant_pass": len(executed) - killed,
        "n_mutant_fail_assert": sum(1 for m in executed if m["status"] == "fail_assert"),
        "n_mutant_fail_other": sum(1 for m in executed if m["status"] == "fail_other"),
        "kill_rate": killed / len(executed) if executed else None,
        "mutants": mutants,
    }


def run_pr(project, pr_id, sources, pool_dir, github_repo, cloned_repo_manager, force):
    oracle_dir = os.path.join(Config.CACHE_DIR, "oracles", project, str(pr_id))
    specs = completed_specs(oracle_dir)[-1:]  # final oracle only
    if not specs:
        print(f"[{project}#{pr_id}] no completed PatchGuru oracle, skipping")
        return

    pr = PullRequest(github_repo.get_pull(pr_id), github_repo, cloned_repo_manager)
    pre_name, pre_info = next(iter(pr.prev_fut_info.items()))
    post_name, post_info = next(iter(pr.post_fut_info.items()))
    pre_fut, post_fut = qualified_name(pre_name, pre_info), qualified_name(post_name, post_info)
    base = {"project": project, "pr": pr_id, "pre_function": pre_fut, "post_function": post_fut}

    # Which pools this PR is scored on does not depend on the phase, but every
    # phase still gets its own record so the report can read phases uniformly.
    pending = []
    for source in sources:
        record = {**base, "source": source}
        if pre_fut != post_fut:
            for phase, spec_path in specs:
                write_result(
                    project, pr_id, source, {**record, "phase": phase, "spec_path": spec_path, "status": "fut_mismatch"}
                )
            print(f"[{project}#{pr_id}][{source}] fut_mismatch: pre {pre_fut} vs post {post_fut}")
            continue
        pool = find_pool(os.path.join(pool_dir, project, f"pr{pr_id}", f"mutants_{source}_holdout"), post_fut)
        if pool is None:
            for phase, spec_path in specs:
                write_result(
                    project, pr_id, source, {**record, "phase": phase, "spec_path": spec_path, "status": "no_pool"}
                )
            print(f"[{project}#{pr_id}][{source}] no held-out pool for {post_fut}")
            continue
        try:
            entry_point, mutants = load_pool(pool)
        except (OSError, KeyError, ValueError) as e:
            for phase, spec_path in specs:
                write_result(
                    project,
                    pr_id,
                    source,
                    {**record, "phase": phase, "spec_path": spec_path, "status": "pool_corrupt", "error": str(e)},
                )
            print(f"[{project}#{pr_id}][{source}] pool_corrupt: {e}")
            continue
        pending.append((source, {**record, "entry_point": entry_point, "pool_dir": pool}, mutants))
    if not pending:
        return

    pre_code = prefixed_code(pr.prev_fut_info, "pre_")
    post_code = prefixed_code(pr.post_fut_info, "post_")
    executor = DockerExecutor(cloned_repo_manager.get_cloned_repo(pr.pre_commit).container_name)
    for phase, spec_path in specs:
        phase_pending = [(source, {**record, "phase": phase, "spec_path": spec_path}, m) for source, record, m in pending]
        score_phase(project, pr_id, phase, spec_path, phase_pending, pre_code, post_code, post_fut, executor, force)


def score_phase(project, pr_id, phase, spec_path, pending, pre_code, post_code, post_fut, executor, force):
    """Run one phase's spec unmutated, then against every mutant of each pending pool."""
    tag = f"[{project}#{pr_id}][{phase}]"
    with open(spec_path) as f:
        spec = f.read()
    try:
        spec = build_spec(spec, pre_code, post_code)
    except (IndexError, ValueError) as e:
        for source, record, _ in pending:
            write_result(project, pr_id, source, {**record, "status": "bad_spec", "error": str(e)})
        print(f"{tag} bad_spec: {e}")
        return

    exit_code, output = executor.execute_python_code(spec, timeout=TIMEOUT_SECONDS)
    if exit_code != 0:
        package = post_fut.split(".", 1)[0]
        if f"No module named '{package}'" in output:
            # A broken container, not a property of the spec: record nothing so a
            # rerun after fixing the container scores this phase normally.
            print(f"{tag} env_error: {package} is not importable in the container, nothing written")
            return
        for source, record, _ in pending:
            path = result_path(project, pr_id, source, phase)
            if not force and os.path.exists(path):
                with open(path) as f:
                    if json.load(f).get("status") == "completed":
                        print(f"{tag}[{source}] baseline failed now but passed before, keeping the earlier result")
                        continue
            write_result(
                project,
                pr_id,
                source,
                {**record, "status": "baseline_failed", "exit_code": exit_code, "output": output[-OUTPUT_TAIL_CHARS:]},
            )
        print(f"{tag} baseline_failed (exit {exit_code}): unmutated spec does not pass")
        return

    short_name = post_fut.rsplit(".", 1)[1]
    for source, record, mutants in pending:
        previous = {} if force else load_previous(project, pr_id, source, phase)
        results = []
        for i, mutant in enumerate(mutants, 1):
            digest = mutant.get("body_sha1") or hashlib.sha1(mutant["code"].encode("utf-8")).hexdigest()
            entry = {"mutant_index": mutant["mutant_index"], "file": mutant["file"], "body_sha1": digest}
            if (mutant["file"], digest) in previous:
                results.append(previous[mutant["file"], digest])
                continue
            try:
                renamed = update_function_name(mutant["code"], short_name, f"post_{short_name}")
            except ValueError as e:
                results.append({**entry, "status": "invalid", "error": str(e)})
                continue
            exit_code, output = executor.execute_python_code(splice_mutant(spec, renamed), timeout=TIMEOUT_SECONDS)
            status = classify(exit_code, output)
            results.append({**entry, "status": status, "exit_code": exit_code, "output": output[-OUTPUT_TAIL_CHARS:]})
            print(f"{tag}[{source}] mutant {i}/{len(mutants)}: {status}")
            # Flush after every mutant so an interrupted run resumes where it stopped.
            write_result(project, pr_id, source, summarize(record, results))
        summary = summarize(record, results)
        write_result(project, pr_id, source, summary)
        print(f"{tag}[{source}] killed {summary['total_mutants'] - summary['n_mutant_pass']}/{summary['total_mutants']}")


def main():
    parser = argparse.ArgumentParser(description="Score PatchGuru oracles against patchguru4py held-out mutants")
    parser.add_argument("--project", required=True, help="Project name (e.g., marshmallow)")
    parser.add_argument("--source", nargs="+", choices=SOURCES, default=list(SOURCES), help="Held-out pool(s)")
    parser.add_argument("--pr", nargs="+", type=int, help="Only these PRs (default: every PR in --pr-list)")
    parser.add_argument("--pr-list", default=DEFAULT_PR_LIST, help="PR list with [project] sections")
    parser.add_argument("--pool-dir", default=DEFAULT_POOL_DIR, help="Root of the copied held-out pools")
    parser.add_argument("--force", action="store_true", help="Re-execute mutants that already have a result")
    args = parser.parse_args()

    pr_ids = args.pr or read_pr_list(args.pr_list, args.project)
    github_repo, cloned_repo_manager = get_repo(args.project)
    for pr_id in pr_ids:
        try:
            run_pr(args.project, pr_id, args.source, args.pool_dir, github_repo, cloned_repo_manager, args.force)
        except Exception:
            print(f"[{args.project}#{pr_id}] FAILED")
            traceback.print_exc()


if __name__ == "__main__":
    main()
