"""Policy-aware incremental refresh of the local ContractMesh index."""
from __future__ import annotations

import hashlib
import os
import time
from contextlib import contextmanager
from pathlib import Path

from .index_policy import load_index_policy
from .workspace_manifest import load_workspace_manifest, validate_manifest
from .workspace_paths import workspace_layout


@contextmanager
def build_lock(workspace: Path):
    """Serialize CLI, hook and MCP builders. Closing the descriptor releases the lock."""
    layout = workspace_layout(workspace)
    lock = layout.cache_dir / "index.lock"
    for path in (workspace / ".contractmesh", layout.cache_dir, layout.index_dir,
                 layout.manifest_path, layout.local_index_path, layout.chunks_dir, lock):
        if path.is_symlink():
            raise ValueError(f"Refusing symlink in index output: {path}")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def fingerprint(workspace: Path) -> str:
    manifest = load_workspace_manifest(workspace)
    errors = validate_manifest(workspace, manifest)
    if errors:
        raise ValueError("\n".join(errors))
    policy = load_index_policy(workspace, manifest)
    # Rebuild once to distinguish complete declaration labels from word matches.
    digest = hashlib.sha256(b"contractmesh-sync-v24")

    def record(path: Path) -> None:
        info = path.stat()
        digest.update(os.fsencode(path.relative_to(workspace)) + b"\0")
        digest.update(f"{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_ino}\n".encode())

    for name in ("contractmesh.yml", ".contractmeshignore"):
        path = workspace / name
        if path.is_file():
            record(path)

    def fail(error: OSError) -> None:
        raise error

    # Use the same policy as the builder, independent of Git tracking and staging.
    outputs = {Path(".contractmesh/index"), Path(".contractmesh/cache")}
    for directory, dirs, files in os.walk(workspace, onerror=fail):
        root = Path(directory)
        relative = root.relative_to(workspace)
        dirs[:] = sorted(
            d for d in dirs
            if d != ".git" and relative / d not in outputs
            and policy.may_enter(relative / d, count=False)
        )
        for name in sorted(files):
            if policy.allows(relative / name, count=False):
                path = root / name
                if not path.is_symlink() and path.is_file():
                    record(path)
    return digest.hexdigest()


def sync_index(workspace: Path, *, force: bool = False, quiet: bool = False) -> bool:
    from .workspace_search import _run_build, index_status

    layout = workspace_layout(workspace)
    stamp = layout.cache_dir / "sync.sha256"
    with build_lock(workspace):
        if stamp.is_symlink():
            raise ValueError(f"Refusing symlink: {stamp}")
        before = fingerprint(workspace)
        if (not force and stamp.is_file() and stamp.read_bytes() == before.encode()
                and layout.manifest_path.is_file() and layout.local_index_path.is_file()
                and 0 <= time.time() - layout.manifest_path.stat().st_mtime < 86400):
            try:
                status = index_status(workspace)
                if not status["missing_chunks_count"] and not status["chunk_path_collisions"]:
                    return False
            except (ValueError, KeyError, TypeError, AttributeError):
                pass  # Invalid cached JSON. Rebuild from source.
        stamp.unlink(missing_ok=True)
        _run_build(workspace, quiet=quiet)
        status = index_status(workspace)
        if (not layout.local_index_path.is_file() or status["missing_chunks_count"]
                or status["chunk_path_collisions"]):
            raise ValueError("Incomplete index. Run contractmesh sync --force.")
        if fingerprint(workspace) != before:
            raise ValueError("Workspace changed during indexing. Run contractmesh sync again.")
        stamp.write_text(before, encoding="ascii")
        return True
