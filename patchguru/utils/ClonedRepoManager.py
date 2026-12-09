# This file is developed based on the code from the [Testora](https://github.com/michaelpradel/Testora) project by Michael Pradel.
from dataclasses import dataclass
import json
import os
from os.path import exists
from typing import List
import docker
from git import Repo
import time
from patchguru.utils.PythonLanguageServer import PythonLanguageServer


@dataclass
class ClonedRepo:
    repo: Repo
    container_name: str
    language_server: PythonLanguageServer


class ClonedRepoManager:
    nb_clones = 3

    def __init__(self, pool_dir, repo_name, repo_id, container_base_name, module_name):
        self.pool_dir = pool_dir
        self.repo_name = repo_name
        self.repo_id = repo_id
        self.container_base_name = container_base_name
        self.module_name = module_name

        self.clone_state_file = f"{self.pool_dir}/clone_state_{repo_name}.json"
        self._read_clone_state()

        self.usage_order: List[str] = [f"clone{i}" for i in range(
            1, self.nb_clones + 1)]  # last = last used

        self._reset_and_clean_all_clones()

        # start one language server for each clone
        self.clone_id_to_language_server = {}
        for i in range(1, self.nb_clones + 1):
            if not exists(f"{self.pool_dir}/clone{i}/{self.repo_name}"):
                raise FileNotFoundError(
                    f"Clone directory {self.pool_dir}/clone{i}/{self.repo_name} does not exist.")
            server = PythonLanguageServer(
                f"{self.pool_dir}/clone{i}/{self.repo_name}")
            self.clone_id_to_language_server[f"clone{i}"] = server

    def _read_clone_state(self):
        if not exists(self.clone_state_file):
            self.clone_id_to_state = {
                f"clone{i}": {"commit": "unknown", "container_name": f"{self.container_base_name}{i}"} for i in range(1, self.nb_clones + 1)}
            return

        with open(self.clone_state_file, "r") as f:
            self.clone_id_to_state = json.load(f)

        assert len(self.clone_id_to_state) == self.nb_clones

    def _write_clone_state(self):
        assert len(self.clone_id_to_state) == self.nb_clones
        with open(self.clone_state_file, "w") as f:
            json.dump(self.clone_id_to_state, f)

    def _return_clone_to_host_user(self, clone_id: str):
        # builds inside the container run as root and leave root-owned files in the
        # mounted clone (e.g. meson's downloaded subprojects/); the git commands here
        # run as the host user and cannot remove those, which breaks checkouts and
        # leaves half-deleted build inputs behind
        container_name = self.clone_id_to_state[clone_id]["container_name"]
        try:
            container = docker.from_env().containers.get(container_name)
            exit_code, output = container.exec_run(
                ["chown", "-R", f"{os.getuid()}:{os.getgid()}", f"/home/{self.repo_name}"])
            if exit_code != 0:
                print(f"Warning: chown in {container_name} failed: {output.decode('utf-8', 'replace')[-500:]}")
        except docker.errors.DockerException as e:
            print(f"Warning: could not chown clone in {container_name}: {e}")

    def _reset_and_clean_all_clones(self):
        for clone_id, _ in self.clone_id_to_state.items():
            print(clone_id)
            self._return_clone_to_host_user(clone_id)
            cloned_repo_dir = f"{self.pool_dir}/{clone_id}/{self.repo_name}"
            cloned_repo = Repo(cloned_repo_dir)
            cloned_repo.git.rm('--cached', '-rf', '.')
            cloned_repo.git.reset('--hard')
            # -f twice: also remove untracked nested git repos (stale submodule checkouts)
            cloned_repo.git.clean('-f', '-f', '-d')
            origin = cloned_repo.remotes.origin
            origin.fetch()

    def _get_least_recently_used_clone_id(self) -> str:
        return self.usage_order[0]

    def _have_used_clone_id(self, clone_id: str):
        self.usage_order.remove(clone_id)
        self.usage_order.append(clone_id)

    def _safe_checkout(self, cloned_repo: Repo, commit: str):
        try:
            cloned_repo.git.checkout(commit)
            cloned_repo.git.submodule('update', '--init', '--recursive')
        except Exception as e:
            if commit == "main":
                self._safe_checkout(cloned_repo, "master")
            elif commit == "master":
                self._safe_checkout(cloned_repo, "dev")
            else:
                # deinit first: an initialized submodule's files are invisible to git clean,
                # so a commit that tracks that path as a plain tree (e.g. scipy's
                # subprojects/array_api_compat) could not be checked out over them
                cloned_repo.git.submodule('deinit', '-f', '--all')
                cloned_repo.git.rm('--cached', '-rf', '.')
                cloned_repo.git.reset('--hard')
                cloned_repo.git.clean('-f', '-f', '-d')
                origin = cloned_repo.remotes.origin
                origin.fetch()
                cloned_repo.git.checkout(commit)
                cloned_repo.git.submodule('update', '--init', '--recursive')

    def get_cloned_repo(self, commit) -> ClonedRepo:
        # reuse existing clone if possible
        for clone_id, state in self.clone_id_to_state.items():
            if state["commit"] == commit:
                self._have_used_clone_id(clone_id)
                cloned_repo_dir = f"{self.pool_dir}/{clone_id}/{self.repo_name}"

                return ClonedRepo(Repo(cloned_repo_dir),
                                  state["container_name"],
                                  self.clone_id_to_language_server[clone_id])

        # checkout desired commit
        clone_id = self._get_least_recently_used_clone_id()
        cloned_repo_dir = f"{self.pool_dir}/{clone_id}/{self.repo_name}"
        cloned_repo = Repo(cloned_repo_dir)
        self._return_clone_to_host_user(clone_id)
        self._safe_checkout(cloned_repo, commit)

        # update clone state
        state = self.clone_id_to_state[clone_id]
        state["commit"] = commit
        self.clone_id_to_state[clone_id] = state
        self._write_clone_state()
        self._have_used_clone_id(clone_id)

        time.sleep(1)

        return ClonedRepo(cloned_repo,
                          state["container_name"],
                          self.clone_id_to_language_server)
