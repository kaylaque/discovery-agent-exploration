import pytest


def test_pilot_dispatch_preserves_arguments(monkeypatch):
    from discovery_agent import cli, pilot

    monkeypatch.setattr(pilot, "main", lambda args: args)
    assert cli.main(["dummy-init", "--root", "example"]) == ["dummy-init", "--root", "example"]


def test_empty_director_plan_is_invalid():
    from discovery_agent.contracts import validate_role_result

    with pytest.raises(ValueError):
        validate_role_result("director", {"schema_version": 1, "tasks": []})
