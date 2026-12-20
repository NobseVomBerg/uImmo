# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The picture for links to the repository (docs/social-preview.png) fits what GitHub accepts.

The picture is drawn by hand with tools/make_social_preview.py, which needs a browser; the tests
only look at the stored file and at what the tool promises about it."""
import importlib.util
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PICTURE = ROOT / 'docs' / 'social-preview.png'


def tool():
    spec = importlib.util.spec_from_file_location('make_social_preview', ROOT / 'tools' / 'make_social_preview.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_picture_has_the_size_github_recommends():
    """1280 x 640 pixels, a PNG without transparency."""
    assert PICTURE.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    with Image.open(PICTURE) as image:
        assert image.size == (1280, 640)
        assert image.mode in ('RGB', 'P')


def test_the_picture_stays_below_the_upload_limit():
    """GitHub takes pictures below 1 MB."""
    assert 50_000 < PICTURE.stat().st_size < 1_000_000


def test_the_tool_writes_this_file_in_this_size_and_names_this_repository():
    """What the tool draws is what the tests above look at, and the address on it is the repository's."""
    module = tool()
    assert module.TARGET == PICTURE
    assert (module.WIDTH, module.HEIGHT, module.MAX_BYTES) == (1280, 640, 1_000_000)
    assert module.FOOTER.endswith('github.com/NobseVomBerg/uImmo') and 'AGPL-3.0' in module.FOOTER


def test_importing_the_tool_starts_nothing(data_root):
    """Loading the module builds no demo data and starts no browser: that happens only when it is run."""
    tool()
    assert not (data_root / 'clients').exists()
