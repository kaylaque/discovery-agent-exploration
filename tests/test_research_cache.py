from discovery_agent.research_store import cache_key


def test_cache_keys_include_source_snapshot_and_input_hashes():
    args = {"query": "PCR", "source": "europepmc"}
    base = cache_key("literature.search", args, ["a" * 64], "v1", "b" * 64)
    assert base == cache_key(
        "literature.search", dict(reversed(list(args.items()))), ["a" * 64], "v1", "b" * 64
    )
    assert base != cache_key("literature.search", args, ["a" * 64], "v1", "c" * 64)
    assert base != cache_key("literature.search", args, ["d" * 64], "v1", "b" * 64)
