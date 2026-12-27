import socket
from pathlib import Path

import pytest
from click.testing import CliRunner

from reelmanch import config
from reelmanch.cli import main


def test_serve_refuses_a_port_in_use(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "web" / "dist").mkdir(parents=True)
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    with socket.create_server(("127.0.0.1", 0)) as running:
        port = running.getsockname()[1]
        result = CliRunner().invoke(main, ["serve", "--port", str(port)])

    assert result.exit_code == 1
    assert "already in use" in result.output
    assert opened == []  # it would have shown the other program's page
