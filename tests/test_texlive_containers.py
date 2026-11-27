import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "docker" / "texlive-containers.py"
_SPEC = importlib.util.spec_from_file_location("texlive_containers", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
texlive_containers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(texlive_containers)


def _write_tlpdb(tmp_path: Path, blocks: list[str]) -> Path:
    """Write a fake texlive.tlpdb from package blocks.

    :param tmp_path: Directory that receives the file.
    :param blocks: One string per package: a ``name <pkg>`` line followed by
        ``depend <x>`` and ``containerchecksum <hex>`` lines.
    :returns: Path to the written database.
    """
    path = tmp_path / "texlive.tlpdb"
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return path


def test_resolve_follows_dependencies_recursively(tmp_path: Path) -> None:
    """resolve() returns the wanted package and every package it depends on."""
    path = _write_tlpdb(
        tmp_path,
        [
            "name a\ndepend b\ncontainerchecksum " + "a" * 128,
            "name b\ndepend c\ncontainerchecksum " + "b" * 128,
            "name c\ncontainerchecksum " + "c" * 128,
        ],
    )
    packages = texlive_containers.read_tlpdb(path, "x86_64-linux")
    assert texlive_containers.resolve(packages, ["a"]) == ["a", "b", "c"]


def test_read_tlpdb_replaces_arch_suffix(tmp_path: Path) -> None:
    """read_tlpdb() replaces the .ARCH suffix of binary dependencies."""
    path = _write_tlpdb(tmp_path, ["name a\ndepend a.ARCH"])
    packages = texlive_containers.read_tlpdb(path, "x86_64-linux")
    assert packages["a"][0] == ["a.x86_64-linux"]


def test_resolve_rejects_unknown_package(tmp_path: Path) -> None:
    """resolve() stops with SystemExit for a name that is not in the database."""
    path = _write_tlpdb(tmp_path, ["name a"])
    packages = texlive_containers.read_tlpdb(path, "x86_64-linux")
    with pytest.raises(SystemExit):
        texlive_containers.resolve(packages, ["missing"])


def test_main_skips_packages_without_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """main() prints nothing for packages without a container archive."""
    path = _write_tlpdb(
        tmp_path,
        ["name a\ndepend b\ncontainerchecksum " + "a" * 128, "name b"],
    )
    monkeypatch.setattr(sys, "argv", ["texlive-containers.py", str(path), "x86_64-linux", "a"])
    texlive_containers.main()
    out = capsys.readouterr().out
    assert out == f"{'a' * 128}  a.tar.xz\n"
