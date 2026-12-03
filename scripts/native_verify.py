"""Build, measure, compare the deployed kernels and run the socket-backed episode."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    subprocess.run(["make","-C",str(ROOT/"native"),"all"],check=True)
    for script in ("native_measure.py","socket_integration.py"):
        subprocess.run([sys.executable,str(ROOT/"scripts"/script)],check=True)


if __name__ == "__main__":
    main()
