"""Export a portable checkpoint without binaries.

This used to be a second, divergent implementation of play.package:
both wrote root.parent/(root.name + '-' + name + '.zip') while
including different file sets, so whichever ran last silently
overwrote the other's export (E-21).  There is now one packaging
implementation -- play.package -- and this script only delegates
to it, keeping the standalone entry point.
"""
import sys
from pathlib import Path

import play

if __name__ == '__main__':
    root = Path(sys.argv[1] if len(sys.argv) > 1 else 'run')
    play.package(root)
