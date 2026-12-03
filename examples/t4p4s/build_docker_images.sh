#!/bin/bash
#
# About: Build the Docker images of the T4P4S example.
#

set -o errexit

cd "$(dirname "$(readlink -f "$0")")"

echo "*** Build the image for the client and the server (sockperf)."
docker build -t sockperf:latest -f ./Dockerfile.sockperf .

echo "*** Build the image for the relay (t4p4s). This takes a while."
docker build -t t4p4s:latest -f ./Dockerfile .

docker image prune -f
