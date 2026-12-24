import os, sys

if not __package__:  # started as "python path/to/voxtop"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from voxtop.cli import main

if __name__ == "__main__":
    sys.exit(main())
