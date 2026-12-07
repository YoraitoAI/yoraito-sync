"""The Claude Desktop extension bundle: manifest, launcher and build spec."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"


def test_manifest_is_a_binary_mcpb_for_both_platforms():
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == "0.4"
    assert manifest["name"] == "yoraito" and manifest["display_name"] == "Yoraito"
    server = manifest["server"]
    assert server["type"] == "binary" and server["entry_point"] == "server/yoraito-sync-mcp"
    assert server["mcp_config"]["platform_overrides"]["win32"]["command"].endswith("yoraito-sync-mcp.exe")
    assert set(manifest["compatibility"]["platforms"]) == {"darwin", "win32"}
    assert manifest["tools_generated"] is True


def test_launcher_serves_the_sync_pack_through_yoraito_mcp():
    launcher = (EXT / "launcher.py").read_text(encoding="utf-8")
    assert "from yoraito_sync.mcp_server import register as register_sync" in launcher
    assert "from yoraito_model_diff.mcp_server import register as register_model_diff" in launcher
    assert 'PackSpec.from_function(\n        "modeldiff", register_model_diff' in launcher
    assert 'PackSpec.from_function(\n        "sync", register_sync' in launcher
    assert 'build_server(loaded).run("stdio")' in launcher


def test_spec_bundles_the_three_packages_and_leaves_the_gui_out():
    spec = (EXT / "yoraito-sync-mcp.spec").read_text(encoding="utf-8")
    for package in ("yoraito_mcp", "yoraito_sync", "yoraito_model_diff", "yoraito_core"):
        assert f'"{package}"' in spec
    assert '"yoraito_sync.gui"' in spec and "excludes" in spec
