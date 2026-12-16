"""Source-cited dependency answers from indexed manifests."""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import Repository, SourceFile
from app.rag.retrieval import RetrievedChunk
from app.services.repository_tools import RepositoryToolService


def is_dependency_question(question: str) -> bool:
    words = question.lower()
    return bool(re.search(r"\b(dependencies|requirements)\b", words) or (
        re.search(r"\bdependency\b", words) and
        re.search(r"\b(runtime|development|dev|optional|build|package|project)\b", words)
    ))


def dependency_answer(
    session: Session, repository_id: uuid.UUID, question: str,
    retriever: object,
) -> tuple[str, list[RetrievedChunk]]:
    """Summarize parsed declarations and cite each complete indexed manifest."""
    repository = session.get(Repository, repository_id)
    if repository is None or repository.active_index_version is None:
        raise ValueError("Repository has no active index")
    summary = RepositoryToolService(session, retriever).get_dependencies(repository_id)
    if not summary.manifests:
        return "No parseable dependency manifest is available in the active index.", []

    requested = question.lower()
    categories = [
        category for category, pattern in (
            ("runtime", r"\bruntime\b"),
            ("development", r"\b(development|dev)\b"),
            ("optional", r"\boptional\b"),
            ("build", r"\bbuild\b"),
        ) if re.search(pattern, requested)
    ] or ["runtime", "development", "optional", "build"]
    paragraphs: list[str] = []
    context: list[RetrievedChunk] = []
    for manifest in summary.manifests:
        source = session.scalar(select(SourceFile).where(
            SourceFile.repository_id == repository_id,
            SourceFile.index_version == repository.active_index_version,
            SourceFile.commit_sha == repository.active_commit_sha,
            SourceFile.path == manifest.path,
        ))
        if source is None or not source.content.splitlines():
            continue
        context.append(RetrievedChunk(
            source.path, source.content, 1, len(source.content.splitlines()),
            source.commit_sha, 0.0,
        ))
        statements = []
        for category in categories:
            if category == "runtime":
                if manifest.dependencies:
                    statements.append("runtime dependencies: " + ", ".join(manifest.dependencies))
                elif manifest.runtime_declaration == "declared_empty":
                    statements.append("runtime dependencies are explicitly empty")
                else:
                    statements.append("no runtime dependency declaration is present")
            elif category == "development":
                statements.append("development dependencies: " + (
                    ", ".join(manifest.development_dependencies) or "none declared"
                ))
            elif category == "optional":
                groups = [f"{name}: {', '.join(values) or 'empty'}"
                          for name, values in manifest.optional_dependencies.items() if values]
                statements.append("optional dependencies: " + ("; ".join(groups) or "none declared"))
            else:
                statements.append("build-system requirements: " + (
                    ", ".join(manifest.build_requirements) or "none declared"
                ))
        paragraphs.append(f"In the indexed {manifest.path}, " + "; ".join(statements) +
                          f". [{len(context)}]")
    return ("\n\n".join(paragraphs) or
            "No parseable dependency manifest is available in the active index."), context
