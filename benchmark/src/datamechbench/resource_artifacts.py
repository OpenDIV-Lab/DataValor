"""Small shared integrity helpers for the fresh external-resource studies."""

import hashlib
import importlib.metadata
import json
import platform
from pathlib import Path


def sha256(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal_artifacts(output: Path, sources):
    sources = [Path(__file__), *map(Path, sources)]
    snapshots = output / "source_snapshot"
    snapshots.mkdir(exist_ok=True)
    source_index = []
    for index, path in enumerate(sources):
        target = snapshots / f"{index:02d}-{path.name}"
        target.write_bytes(path.read_bytes())
        source_index.append(
            dict(
                original_path=str(path),
                snapshot=str(target.relative_to(output)),
                sha256=sha256(path),
            )
        )
    packages = {
        m: importlib.metadata.version(m) for m in ["numpy", "scipy", "scikit-learn", "PyYAML"]
    }
    for name in ["apricot-select", "numba", "tqdm", "matplotlib"]:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    environment = {
        "python": platform.python_version(),
        "packages": packages,
        "source_snapshots": source_index,
        "source_hashes": {str(p): sha256(p) for p in sources},
    }
    (output / "provenance.json").write_text(
        json.dumps(environment, sort_keys=True, indent=2) + "\n"
    )
    inventory = {
        str(p.relative_to(output)): sha256(p)
        for p in sorted(output.rglob("*"))
        if p.is_file() and p.name != "artifact_manifest.json"
    }
    (output / "artifact_manifest.json").write_text(
        json.dumps(inventory, sort_keys=True, indent=2) + "\n"
    )


def verify_inventory(output: Path, required):
    inventory = json.loads((output / "artifact_manifest.json").read_text())
    errors = []
    if not set(required) <= set(inventory):
        errors.append("incomplete_inventory")
    actual = {
        str(p.relative_to(output))
        for p in output.rglob("*")
        if p.is_file() and p.name != "artifact_manifest.json"
    }
    if actual != set(inventory):
        errors.append("extra_or_missing_files")
    for name, digest in inventory.items():
        p = Path(name)
        if (
            p.is_absolute()
            or ".." in p.parts
            or not (output / p).is_file()
            or sha256(output / p) != digest
        ):
            errors.append(("file", name))
    return errors
