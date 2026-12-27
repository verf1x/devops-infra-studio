"""Use the common VM lifecycle with the orders exercise inside the guest."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux-service/infra"))

import run
import gateway

if __name__ == "__main__":
    run.cli(gateway)
