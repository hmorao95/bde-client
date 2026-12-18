"""
This module is the module entry point, so that ``python -m bde`` works.

Delegates to :func:`bde.cli.cli`, the Fire-generated command line, as the
``bde`` command installed by the package does.
"""

from bde.cli import cli  # For the console-script entry point

if __name__ == "__main__":
    cli()
