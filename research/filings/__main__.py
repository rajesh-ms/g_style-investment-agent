import argparse
from pathlib import Path

from . import InvalidSet, import_set


def main():
    parser = argparse.ArgumentParser(description="Import reviewed filings without network access.")
    parser.add_argument("command", choices=["import"])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(import_set(args.manifest, args.archive))
    except InvalidSet as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
