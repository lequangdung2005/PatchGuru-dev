#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
PARENT_DIR="$(dirname "$REPO_DIR")"

echo "Creating directory for clones"
cd "$PARENT_DIR"
sudo mkdir clones
sudo chown vscode:vscode clones/
cd clones

echo "Cleaning any existing keras-dev containers"
docker rm -f keras-dev1
docker rm -f keras-dev2
docker rm -f keras-dev3

mkdir clone1
cd clone1

echo "Creating first clone of keras"
git clone https://github.com/keras-team/keras.git
cd keras
echo "Building dev container for keras (first clone)"
docker run -t -d --name keras-dev1 -v ${PWD}:/home/keras python:3.12
docker exec keras-dev1 pip install numpy keras
docker exec -w /home/keras keras-dev1 pip install -r requirements.txt
echo "Done with first clone"

echo "Creating second clone of keras"
cd ../..
mkdir clone2
cd clone2
cp -r ../clone1/keras .
cd keras
echo "Building dev container for keras (second clone)"
docker run -t -d --name keras-dev2 -v ${PWD}:/home/keras python:3.12
docker exec keras-dev2 pip install numpy keras
docker exec -w /home/keras keras-dev2 pip install -r requirements.txt
echo "Done with second clone"

echo "Creating third clone of keras"
cd ../..
mkdir clone3
cd clone3
cp -r ../clone1/keras .
cd keras
echo "Building dev container for keras (third clone)"
docker run -t -d --name keras-dev3 -v ${PWD}:/home/keras python:3.12
docker exec keras-dev3 pip install numpy keras
docker exec -w /home/keras keras-dev3 pip install -r requirements.txt
echo "Done with third clone"

cd "$REPO_DIR"
