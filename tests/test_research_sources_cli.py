import json

from discovery_agent.cli import main


def test_source_status_without_credentials_is_honest_and_noninteractive(capsys, monkeypatch):
    monkeypatch.setattr(
        "webbrowser.open", lambda url: (_ for _ in ()).throw(AssertionError("browser"))
    )
    assert main(["research", "sources", "status"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["europepmc"]["status"] == "configured_not_verified"
    assert result["crossref"]["status"] == "configured_not_verified"
    assert result["openalex"]["status"] in {"access_required", "literature_mcp_extra_missing"}
