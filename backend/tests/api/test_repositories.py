from fastapi.testclient import TestClient

from app.api.dependencies import get_repository_service
from app.github.client import GitHubRateLimitError, InvalidRepositoryUrl
from app.main import create_app
from app.services.repositories import RepositorySummary


class FakeRepositoryService:
    def create(self, url: str) -> RepositorySummary:
        assert url == "https://github.com/acme/widgets"
        return RepositorySummary(id="repo-1", name="widgets", status="ready")

    def list(self) -> list[RepositorySummary]:
        return [RepositorySummary(id="repo-1", name="widgets", status="ready")]


def test_create_and_list_repositories_use_typed_responses() -> None:
    app = create_app()
    app.dependency_overrides[get_repository_service] = lambda: FakeRepositoryService()
    client = TestClient(app)

    created = client.post("/repositories", json={"url": "https://github.com/acme/widgets"})
    listed = client.get("/repositories")

    assert created.status_code == 202
    assert created.json() == {"id": "repo-1", "name": "widgets", "status": "ready", "ingestion": None}
    assert listed.status_code == 200
    assert listed.json() == [{"id": "repo-1", "name": "widgets", "status": "ready", "ingestion": None}]


def test_create_repository_maps_invalid_url_to_validation_error() -> None:
    class InvalidUrlService:
        def create(self, url: str) -> RepositorySummary:
            raise InvalidRepositoryUrl("Expected a GitHub repository URL")

    app = create_app()
    app.dependency_overrides[get_repository_service] = lambda: InvalidUrlService()
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/repositories", json={"url": "https://github.com/acme/widgets"})

    assert response.status_code == 422
    assert response.json() == {"detail": "Expected a GitHub repository URL"}


def test_create_repository_does_not_mislabel_indexing_failure_as_invalid_url() -> None:
    class BrokenIndexService:
        def create(self, url: str) -> RepositorySummary:
            raise ValueError("Embedding response count did not match chunk count")

    app = create_app()
    app.dependency_overrides[get_repository_service] = lambda: BrokenIndexService()
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/repositories", json={"url": "https://github.com/acme/widgets"})

    assert response.status_code == 500


def test_create_repository_reports_github_rate_limit_without_server_error() -> None:
    class RateLimitedService:
        def create(self, url: str) -> RepositorySummary:
            raise GitHubRateLimitError("GitHub API rate limit reached; try again after the reset time")

    app = create_app()
    app.dependency_overrides[get_repository_service] = lambda: RateLimitedService()
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/repositories", json={"url": "https://github.com/acme/widgets"})

    assert response.status_code == 429
    assert "GitHub API rate limit" in response.json()["detail"]


def test_source_route_returns_indexed_content_and_maps_missing_source_to_404() -> None:
    class SourceService:
        def source(self, repository_id: str, commit_sha: str, path: str):
            assert (repository_id, commit_sha, path) == ("repo-1", "abc123", "src/my file.py")
            if not hasattr(self, "called"):
                self.called = True
                from app.services.repositories import SourceSummary
                return SourceSummary(path=path, commit_sha=commit_sha, content="first\nsecond")
            raise LookupError("Source file was not found")

    service = SourceService()
    app = create_app()
    app.dependency_overrides[get_repository_service] = lambda: service
    client = TestClient(app)

    response = client.get("/repositories/repo-1/source", params={"commit_sha": "abc123", "path": "src/my file.py"})
    missing = client.get("/repositories/repo-1/source", params={"commit_sha": "abc123", "path": "src/my file.py"})

    assert response.status_code == 200
    assert response.json() == {"path": "src/my file.py", "commit_sha": "abc123", "content": "first\nsecond"}
    assert missing.status_code == 404
