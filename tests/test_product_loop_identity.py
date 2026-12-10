from pathlib import Path

import pytest

from scripts.product_loop_identity import (
    canonical_product_loop_identity,
    is_product_loop_source_system,
    resolve_product_loop_identity,
    resolve_product_loop_state_root,
)


def test_canonical_identity_contains_role_repo_and_github_identity():
    identity = canonical_product_loop_identity()

    assert identity.architecture_role == "product_loop"
    assert identity.repo_key == "loop-engineering-product"
    assert identity.github_repo == "kyamada1928/loop-idea-foundry"


@pytest.mark.parametrize(
    "legacy_value",
    ["idea-foundry", "kyamada1928/idea-foundry", "kyamada1928/loop-engineering-product"],
)
def test_legacy_identity_resolves_to_canonical_identity(legacy_value):
    resolved = resolve_product_loop_identity(legacy_value)

    assert resolved.repo_key == "loop-engineering-product"
    assert resolved.github_repo == "kyamada1928/loop-idea-foundry"
    assert "idea-foundry" in resolved.legacy_aliases
    assert "kyamada1928/loop-engineering-product" in resolved.legacy_github_repos


@pytest.mark.parametrize("value", ["kyamada1928/loop-idea-foundry", "loop-idea-foundry", "loop-engineering-product"])
def test_canonical_github_identity_resolves_to_canonical_identity(value):
    resolved = resolve_product_loop_identity(value)

    assert resolved.repo_key == "loop-engineering-product"


def test_canonical_identity_resolution_is_deterministic():
    assert resolve_product_loop_identity("loop-engineering-product") == resolve_product_loop_identity(
        "loop-engineering-product"
    )


def test_unknown_identity_fails_closed():
    with pytest.raises(ValueError, match="unknown Product Loop identity"):
        resolve_product_loop_identity("untrusted-product")


def test_historical_source_system_values_are_accepted_without_rewriting():
    assert is_product_loop_source_system("idea-foundry") is True
    assert is_product_loop_source_system("loop-engineering-product") is True
    assert is_product_loop_source_system("loop-idea-foundry") is True
    assert is_product_loop_source_system("kyamada1928/loop-idea-foundry") is False
    assert is_product_loop_source_system("kyamada1928/idea-foundry") is False
    assert is_product_loop_source_system("kyamada1928/loop-engineering-product") is False
    assert is_product_loop_source_system("untrusted-product") is False
    assert is_product_loop_source_system({"source_system": "idea-foundry"}) is False


def test_legacy_state_root_remains_the_compatibility_root(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("IDEA_FOUNDRY_STATE_ROOT", raising=False)
    monkeypatch.delenv("LOOP_ENGINEERING_PRODUCT_STATE_ROOT", raising=False)

    assert resolve_product_loop_state_root() == tmp_path / ".local" / "state" / "idea-foundry" / "production-v1"


def test_explicit_compatibility_state_root_is_supported(monkeypatch, tmp_path):
    explicit = tmp_path / "state-root"
    monkeypatch.setenv("LOOP_ENGINEERING_PRODUCT_STATE_ROOT", str(explicit))

    assert resolve_product_loop_state_root() == explicit / "production-v1"
