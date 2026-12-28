"""
Tests for module discovery, loading and execution in clixon.modules.
"""

from types import SimpleNamespace

import pytest

import clixon.modules as modules_mod
from clixon.exceptions import ModuleError
from clixon.modules import find_modules, load_modules, run_hooks, run_modules

GOOD = "SERVICE = 'good'\ndef setup(root, logger, instance=None, diff=False):\n    pass\n"
NO_SERVICE = "def setup(root, logger, instance=None, diff=False):\n    pass\n"
NO_SETUP = "SERVICE = 'nosetup'\n"
BROKEN = "raise RuntimeError('boom')\n"


class FakeClixon:
    """Stand-in for Clixon used as a context manager."""

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_root(self, **kwargs):
        return "ROOT"


@pytest.fixture
def fake_clixon(monkeypatch):
    monkeypatch.setattr(modules_mod, "Clixon", FakeClixon)


def make_module(service="svc", **funcs):
    calls = []

    def recorder(name):
        def f(root, logger, **kwargs):
            calls.append((name, root, kwargs))

        return f

    attrs = {"SERVICE": service}
    for name in funcs:
        attrs[name] = recorder(name)

    return SimpleNamespace(**attrs), calls


def test_find_modules_skips_non_python_and_temp_files(tmp_path):
    (tmp_path / "a.py").write_text(GOOD)
    (tmp_path / "b.txt").write_text("x")
    (tmp_path / "#c.py").write_text(GOOD)
    (tmp_path / "d.py~").write_text(GOOD)

    found = find_modules(str(tmp_path))

    assert found == [f"{tmp_path}/a.py"]


def test_find_modules_empty(tmp_path):
    assert find_modules(str(tmp_path)) == []


def test_load_modules(tmp_path):
    (tmp_path / "good_mod.py").write_text(GOOD)
    (tmp_path / "no_service_mod.py").write_text(NO_SERVICE)
    (tmp_path / "no_setup_mod.py").write_text(NO_SETUP)

    loaded = load_modules(str(tmp_path), "")

    assert [m.SERVICE for m in loaded] == ["good"]


def test_load_modules_filter(tmp_path):
    (tmp_path / "filtered_mod.py").write_text(GOOD)

    assert load_modules(str(tmp_path), "filtered_mod") == []


def test_load_modules_raises_on_broken_module(tmp_path):
    (tmp_path / "broken_mod.py").write_text(BROKEN)

    with pytest.raises(RuntimeError):
        load_modules(str(tmp_path), "")


def test_run_modules_no_modules(fake_clixon):
    assert run_modules(None, [], "svc", "inst") is None


def test_run_modules_runs_matching_service_only(fake_clixon):
    mod, calls = make_module("svc", setup=True)
    other, other_calls = make_module("other", setup=True)

    run_modules(None, [mod, other], "svc", "inst", True)

    assert calls == [("setup", "ROOT", {"instance": "inst", "diff": True})]
    assert other_calls == []


def test_run_modules_without_service_runs_all(fake_clixon):
    mod, calls = make_module("svc", setup=True)
    other, other_calls = make_module("other", setup=True)

    run_modules(None, [mod, other], None, None)

    assert len(calls) == 1 and len(other_calls) == 1


def test_run_modules_wraps_exception(fake_clixon):
    def setup(root, logger, **kwargs):
        raise ValueError("bad")

    mod = SimpleNamespace(SERVICE="svc", setup=setup)

    with pytest.raises(ModuleError):
        run_modules(None, [mod], "svc", "inst")


def test_run_hooks_no_modules(fake_clixon):
    assert run_hooks(None, [], "svc", "inst", False, "pre-commit") is None


def test_run_hooks_no_hooks_defined(fake_clixon):
    mod, calls = make_module("svc", setup=True)

    run_hooks(None, [mod], "svc", "inst", False, "pre-commit")

    assert calls == []


@pytest.mark.parametrize(
    "result,hook",
    [
        ("pre-commit", "setup_pre_commit"),
        ("SUCCESS", "setup_post_commit"),
        ("FAILED", "setup_post_commit_failed"),
    ],
)
def test_run_hooks_dispatch(fake_clixon, result, hook):
    mod, calls = make_module(
        "svc", setup_pre_commit=1, setup_post_commit=1, setup_post_commit_failed=1
    )

    run_hooks(None, [mod], "svc", "inst", False, result)

    assert [c[0] for c in calls] == [hook]
    assert calls[0][1] == "ROOT"
    assert calls[0][2]["instance"] == "inst"


def test_run_hooks_wraps_exception(fake_clixon):
    def hook(root, logger, **kwargs):
        raise ValueError("bad")

    mod = SimpleNamespace(SERVICE="svc", setup_pre_commit=hook)

    with pytest.raises(ModuleError):
        run_hooks(None, [mod], "svc", "inst", False, "pre-commit")
