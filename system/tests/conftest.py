"""Local tests run trusted code without the sandbox; the Slurm test job sets bwrap."""
import os

os.environ.setdefault("SEOS_SANDBOX", "none")
