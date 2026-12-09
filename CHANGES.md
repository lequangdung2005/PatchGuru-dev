# Changes for the PatchSage evaluation

Branch `patchsage-eval`, based on `c67d3fa`. These are the edits used to run PatchGuru as a
baseline in the PatchSage evaluation.

## Configuration
- `patchguru/Config.py`
  - `LLM_MODEL`: `gpt-5-mini` → `openai/gpt-5.6-luna`, the same backbone as PatchSage.
  - New `LLM_BASE_URL` (OpenRouter), used by `patchguru/llms/OpenAI.py`.
  - `BUG_TRIGGER_PROMPT`: `v2` → `v1`. Bug fix, not a prompt change: `BugTriggerPromptV1` is the
    only bug-trigger prompt in the repository, and `load_prompt_template()` in
    `patchguru/analysis/BugTrigger.py` only handles `v1`, so `v2` made generalization crash.
  - `CACHE_DIR` can be overridden with `PATCHGURU_CACHE_DIR`, so each repetition gets its own cache.
- `pyproject.toml`, `poetry.lock`: dependency updates.

## Behavior
- `patchguru/SpecInfer.py`: PRs that do not modify exactly one existing function are skipped
  and recorded in `skipped.json`, instead of failing on an assertion. Same scope as before.

## Infrastructure (no effect on the technique)
- `patchguru/utils/PullRequest.py`: PR data is cached under `CACHE_DIR`; the diff is fetched
  through the authenticated GitHub API when `.github_token` exists, with retries and a fallback
  to the public `.diff` URL.
- `patchguru/utils/ClonedRepoManager.py`: chown clones back to the host user after container
  builds; clean nested repos and re-init submodules on checkout.
- `patchguru/execution/DockerExecutor.py`: pandas runs inside its `pandas-dev` mamba
  environment; editable install falls back to `pip install -e .`.
- `patchguru/utils/Tracker.py`: log directories are created atomically, so parallel runs do
  not collide.
- `.devcontainer/`: Python 3.12 images, pandas setup script, Dockerfile.

## Experiment scripts
- `patchguru/experiments/`: run scripts (`run.sh`, `run_mutant_eval.sh`), PR lists
  (`pr_list.txt`, `ablation_list.txt`, `rerun_marshmallow.txt`), held-out mutation analysis
  and warning listing.
