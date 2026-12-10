import json
from pathlib import Path


DEFAULT_FLEET_REGISTRY_PATH = Path.home() / ".config/koki-agent-kit/fleet-registry.json"
FLEET_STATES = {"DISCOVERED", "ONBOARDING", "ACTIVE", "BLOCKED", "DISABLED"}


class FleetRegistryError(ValueError):
    pass


def _parse_owner_repo(repository):
    if not isinstance(repository, str) or repository.count("/") != 1:
        raise FleetRegistryError("malformed repository identity")
    owner, repo = repository.split("/", 1)
    if not owner or not repo:
        raise FleetRegistryError("malformed repository identity")
    return f"{owner}/{repo}"


def load_fleet_repositories(registry_path=DEFAULT_FLEET_REGISTRY_PATH):
    try:
        registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FleetRegistryError("Fleet registry not found") from exc
    except json.JSONDecodeError as exc:
        raise FleetRegistryError("Fleet registry is corrupted JSON") from exc

    if not isinstance(registry, dict) or registry.get("schemaVersion") != 1 or not isinstance(registry.get("repositories"), list):
        raise FleetRegistryError("malformed Fleet registry")

    repositories = []
    for item in registry["repositories"]:
        if not isinstance(item, dict):
            raise FleetRegistryError("malformed Fleet repository record")
        identity = item.get("identity")
        owner = item.get("owner")
        repo = item.get("repo")
        state = item.get("state")
        if state not in FLEET_STATES:
            raise FleetRegistryError("malformed Fleet repository state")
        if not identity or not owner or not repo or identity != f"{owner}/{repo}":
            raise FleetRegistryError("malformed Fleet repository identity")
        repositories.append(dict(item))
    return repositories


def load_matching_fleet_repository(repository, *, registry_path=DEFAULT_FLEET_REGISTRY_PATH):
    expected = _parse_owner_repo(repository)
    matches = [item for item in load_fleet_repositories(registry_path) if item["identity"] == expected]
    if len(matches) > 1:
        raise FleetRegistryError("ambiguous Fleet repository identity")
    if not matches:
        raise FleetRegistryError("Fleet repository not found")
    return matches[0]
