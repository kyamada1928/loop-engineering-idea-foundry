"""Product Loop identity compatibility contract.

This module separates the future architecture identity from the legacy
repository name and the legacy runtime state directory. It does not rewrite
historical records or change the current runtime configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class ProductLoopIdentity:
    architecture_role: str
    repo_key: str
    github_repo: str
    legacy_aliases: tuple[str, ...]
    legacy_github_repos: tuple[str, ...]
    legacy_state_directory: str


# repo_key stays "loop-engineering-product" across GitHub renames: koki-agent-kit keys
# the Fleet registry, repo map, Discord routes and worktree paths on it.
# github_repo follows the current GitHub name; earlier names stay accepted.
_CANONICAL = ProductLoopIdentity(
    architecture_role="product_loop",
    repo_key="loop-engineering-product",
    github_repo="kyamada1928/loop-idea-foundry",
    legacy_aliases=("idea-foundry",),
    legacy_github_repos=("kyamada1928/loop-engineering-product", "kyamada1928/idea-foundry"),
    legacy_state_directory="idea-foundry",
)

# The current GitHub repository name, accepted as a repo key alias (as koki-agent-kit does).
_CURRENT_NAME_ALIAS = _CANONICAL.github_repo.split("/", 1)[1]


def canonical_product_loop_identity() -> ProductLoopIdentity:
    """Return the immutable canonical Product Loop identity."""

    return _CANONICAL


def resolve_product_loop_identity(value: str) -> ProductLoopIdentity:
    """Resolve a canonical or legacy identity to the canonical identity.

    Unknown values fail closed so an unrelated repository cannot be treated as
    the Product Loop by accident.
    """

    if not isinstance(value, str) or not value:
        raise ValueError("unknown Product Loop identity: value must be a non-empty string")

    known = {
        _CANONICAL.repo_key,
        _CURRENT_NAME_ALIAS,
        *_CANONICAL.legacy_aliases,
        _CANONICAL.github_repo,
        *_CANONICAL.legacy_github_repos,
    }
    if value not in known:
        raise ValueError(f"unknown Product Loop identity: {value}")
    return _CANONICAL


def is_product_loop_source_system(value: str) -> bool:
    """Return whether a source-system value belongs to this Product Loop.

    Historical ``idea-foundry`` values remain valid and are not rewritten.
    """

    return isinstance(value, str) and value in {_CANONICAL.repo_key, _CURRENT_NAME_ALIAS, *_CANONICAL.legacy_aliases}


def resolve_product_loop_state_root(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the compatibility state root without renaming existing state.

    The new environment variable is opt-in for future cutover and has the
    same base-directory semantics as the existing ``IDEA_FOUNDRY_STATE_ROOT``
    variable. The default directory intentionally remains
    ``idea-foundry/production-v1``.
    """

    values = os.environ if env is None else env
    explicit = values.get("LOOP_ENGINEERING_PRODUCT_STATE_ROOT") or values.get("IDEA_FOUNDRY_STATE_ROOT")
    if explicit:
        return Path(explicit).expanduser() / "production-v1"

    xdg_state_home = values.get("XDG_STATE_HOME")
    if xdg_state_home:
        return Path(xdg_state_home).expanduser() / _CANONICAL.legacy_state_directory / "production-v1"

    home = Path(values.get("HOME") or Path.home()).expanduser()
    return home / ".local" / "state" / _CANONICAL.legacy_state_directory / "production-v1"
