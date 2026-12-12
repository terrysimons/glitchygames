"""Run the Mascot demo as ``python -m mascot_demo``, as its console script runs it.

A package's ``__init__`` never runs as ``__main__``, so the run-as-a-script entry lives here.
"""

from mascot_demo import main

if __name__ == '__main__':
    main()
