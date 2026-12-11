"""The experimental 3D avatar. Skipped where moderngl or an OpenGL 3.3 context is missing."""

from __future__ import annotations

import numpy as np
import pytest

from puppetcam.avatars import available_avatars, load_avatar
from puppetcam.params import AvatarParams
from puppetcam.themes import load_theme

pytest.importorskip("moderngl")
from puppetcam.avatars.sprout3d import create_context, is_software  # noqa: E402

try:
    create_context().release()
except RuntimeError as exc:  # pragma: no cover - depends on the machine
    pytest.skip(f"no OpenGL here: {exc}", allow_module_level=True)


@pytest.mark.parametrize("name", ["sprout3d", "sprout3d-soft"])
def test_renders_a_frame_and_moves(name):
    assert name in available_avatars()
    av = load_avatar(name, 320, 180, badge=True)
    a = av.render(AvatarParams(), 1 / 30).copy()
    b = av.render(AvatarParams(yaw=0.8, mouth_open=0.8, smile=1.0, eye_open_r=0.0), 1 / 30)
    assert a.shape == (180, 320, 3) and a.dtype == np.uint8
    assert np.abs(a.astype(int) - b.astype(int)).mean() > 1.0  # the pose changed the picture
    assert av.renderer
    av.close()


def test_every_builtin_theme_renders():
    from puppetcam.themes import builtin_themes

    for name in builtin_themes():
        av = load_avatar("sprout3d", 160, 90, theme=load_theme(name))
        assert av.render(AvatarParams(smile=0.5), 1 / 30).shape == (90, 160, 3)
        av.close()


def test_two_avatars_keep_their_own_context():
    a = load_avatar("sprout3d", 160, 90, badge=False, theme=load_theme("sprout"))
    first = a.render(AvatarParams(), 0.0).copy()
    b = load_avatar("sprout3d", 160, 90, badge=False, theme=load_theme("mint"))
    b.render(AvatarParams(), 0.0)
    assert np.array_equal(a.render(AvatarParams(), 0.0), first)
    a.close()
    b.close()


def test_software_renderer_detection():
    assert is_software("llvmpipe (LLVM 20.1.2, 256 bits)")
    assert not is_software("Apple M2 Pro")
