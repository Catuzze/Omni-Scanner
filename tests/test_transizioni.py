"""Transizioni della navigazione nella finestra principale."""
import pytest

from tests.finestra import close_window, go, open_window, until, visible
from tests.test_backend_e2e import app  # noqa: F401


@pytest.mark.parametrize("reduced", [True, False])
def test_cambi_rapidi(app, tmp_path, monkeypatch, reduced):
    monkeypatch.setattr("frontend.theme._windows_animations_off", lambda: reduced)
    ctx = open_window(tmp_path, monkeypatch)
    try:
        assert until(lambda: ctx.win.property("pagesStarted"))
        stack, = visible(ctx, "mainPageStack")
        go(ctx, 2)
        go(ctx, 3)
        go(ctx, 1)
        assert stack.property("currentIndex") == 1
        if reduced:
            assert stack.opacity() == 1
        else:
            assert stack.opacity() < 1
            assert until(lambda: stack.opacity() == 1)
        go(ctx, 1)
        assert stack.opacity() == 1
    finally:
        close_window(ctx)
