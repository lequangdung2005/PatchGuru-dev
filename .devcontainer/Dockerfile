FROM mcr.microsoft.com/devcontainers/python:3.13
# Same base as patchguru4py. Its postCreateCommand installs poetry via the
# devcontainer feature, so no poetry layer is needed here.
RUN rm -f /etc/apt/sources.list.d/yarn.list
