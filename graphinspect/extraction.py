from __future__ import annotations

import ast
import os
import subprocess
import tokenize
from collections import defaultdict
from importlib.util import resolve_name
from io import BytesIO
from pathlib import Path, PurePosixPath

from .model import Pair, Site, Snapshot

IGNORED = {".git", ".venv", "venv", "__pycache__", "build", "dist", "node_modules"}


def _git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, timeout=60
    )
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def _files(repo: Path, source: PurePosixPath, ref: str | None):
    if ref is not None:
        commit = (
            _git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
            .decode()
            .strip()
        )
        tree = _git(repo, "ls-tree", "-r", "-z", commit, "--", source.as_posix())
        for entry in tree.split(b"\0"):
            if not entry:
                continue
            metadata, name = entry.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            path = PurePosixPath(name.decode("utf-8"))
            if (
                kind == "blob"
                and mode in {"100644", "100755"}
                and path.suffix == ".py"
                and not IGNORED.intersection(path.parts)
            ):
                yield path, _git(repo, "cat-file", "blob", oid)
        return
    root = repo.joinpath(*source.parts)
    if not root.is_dir() or not root.resolve().is_relative_to(repo):
        raise ValueError(
            f"Source root must be a directory inside the repository: {source}"
        )
    for folder, dirs, filenames in os.walk(root, onerror=_raise):
        base = Path(folder)
        dirs[:] = sorted(
            d for d in dirs if d not in IGNORED and not (base / d).is_symlink()
        )
        for filename in sorted(filenames):
            file = base / filename
            if file.suffix == ".py" and file.is_file() and not file.is_symlink():
                yield (
                    PurePosixPath(file.relative_to(repo).as_posix()),
                    file.read_bytes(),
                )


def _raise(error: OSError) -> None:
    raise error


def extract(
    repo: Path,
    policies: dict[Pair, str],
    *,
    source_root: str = ".",
    ref: str | None = None,
) -> Snapshot:
    repo = repo.resolve()
    if not repo.is_dir():
        raise ValueError(f"Repository directory does not exist: {repo}")
    source = PurePosixPath(source_root)
    if (
        source.is_absolute()
        or ".." in source.parts
        or ":" in source_root
        or "\\" in source_root
    ):
        raise ValueError("Source root must be a repository-relative POSIX path")
    modules: dict[str, str] = {}
    sources: dict[str, str] = {}
    trees: dict[str, ast.AST] = {}
    diagnostics = []
    analysis_errors = []
    for path, data in sorted(_files(repo, source, ref)):
        parts = path.relative_to(source).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts or not all(part.isidentifier() for part in parts):
            diagnostics.append(f"{path}: skipped non-importable module path")
            continue
        name = ".".join(parts)
        if name in modules:
            raise ValueError(f"Ambiguous module {name}: {modules[name]} and {path}")
        modules[name] = path.as_posix()
        try:
            encoding, _ = tokenize.detect_encoding(BytesIO(data).readline)
            code = data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
            sources[name] = code
            trees[name] = ast.parse(code, filename=str(path))
        except (SyntaxError, UnicodeError, LookupError) as error:
            analysis_errors.append(f"{path}: {error}")
    if not modules:
        raise ValueError(f"No importable Python modules under {source}")

    edge_sites: dict[Pair, set[Site]] = defaultdict(set)
    for caller, tree in trees.items():
        path = modules[caller]
        package = caller if path.endswith("/__init__.py") else caller.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    try:
                        base = resolve_name("." * node.level + base, package)
                    except ImportError:
                        analysis_errors.append(
                            f"{path}:{node.lineno}: unresolved relative import"
                        )
                        continue
                targets = []
                for alias in node.names:
                    candidate = f"{base}.{alias.name}"
                    targets.append(candidate if candidate in modules else base)
            else:
                continue
            for target in targets:
                if target in modules and target != caller:
                    edge_sites[caller, target].add(Site(path, node.lineno))
    for source_name, target_name in sorted(policies):
        for name in (source_name, target_name):
            if name not in modules:
                diagnostics.append(
                    f"Policy {source_name} → {target_name}: module {name!r} absent"
                )
    edges = {pair: tuple(sorted(sites)) for pair, sites in sorted(edge_sites.items())}
    return Snapshot(
        modules,
        sources,
        edges,
        policies,
        diagnostics=tuple(sorted(set(diagnostics + analysis_errors))),
        analysis_errors=tuple(sorted(set(analysis_errors))),
    )
