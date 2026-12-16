"""Bounded read-only tools over a repository's active index."""

from __future__ import annotations

import json
import tomllib
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, Protocol

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import Repository, SourceFile
from app.rag.file_filter import should_index
from app.rag.retrieval import RetrievedChunk
from app.services.repositories import RepositoryService

MAX_SEARCH_RESULTS = 6
MAX_SEARCH_BYTES = 8192
MAX_SEARCH_LINES = 80
MAX_FILE_LINES = 200
MAX_FILE_BYTES = 8192
MAX_DIRECTORY_ENTRIES = 100
MAX_DIRECTORY_BYTES = 8192
MAX_MANIFEST_BYTES = 32768
MAX_MANIFESTS = 10
MAX_DEPENDENCIES = 100
MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt")


class ChunkRetriever(Protocol):
    def retrieve(
        self, repository_id: uuid.UUID, question: str, limit: int = 6,
    ) -> list[RetrievedChunk]: ...


@dataclass(frozen=True)
class SearchResult:
    path: str
    content: str
    start_line: int
    end_line: int
    commit_sha: str
    score: float | None
    truncated: bool = False


@dataclass(frozen=True)
class FileResult:
    path: str
    content: str
    start_line: int
    end_line: int
    commit_sha: str
    truncated: bool


class DirectoryResult(BaseModel):
    path: str
    files: list[str]
    directories: list[str]
    truncated: bool
    present: bool
    repository_id: str
    commit_sha: str
    index_version: str


@dataclass(frozen=True)
class DependencyManifest:
    path: str
    commit_sha: str
    dependencies: list[str]
    development_dependencies: list[str]
    optional_dependencies: dict[str, list[str]]
    build_requirements: list[str]
    runtime_declaration: Literal["declared", "declared_empty", "not_declared"]
    truncated: bool


@dataclass(frozen=True)
class DependenciesResult:
    manifests: list[DependencyManifest]
    unavailable: dict[str, str]
    truncated: bool = False


def _bounded_content(content: str, max_bytes: int) -> tuple[str, bool]:
    encoded = content.encode("utf-8")
    if len(encoded) <= max_bytes:
        return content, False
    return encoded[:max_bytes].decode("utf-8", errors="ignore"), True


@dataclass(frozen=True)
class ParsedDependencies:
    runtime: list[str]
    development: list[str]
    optional: dict[str, list[str]]
    build: list[str]
    runtime_declaration: Literal["declared", "declared_empty", "not_declared"]


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        raise TypeError("Dependency declaration must be a list")
    return [item for item in value if isinstance(item, str)]


def _package_group(data: dict, name: str) -> list[str]:
    values = data.get(name, {})
    if not isinstance(values, dict):
        raise TypeError("Dependency group must be an object")
    return [f"{key} {value}" for key, value in values.items()
            if isinstance(key, str) and isinstance(value, str)]


def _manifest_dependencies(path: str, content: str) -> ParsedDependencies:
    if PurePosixPath(path).name == "pyproject.toml":
        data = tomllib.loads(content)
        project = data.get("project", {})
        if not isinstance(project, dict):
            raise ValueError("Invalid project metadata")
        runtime = _string_list(project.get("dependencies", []))
        optional = project.get("optional-dependencies", {})
        groups = data.get("dependency-groups", {})
        hatch = data.get("tool", {}).get("hatch", {}).get("envs", {})
        if not isinstance(optional, dict) or not isinstance(groups, dict) or not isinstance(hatch, dict):
            raise ValueError("Invalid dependency groups")
        development = [item for values in groups.values() for item in _string_list(values)]
        for environment in hatch.values():
            if isinstance(environment, dict):
                development.extend(_string_list(environment.get("dependencies", [])))
                development.extend(_string_list(environment.get("extra-dependencies", [])))
        build = data.get("build-system", {})
        if not isinstance(build, dict):
            raise ValueError("Invalid build metadata")
        return ParsedDependencies(
            runtime, development,
            {name: _string_list(values) for name, values in optional.items()},
            _string_list(build.get("requires", [])),
            "not_declared" if "dependencies" not in project else (
                "declared" if runtime else "declared_empty"
            ),
        )
    if PurePosixPath(path).name == "package.json":
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("Invalid package metadata")
        runtime = _package_group(data, "dependencies")
        return ParsedDependencies(
            runtime, _package_group(data, "devDependencies"),
            {"optional": _package_group(data, "optionalDependencies"),
             "peer": _package_group(data, "peerDependencies")},
            [],
            "not_declared" if "dependencies" not in data else (
                "declared" if runtime else "declared_empty"
            ),
        )
    runtime = [
        line.strip() for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return ParsedDependencies(runtime, [], {}, [], "declared" if runtime else "declared_empty")


class RepositoryToolService:
    """Expose indexed source data without writing or fetching from GitHub."""

    def __init__(self, session: Session, retriever: ChunkRetriever) -> None:
        self._session = session
        self._retriever = retriever
        self._repositories = RepositoryService(session)

    def _active(self, repository_id: uuid.UUID) -> Repository:
        with self._session.no_autoflush:
            repository = self._session.get(Repository, repository_id)
        if repository is None:
            raise LookupError("Repository was not found")
        if repository.active_index_version is None or repository.active_commit_sha is None:
            raise ValueError("Repository has no active index")
        return repository

    def _sources(
        self, repository: Repository, paths: set[str] | None = None,
    ) -> list[SourceFile]:
        statement = select(SourceFile).where(
            SourceFile.repository_id == repository.id,
            SourceFile.index_version == repository.active_index_version,
            SourceFile.commit_sha == repository.active_commit_sha,
        )
        if paths is not None:
            statement = statement.where(SourceFile.path.in_(paths))
        with self._session.no_autoflush:
            return self._session.scalars(statement.order_by(SourceFile.path)).all()

    def search_code(
        self, repository_id: uuid.UUID, query: str, limit: int = MAX_SEARCH_RESULTS,
    ) -> list[SearchResult]:
        if not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise ValueError(f"limit must be between 1 and {MAX_SEARCH_RESULTS}")
        repository = self._active(repository_id)
        with self._session.no_autoflush:
            hits = self._retriever.retrieve(repository_id, query, limit=limit)[:limit]
        sources = {
            source.path: source for source in self._sources(repository, {hit.path for hit in hits})
        }
        results = []
        for hit in hits:
            source = sources.get(hit.path)
            if source is None or hit.commit_sha != source.commit_sha:
                continue
            lines = source.content.splitlines()
            if not 1 <= hit.start_line <= hit.end_line <= len(lines):
                continue
            if "\n".join(lines[hit.start_line - 1:hit.end_line]) != hit.text:
                continue
            bounded_lines = hit.text.splitlines()[:MAX_SEARCH_LINES]
            content, byte_truncated = _bounded_content("\n".join(bounded_lines), MAX_SEARCH_BYTES)
            end_line = hit.start_line + content.count("\n")
            results.append(SearchResult(
                hit.path, content, hit.start_line, end_line, hit.commit_sha, hit.score,
                byte_truncated or hit.end_line > end_line,
            ))
        return results

    def read_file(
        self, repository_id: uuid.UUID, path: str,
        start_line: int = 1, end_line: int | None = None,
    ) -> FileResult:
        repository = self._active(repository_id)
        if start_line < 1 or end_line is not None and (
            end_line < start_line or end_line - start_line + 1 > MAX_FILE_LINES
        ):
            raise ValueError("Invalid line range")
        with self._session.no_autoflush:
            source = self._repositories.source(
                str(repository_id), repository.active_commit_sha, path,
                index_version=repository.active_index_version,
            )
        lines = source.content.splitlines()
        if start_line > len(lines):
            raise LookupError("Requested line is outside the indexed source")
        last = min(end_line or len(lines), start_line + MAX_FILE_LINES - 1, len(lines))
        content, byte_truncated = _bounded_content(
            "\n".join(lines[start_line - 1:last]), MAX_FILE_BYTES,
        )
        actual_end = start_line + content.count("\n")
        truncated = byte_truncated or (end_line is None and last < len(lines)) or (
            end_line is not None and last < end_line
        )
        return FileResult(
            source.path, content, start_line, actual_end, source.commit_sha, truncated,
        )

    def list_directory(
        self, repository_id: uuid.UUID, path: str = "", *, report_missing: bool = False,
    ) -> DirectoryResult:
        repository = self._active(repository_id)
        if path and (PurePosixPath(path).is_absolute() or
                     any(part in (".", "..", "") for part in path.split("/")) or "\\" in path):
            raise ValueError("Invalid directory path")
        prefix = f"{path}/" if path else ""
        files: set[str] = set()
        directories: set[str] = set()
        with self._session.no_autoflush:
            paths = self._session.scalars(
                select(SourceFile.path).where(
                    SourceFile.repository_id == repository.id,
                    SourceFile.index_version == repository.active_index_version,
                    SourceFile.commit_sha == repository.active_commit_sha,
                ).order_by(SourceFile.path)
            ).all()
        for source_path in paths:
            if not source_path.startswith(prefix):
                continue
            remainder = source_path[len(prefix):]
            if "/" in remainder:
                directories.add(prefix + remainder.split("/", 1)[0])
            elif remainder:
                files.add(source_path)
        present = not path or bool(files or directories)
        if not present and not report_missing:
            raise LookupError("Directory was not found in the active index")
        entries = sorted([(name, False) for name in files] + [(name, True) for name in directories])
        limited = []
        used_bytes = 0
        for entry in entries[:MAX_DIRECTORY_ENTRIES]:
            entry_bytes = len(entry[0].encode("utf-8"))
            if used_bytes + entry_bytes > MAX_DIRECTORY_BYTES:
                break
            limited.append(entry)
            used_bytes += entry_bytes
        return DirectoryResult(
            path=path, files=[name for name, is_dir in limited if not is_dir],
            directories=[name for name, is_dir in limited if is_dir],
            truncated=len(entries) > len(limited), present=present,
            repository_id=str(repository.id), commit_sha=repository.active_commit_sha,
            index_version=str(repository.active_index_version),
        )

    def get_dependencies(self, repository_id: uuid.UUID) -> DependenciesResult:
        repository = self._active(repository_id)
        with self._session.no_autoflush:
            paths = self._session.scalars(
                select(SourceFile.path).where(
                    SourceFile.repository_id == repository.id,
                    SourceFile.index_version == repository.active_index_version,
                    SourceFile.commit_sha == repository.active_commit_sha,
                ).order_by(SourceFile.path)
            ).all()
        manifest_paths = [path for path in paths if PurePosixPath(path).name in MANIFESTS]
        manifest_paths.sort(key=lambda path: (path.count("/"), path))
        selected = manifest_paths[:MAX_MANIFESTS]
        sources = {source.path: source for source in self._sources(repository, set(selected))}
        manifests = []
        unavailable = {}
        for path in MANIFESTS:
            if path not in manifest_paths:
                unavailable[path] = (
                    "excluded by the current indexing policy"
                    if not should_index(path, "") else "not present in active index"
                )
        for path in selected:
            source = sources[path]
            if len(source.content.encode("utf-8")) > MAX_MANIFEST_BYTES:
                unavailable[path] = "indexed manifest exceeds output parsing limit"
                continue
            try:
                parsed = _manifest_dependencies(path, source.content)
            except (ValueError, TypeError, AttributeError):
                unavailable[path] = "indexed manifest could not be parsed"
                continue
            remaining = MAX_DEPENDENCIES
            truncated = False

            def bounded(values: list[str]) -> list[str]:
                nonlocal remaining, truncated
                selected = [item[:200] for item in values[:remaining]]
                truncated |= len(selected) < len(values) or any(len(item) > 200 for item in values)
                remaining -= len(selected)
                return selected

            manifests.append(DependencyManifest(
                path, source.commit_sha, bounded(parsed.runtime),
                bounded(parsed.development),
                {name: bounded(values) for name, values in sorted(parsed.optional.items())},
                bounded(parsed.build), parsed.runtime_declaration, truncated,
            ))
        return DependenciesResult(manifests, unavailable, len(manifest_paths) > len(selected))
