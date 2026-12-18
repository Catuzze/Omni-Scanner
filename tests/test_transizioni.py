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


@pytest.mark.parametrize("reduced", [True, False])
def test_selezione_laterale(app, tmp_path, monkeypatch, reduced):
    monkeypatch.setattr("frontend.theme._windows_animations_off", lambda: reduced)
    ctx = open_window(tmp_path, monkeypatch)
    try:
        assert until(lambda: ctx.win.property("pagesStarted"))
        go(ctx, 1)
        pill, = visible(ctx, "pagePill")
        nav, = visible(ctx, "navList")
        assert until(lambda: pill.property("row") == 0)
        nav.setProperty("currentIndex", 2)
        assert pill.property("row") == 0
        go(ctx, 5)
        if reduced:
            assert pill.property("row") == 4
        else:
            assert until(lambda: 0 < pill.property("row") < 4)
        go(ctx, 3)
        assert until(lambda: pill.property("row") == 2)
        assert pill.y() == nav.property("originY") + 2 * (pill.height() + nav.property("spacing"))
        go(ctx, 0)
        assert not pill.isVisible()
    finally:
        close_window(ctx)
