#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
PARENT_DIR="$(dirname "$REPO_DIR")"

echo "Creating directory for clones"
cd "$PARENT_DIR"
sudo mkdir clones
sudo chown vscode:vscode clones/
cd clones

echo "Cleaning any existing scipy-dev containers"
docker rm -f scipy-dev1
docker rm -f scipy-dev2
docker rm -f scipy-dev3

mkdir clone1
cd clone1

echo "Creating first clone of scipy"
git clone https://github.com/scipy/scipy.git
cd scipy
git submodule update --init
echo "Building dev container for scipy (first clone)"
docker run -t -d --name scipy-dev1 -v ${PWD}:/home/scipy python:3.12
docker cp "$SCRIPT_DIR/setup_scipy_to_run_in_container.sh" scipy-dev1:/root/setup.sh
docker exec scipy-dev1 chmod +x /root/setup.sh
docker exec -w /home/scipy scipy-dev1 /root/setup.sh
echo "Done with first clone"

echo "Creating second clone of scipy"
cd ../..
mkdir -p clone2
cp -r clone1/scipy clone2/scipy
cd clone2/scipy
echo "Building dev container for scipy (second clone)"
docker run -t -d --name scipy-dev2 -v ${PWD}:/home/scipy python:3.12
docker cp "$SCRIPT_DIR/setup_scipy_to_run_in_container.sh" scipy-dev2:/root/setup.sh
docker exec scipy-dev2 chmod +x /root/setup.sh
docker exec -w /home/scipy scipy-dev2 /root/setup.sh
echo "Done with second clone"

echo "Creating third clone of scipy"
cd ../..
mkdir -p clone3
cp -r clone1/scipy clone3/scipy
cd clone3/scipy
echo "Building dev container for scipy (third clone)"
docker run -t -d --name scipy-dev3 -v ${PWD}:/home/scipy python:3.12
docker cp "$SCRIPT_DIR/setup_scipy_to_run_in_container.sh" scipy-dev3:/root/setup.sh
docker exec scipy-dev3 chmod +x /root/setup.sh
docker exec -w /home/scipy scipy-dev3 /root/setup.sh
echo "Done with third clone"

cd "$REPO_DIR"
