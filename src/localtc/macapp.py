"""What LocalTC.app runs (its launcher, ``installer/mac/launcher.c``): the app, or with arguments the ``localtc`` command
(``LocalTC.app/Contents/MacOS/LocalTC --version``)."""

import sys


def main() -> int:
    from localtc.ui import main as app
    from localtc.ui import use_project_folder

    use_project_folder()
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]  # (the Finder's own)
    if not args:
        return app()
    from localtc.cli import main as cli

    return cli(args)


if __name__ == "__main__":
    raise SystemExit(main())
