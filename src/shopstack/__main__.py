"""Allow running the CLI with ``python -m shopstack``."""

from shopstack.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
