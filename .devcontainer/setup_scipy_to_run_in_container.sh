#!/bin/bash

apt update
apt install -y gcc g++ gfortran libopenblas-dev liblapack-dev pkg-config curl ca-certificates binutils

curl -fsSL -o /tmp/miniforge.sh \
    https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh
bash /tmp/miniforge.sh -b -p "${HOME}/conda"
rm -f /tmp/miniforge.sh
source "${HOME}/conda/etc/profile.d/conda.sh"
source "${HOME}/conda/etc/profile.d/mamba.sh"
mamba shell init -s bash -r "${HOME}/conda"

mamba env create -f environment.yml -y
mamba activate scipy-dev

# scipy's own environment.yml doesn't include everything the oracle needs to
# build/compare pre and post checkouts:
# - fortran-compiler: meson.build requires a Fortran compiler (scipy still
#   ships .f/.f90 sources) and fails metadata generation without it.
# - patchelf, pybind11-global: SONAME-fixing / pybind11 internals-version
#   isolation when both checkouts are built inside the same environment.
# - ccache: speeds up repeated rebuilds across checkouts.
mamba install -y -c conda-forge fortran-compiler patchelf pybind11-global ccache

mkdir -p "${HOME}/ccache/scipy"
mamba env config vars set -n scipy-dev \
    SCIPY_ARRAY_API=1 \
    CCACHE_DIR="${HOME}/ccache/scipy" \
    CCACHE_MAXSIZE=20G \
    CCACHE_SLOPPINESS=include_file_mtime,include_file_ctime,time_macros

mamba deactivate
mamba activate scipy-dev

pip install -e . --no-build-isolation
mamba clean -y -a
