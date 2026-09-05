#!/usr/bin/env python3
"""Sync official models from models_cache.json into codex-router-models.json."""
import json, sys, os

OFFICIAL_CACHE = os.path.expanduser("~/.codex/models_cache.json")
ROUTER_FILE = os.path.expanduser("~/.codex/codex-router-models.json")

CUSTOM_PREFIXES = os.environ.get("CODEX_MODEL_ROUTER_CUSTOM_PREFIXES", "custom-").split(",")


def is_custom(slug):
    return any(slug.startswith(p) for p in CUSTOM_PREFIXES)

def main():
    with open(OFFICIAL_CACHE) as f:
        cache = json.load(f)
    with open(ROUTER_FILE) as f:
        router = json.load(f)

    cache_models = {m["slug"]: m for m in cache.get("models", []) if not is_custom(m["slug"])}
    router_models = {m["slug"]: m for m in router.get("models", [])}
    custom_models = {m["slug"]: m for m in router.get("models", []) if is_custom(m["slug"])}

    # Merge: official models from cache + custom models from router
    merged = list(cache_models.values()) + list(custom_models.values())

    # Sort: official by priority, then custom
    merged.sort(key=lambda m: (is_custom(m["slug"]), m.get("priority", 99)))

    current_slugs = set(m["slug"] for m in router.get("models", []))
    merged_slugs = set(m["slug"] for m in merged)

    if merged != router.get("models", []):
        import shutil, tempfile
        backup = ROUTER_FILE + ".bak-sync-" + __import__("time").strftime("%Y%m%d-%H%M%S")
        try:
            shutil.copy2(ROUTER_FILE, backup)
        except OSError:
            pass  # sandbox or perms; skip backup rather than fail
        router["models"] = merged
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(ROUTER_FILE), suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(router, f, indent=2, ensure_ascii=False)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, ROUTER_FILE)
        added = merged_slugs - current_slugs
        removed = current_slugs - merged_slugs
        print(f"synced: {len(merged)} models (official {len(cache_models)}, custom {len(custom_models)})")
        if added: print(f"  added: {sorted(added)}")
        if removed: print(f"  removed: {sorted(removed)}")
    else:
        print(f"no change: {len(merged)} models")

if __name__ == "__main__":
    main()
