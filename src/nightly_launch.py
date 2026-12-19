"""launchd entry point for the nightly job.

macOS privacy rules block /bin/bash started by launchd from reading ~/Documents, but this
project's Python is allowed (the hourly archiver uses it), and children inherit that access.
So launchd starts this script, which runs src/nightly.sh.
"""
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.exit(subprocess.call(["/bin/bash", os.path.join(here, "nightly.sh")], cwd=os.path.dirname(here)))
