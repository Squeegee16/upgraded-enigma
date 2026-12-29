"""Preparing pictures to send with QSSTV."""

import pytest
from PIL import Image

from plugins.implementations.qsstv.qsstv_manager import QSStvManager


@pytest.mark.parametrize('mode, size', [
    ('Martin M1', (320, 256)), ('PD-120', (640, 496)),
    (None, (1000, 500))])
def test_picture_is_resized_for_the_mode(tmp_path, mode, size):
    picture = tmp_path / 'photo.png'
    Image.new('RGB', (1000, 500), 'red').save(picture)
    manager = QSStvManager(str(tmp_path / 'qsstv'))
    manager.qsstv_tx_dir = str(tmp_path / 'tx')
    (tmp_path / 'tx').mkdir()

    done, message, path = manager.prepare_tx_image(str(picture), mode)
    assert done, message
    with Image.open(path) as result:
        assert result.size == size
