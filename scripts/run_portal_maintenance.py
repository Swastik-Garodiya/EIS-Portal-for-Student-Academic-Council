"""Run the roster-reset CLI with the live council service's interpreter and environment."""

import os
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    pid = subprocess.check_output(
        ["systemctl", "show", "council-portal.service", "--property=MainPID", "--value"],
        text=True,
    ).strip()
    if not pid.isdecimal() or int(pid) == 0:
        raise SystemExit("Start council-portal.service before running this command.")
    process = Path("/proc") / pid
    try:
        if (process / "cwd").resolve(strict=True) != root:
            raise SystemExit("This checkout is not the live council service's working directory.")
        args = [os.fsdecode(arg) for arg in (process / "cmdline").read_bytes().split(b"\0") if arg]
        environment = dict(
            os.fsdecode(item).split("=", 1)
            for item in (process / "environ").read_bytes().split(b"\0") if b"=" in item
        )
    except OSError:
        raise SystemExit("Run this command as the same operating-system user as council-portal.service.") from None

    if len(args) < 2 or not Path(args[0]).name.startswith("python") or Path(args[1]).name != "app.py":
        raise SystemExit("The council service must be running app.py directly with Python.")
    os.chdir(root)
    os.execvpe(args[0], [args[0], str(root / "app.py"), "reset-council", *sys.argv[1:]], environment)


if __name__ == "__main__":
    main()
