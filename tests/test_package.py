import discovery_agent


def test_version_is_exposed() -> None:
    assert discovery_agent.__version__ == "0.1.0"
