#!/bin/bash
#SBATCH -J seos-test
#SBATCH -p ei-compute
#SBATCH -C epyc
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -t 00:20:00
#SBATCH -o seos/logs/test_%j.out
W=$(mktemp -d /tmp/seos_test.XXXXXX)
trap 'rm -rf "$W"' EXIT
tar xzf "$HOME/seos/env.tar.gz" -C "$W"
tar xf "$HOME/seos/tests.tar" -C "$W"
export SEOS_ENV=$W/env SEOS_SANDBOX=bwrap PYTHONWARNINGS=ignore PYTHONPATH=$W
cd "$W"
"$SEOS_ENV/bin/python3.12" -m pytest -q -s -p no:cacheprovider tests/test_sandbox_hpc.py tests/test_worker.py
