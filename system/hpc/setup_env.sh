#!/bin/bash
#SBATCH -J seos-setup
#SBATCH -p ei-compute
#SBATCH -C epyc
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -t 00:40:00
#SBATCH -o seos/logs/setup_%j.out
# Builds ~/seos/env.tar.gz on a compute node. Every job unpacks it to node-local disk, because thousands of
# small files on the network file system are slow enough to make a sandbox miss its start-up limit.
# Compute nodes reach PyPI but not GitHub, so the Python build is uploaded first as ~/seos/python.tar.xz.
set -euo pipefail
W=$(mktemp -d /tmp/seos_setup.XXXXXX)
trap 'rm -rf "$W"' EXIT
tar xJf "$HOME/seos/python.tar.xz" -C "$W"
mv "$W"/cpython-3.12* "$W/env"
PY=$W/env/bin/python3.12
chmod u+x "$PY"
"$PY" -m pip install -q --no-cache-dir --disable-pip-version-check --break-system-packages \
      --only-binary :all: -r "$HOME/seos/requirements.txt"
"$PY" -c "import sys, numpy, scipy, numba, pyvrp, ioh, elkai; print('env ok', sys.version)"
tar czf "$HOME/seos/env.tmp" -C "$W" env
mv "$HOME/seos/env.tmp" "$HOME/seos/env.tar.gz"
ls -l "$HOME/seos/env.tar.gz"
