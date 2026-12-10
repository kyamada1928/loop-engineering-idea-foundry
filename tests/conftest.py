import pytest


@pytest.fixture(autouse=True)
def _isolated_human_decision_authority(tmp_path_factory, monkeypatch):
    """Keep tests off the host kit state root; an absent authority file means Telegram."""
    monkeypatch.setenv("IDEA_FOUNDRY_KIT_STATE_ROOT", str(tmp_path_factory.mktemp("kit-state")))


@pytest.fixture(autouse=True)
def _isolated_runtime_state_root(tmp_path_factory, monkeypatch):
    """Keep tests off the host Production V1 runtime state root."""
    monkeypatch.setenv("IDEA_FOUNDRY_STATE_ROOT", str(tmp_path_factory.mktemp("if-state-root")))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
