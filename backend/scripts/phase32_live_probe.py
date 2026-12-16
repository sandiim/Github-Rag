"""Repeatable local agent and citation probe for pallets/itsdangerous.

Run with the API and allowlisted MCP server active:
    python -m scripts.phase32_live_probe REPOSITORY_UUID EXPECTED_COMMIT_SHA
"""

from __future__ import annotations

import argparse
import time
import uuid
from urllib.parse import quote

import httpx
from sqlalchemy import select

from app.core.settings import Settings
from app.persistence.models import Repository, SourceFile
from app.persistence.session import create_session_factory

QUESTIONS = (
    ("structure", "How is the Python package organized under src/itsdangerous?"),
    ("function", "How does the Signer.sign method append a signature to a value?"),
    ("dependencies", "What runtime dependencies are declared in pyproject.toml?"),
    ("development_dependencies", "What development dependencies are declared in pyproject.toml?"),
    ("multiple_sources", "How do URLSafeSerializer and TimestampSigner contribute to timed URL-safe tokens?"),
    ("absent", "What Kubernetes deployment manifests are included in this repository?"),
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repository_id", type=uuid.UUID)
    parser.add_argument("commit_sha")
    parser.add_argument("--case", choices=[name for name, _ in QUESTIONS])
    arguments = parser.parse_args()
    sessions = create_session_factory(Settings().database_url)
    with sessions() as session:
        repository = session.get(Repository, arguments.repository_id)
        if repository is None or repository.full_name != "pallets/itsdangerous":
            raise RuntimeError("Expected the indexed pallets/itsdangerous repository")
        if repository.active_commit_sha != arguments.commit_sha:
            raise RuntimeError("Active commit differs from the supplied pinned commit")
        version = repository.active_index_version
        print(f"repository={repository.full_name} commit={arguments.commit_sha} index_version={version}")

    with httpx.Client(timeout=httpx.Timeout(360.0, connect=10.0)) as client:
        for label, question in QUESTIONS:
            if arguments.case is not None and label != arguments.case:
                continue
            started = time.perf_counter()
            response = client.post(
                f"http://127.0.0.1:8000/repositories/{arguments.repository_id}/agent",
                json={"question": question},
            )
            elapsed = time.perf_counter() - started
            if response.status_code != 200:
                print(f"case={label} status={response.status_code} elapsed_s={elapsed:.3f} "
                      f"error={response.text[:200]}", flush=True)
                continue
            answer = response.json()
            checks = []
            with sessions() as session:
                for citation in answer["citations"]:
                    source = session.scalar(select(SourceFile).where(
                        SourceFile.repository_id == arguments.repository_id,
                        SourceFile.index_version == version,
                        SourceFile.commit_sha == arguments.commit_sha,
                        SourceFile.path == citation["path"],
                    ))
                    start, end = citation["start_line"], citation["end_line"]
                    indexed_lines = source.content.splitlines() if source else []
                    indexed_valid = source is not None and 1 <= start <= end <= len(indexed_lines)
                    expected_url = (
                        f"https://github.com/pallets/itsdangerous/blob/{arguments.commit_sha}/"
                        f"{quote(citation['path'], safe='/')}#L{start}-L{end}"
                    )
                    page = client.get(citation["url"], follow_redirects=True, timeout=30)
                    raw = client.get(
                        f"https://raw.githubusercontent.com/pallets/itsdangerous/"
                        f"{arguments.commit_sha}/{quote(citation['path'], safe='/')}",
                        timeout=30,
                    )
                    remote_lines = raw.text.splitlines() if raw.status_code == 200 else []
                    lines_match = indexed_valid and raw.status_code == 200 and (
                        indexed_lines[start - 1:end] == remote_lines[start - 1:end]
                    )
                    checks.append({
                        "path": citation["path"], "lines": f"{start}-{end}",
                        "url_exact": citation["url"] == expected_url,
                        "github_status": page.status_code, "raw_status": raw.status_code,
                        "indexed_lines_match_remote": lines_match,
                    })
            print(f"case={label} status={response.status_code} mode={answer['mode']} "
                  f"elapsed_s={elapsed:.3f} citations={len(checks)} checks={checks} "
                  f"answer={answer['text'][:500]!r}", flush=True)


if __name__ == "__main__":
    main()
