import pytest

from placeprobe import __version__
from placeprobe.cli import main


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exited:
        main(["--version"])

    assert exited.value.code == 0
    assert capsys.readouterr().out == f"placeprobe {__version__}\n"
