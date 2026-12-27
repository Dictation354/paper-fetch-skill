from paper_fetch.cli import commands, parser


def test_presets_fill_only_omitted_cli_options():
    for preset in ("temporary_read", "archive"):
        raw = ["fetch", "--query", "paper", "--preset", preset]
        command = parser.parse_cli_command(raw)
        assert isinstance(command, commands.SingleFetchCommand)
        options = command.options
        assert options.asset_profile == "none" and options.artifact_mode == "none"
        assert options.max_tokens == "full_text" and options.include_refs == "all"
    raw = [
        "fetch",
        "--query",
        "paper",
        "--asset-profile",
        "body",
        "--artifact-mode",
        "all",
        "--max-tokens",
        "42",
    ]
    command = parser.parse_cli_command(raw)
    assert isinstance(command, commands.SingleFetchCommand)
    options = command.options
    assert (options.asset_profile, options.artifact_mode, options.max_tokens) == (
        "body",
        "all",
        42,
    )


def test_supplementary_presets_default_to_downloads_and_preserve_explicit_options():
    for preset in ("temporary_read", "archive"):
        for flags, expected in [
            ([], ("all", "markdown-assets")),
            (["--asset-profile=none"], ("none", "markdown-assets")),
            (["--artifact-mode=none"], ("all", "none")),
            (["--asset-profile=body", "--artifact-mode=all"], ("body", "all")),
        ]:
            raw = [
                "fetch",
                "--query=x",
                "--target=supplementary",
                "--preset",
                preset,
                *flags,
            ]
            command = parser.parse_cli_command(raw)
            assert isinstance(command, commands.SingleFetchCommand)
            options = command.options
            assert (options.asset_profile, options.artifact_mode) == expected


def test_retired_preset_is_rejected():
    import pytest

    with pytest.raises(SystemExit):
        parser.parse_cli_command(
            ["fetch", "--query", "paper", "--preset", "cacheable_read"]
        )
