#!/usr/bin/env bash
set -e

if ! command -v docker >/dev/null 2>&1; then
    echo "Failed to run Docker tests: Docker is not installed"
    exit 1
fi

# CD into Mercury directory
cd "$(dirname "$0")/../"

# Grab current GLIBC version
glibc=$(ldd --version | grep -Po "\d+\.\d+$")

# Initialize Docker
distros=(
    ubuntu:24.04
    debian:13
    archlinux:latest
    kalilinux/kali-rolling
    fedora:43
    rockylinux:10 # CentOS 8+ & REHL replacement
)

# Allow CI to run one distro per matrix job
if [ "$#" -gt 1 ]; then
    echo "Usage: $0 [image]" >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    distros=("$1")
fi

docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then
    docker_cmd=(sudo docker)
fi

results="┌─────────────────────────────────────┐"

for img in "${distros[@]}"; do
    tag=${img//[:\/\.]/-}
    echo "Starting tests on $tag"

    # Create the container
    if "${docker_cmd[@]}" build \
        --build-arg BASE_IMAGE="$img" \
        -t "test-$tag" . &&

    # Run the Docker container
    "${docker_cmd[@]}" run --rm \
        -v "$(pwd)":/workspace \
        -e HOST_GLIBC="$glibc" \
        --network=host \
        "test-$tag"; then
        printf -v results "%s\n│ %24s : %-8s │" "$results" "$tag" "Success"
    else
        printf -v results "%s\n│ %24s : %-8s │" "$results" "$tag" "Failed"
    fi
    echo "================================================================"
done

# Print results
printf -v results "%s\n└─────────────────────────────────────┘\n" "$results"
printf '%s\n' "$results"

# Handle exit status
if [[ "$results" == *Failed* ]]; then
    exit 1
else
    exit 0
fi
