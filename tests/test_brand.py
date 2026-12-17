"""The Yoraito Labs mark (lockups v2) in the tray and the app icon files."""
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from yoraito_sync.gui.brand import GOLD, INK, PAPER, icon_at  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_the_icon_is_the_mark_on_an_ink_tile():
    img = icon_at(256)
    assert img.size == (256, 256)
    assert img.getpixel((0, 0))[3] == 0                       # rounded corner: transparent
    assert img.getpixel((20, 128))[:3] == INK[:3]              # the tile
    assert img.getpixel((128, 128 - int(38.5 * 2.56)))[:3] == pytest.approx(GOLD[:3], abs=40)  # top of the ring


def test_the_tray_ring_shows_the_status():
    tray = pytest.importorskip("yoraito_sync.gui.tray")
    if not tray.HAS_TRAY:
        pytest.skip("no tray backend here")
    top = (32, 32 - int(38.5 * 0.64))
    running = tray._create_icon_image(64, "running").getpixel(top)[:3]
    error = tray._create_icon_image(64, "error").getpixel(top)[:3]
    assert running != error
    assert tray._create_icon_image(64, "syncing").size == (64, 64)


def test_the_icon_files_ship():
    ico = Image.open(ROOT / "packaging" / "yoraito-sync.ico")
    assert sorted(ico.ico.sizes()) == [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    assert Image.open(ROOT / "extension" / "icon.png").size == (512, 512)
    assets = ROOT / "src" / "yoraito_sync" / "gui" / "assets"
    assert (assets / "sync-lockup.png").exists() and (assets / "icon-64.png").exists()
    assert PAPER[:3] == (0xFA, 0xF8, 0xF3)
