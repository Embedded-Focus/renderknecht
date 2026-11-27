"""Print the TeX Live containers that a list of packages needs.

The image build installs TeX Live from a local repository. This script reads
the pinned texlive.tlpdb, follows the `depend` lines of the given packages,
and prints one line per container: the file name and the SHA-512 from the
database, in the format that `sha512sum --check` reads.

Usage: texlive-containers.py TLPDB ARCH PACKAGE...
"""

import sys
from pathlib import Path


def read_tlpdb(path: Path, arch: str) -> dict[str, tuple[list[str], str | None]]:
    """Return the dependencies and the container checksum of each package.

    :param path: Path to texlive.tlpdb.
    :param arch: TeX Live platform name, for example ``x86_64-linux``. It
        replaces the ``.ARCH`` suffix of binary dependencies.
    :returns: Map from package name to its dependencies and its SHA-512, or
        None for packages without a container.
    """
    packages: dict[str, tuple[list[str], str | None]] = {}
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        lines = block.strip().split("\n")
        if not lines[0].startswith("name "):
            continue
        depends: list[str] = []
        checksum: str | None = None
        for line in lines[1:]:
            if line.startswith("depend "):
                depends.append(line.removeprefix("depend ").replace(".ARCH", f".{arch}"))
            elif line.startswith("containerchecksum "):
                checksum = line.split()[1]
        packages[lines[0].removeprefix("name ")] = (depends, checksum)
    return packages


def resolve(packages: dict[str, tuple[list[str], str | None]], wanted: list[str]) -> list[str]:
    """Return the wanted packages and everything they depend on, sorted.

    :param packages: The map from :func:`read_tlpdb`.
    :param wanted: Package names to install.
    :returns: Sorted package names, including all dependencies.
    :raises SystemExit: if a name is not in the database.
    """
    seen: set[str] = set()
    todo = list(wanted)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        if name not in packages:
            raise SystemExit(f"unknown TeX Live package: {name}")
        seen.add(name)
        todo.extend(packages[name][0])
    return sorted(seen)


def main() -> None:
    """Print ``<sha512>  <container>`` for each container that the packages need."""
    tlpdb, arch, *wanted = sys.argv[1:]
    packages = read_tlpdb(Path(tlpdb), arch)
    for name in resolve(packages, wanted):
        checksum = packages[name][1]
        if checksum:
            print(f"{checksum}  {name}.tar.xz")


if __name__ == "__main__":
    main()
