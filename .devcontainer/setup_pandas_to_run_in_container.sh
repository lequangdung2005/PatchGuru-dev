#!/bin/bash

apt update
apt install -y curl ca-certificates git

curl -fsSL -o /tmp/miniforge.sh \
    https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh
bash /tmp/miniforge.sh -b -p "${HOME}/conda"
rm -f /tmp/miniforge.sh
source "${HOME}/conda/etc/profile.d/conda.sh"
source "${HOME}/conda/etc/profile.d/mamba.sh"
mamba shell init

# pandas-dev env: built from pandas's own environment.yml, matching upstream's
# documented conda-based dev setup so pip/meson/ninja and the conda-forge
# c-compiler/cxx-compiler toolchain resolve from this env.
mamba env create -f environment.yml -y
mamba activate pandas-dev

# environment.yml doesn't include ccache, which speeds up repeated rebuilds
# across the pre/post checkouts.
mamba install -y -c conda-forge ccache

mkdir -p "${HOME}/ccache/pandas"
mamba env config vars set -n pandas-dev \
    CCACHE_DIR="${HOME}/ccache/pandas" \
    CCACHE_MAXSIZE=20G

mamba deactivate
mamba activate pandas-dev

pip install -ve . --no-build-isolation --config-settings editable-verbose=true
pip install coverage
mamba clean -y -a
