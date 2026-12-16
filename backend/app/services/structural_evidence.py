"""Verify and render scoped inventory answers independently of source evidence."""

import re
import uuid
from dataclasses import dataclass
from urllib.parse import quote

from app.services.repository_tools import (
    MAX_DIRECTORY_BYTES,
    MAX_DIRECTORY_ENTRIES,
    DirectoryResult,
)

MAX_STRUCTURE_DIRECTORIES = 4
_PATH = r"\x60([^\x60\r\n]+)\x60|([\w./@+-]+)"
_ROOT = re.compile(
    r"(?:list|show(?: me)?|display) (?:the )?(?:"
    r"(?:files|directories)(?: (?:in|of) (?:the )?repository)?|"
    r"repository (?:files|structure)|file structure|directory structure|"
    r"(?:root|top-level) (?:directory )?(?:files|contents)|contents of (?:the )?root(?: directory)?)"
    r"|what(?: files| directories| contents) (?:are|is) (?:in|inside|at) (?:the )?root(?: directory)?",
    re.IGNORECASE,
)
_SCOPED = re.compile(
    r"(?:what (?:files|directories) are (?:in|inside|under)|"
    r"(?:list|show(?: me)?) (?:the )?(?:files|directories|contents) (?:in|inside|under|of)) (.+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StructureRequest:
    directories: tuple[str, ...]
    file: str | None = None


def _valid_path(path: str) -> bool:
    return bool(path and "\\" not in path and path.isprintable()
                and all(part not in ("", ".", "..") for part in path.split("/")))


def _path(text: str) -> str | None:
    match = re.fullmatch(_PATH, text.strip())
    if not match:
        return None
    path = (match[1] or match[2]).removesuffix("/")
    return path if _valid_path(path) else None


def structure_request(question: str) -> StructureRequest | None:
    """Recognize inventory-only requests and leave mixed claims to source grounding."""
    text = question.strip().rstrip("?!").strip()
    text = re.sub(r"^(?:(?:could|can|would) you |please )", "", text, flags=re.IGNORECASE)
    text = text.removesuffix(".")
    if _ROOT.fullmatch(text):
        return StructureRequest(("",))
    if match := _SCOPED.fullmatch(text):
        parts = re.split(r"(?i) and (?=(?:[^\x60]*\x60[^\x60]*\x60)*[^\x60]*$)", match[1])
        paths = [_path(re.sub(r"(?i)^the | directory$", "", part.strip())) for part in parts]
        if len(paths) <= MAX_STRUCTURE_DIRECTORIES and all(paths):
            return StructureRequest(tuple(dict.fromkeys(path for path in paths if path is not None)))
    if match := re.fullmatch(
        r"does (?:the )?(?:indexed )?(?:(file) )?(.+?) exist(?: in (?:the )?(?:repository|index))?",
        text, re.IGNORECASE,
    ):
        path = _path(match[2])
        if path and (match[1] or "." in path.rsplit("/", 1)[-1]):
            return StructureRequest((path.rpartition("/")[0],), file=path)
    return None


def verify_directory(
    raw: dict, *, requested: str, repository_id: uuid.UUID, commit: str, index_version: uuid.UUID,
) -> DirectoryResult:
    result = DirectoryResult.model_validate(raw, strict=True)
    entries = result.files + result.directories
    if (
        (result.path, result.repository_id, result.commit_sha, result.index_version) !=
        (requested, str(repository_id), commit, str(index_version))
        or len(set(entries)) != len(entries)
        or len(entries) > MAX_DIRECTORY_ENTRIES
        or sum(len(path.encode("utf-8")) for path in entries) > MAX_DIRECTORY_BYTES
        or (not result.present and (entries or result.truncated or not requested))
        or any(not _valid_path(path) or path.rpartition("/")[0] != requested for path in entries)
    ):
        raise ValueError("Invalid directory metadata or pinned snapshot mismatch")
    return result


def _label(path: str) -> str:
    return re.sub(r"([\\\x60*_\[\]<>~&#])", r"\\\1", path)


def _link(repository: str, commit: str, path: str, *, directory: bool = False) -> str:
    kind = "tree" if directory else "blob"
    return f"[{_label(path)}](https://github.com/{repository}/{kind}/{quote(commit, safe='')}/{quote(path, safe='/')})"


def format_structure(
    request: StructureRequest, listings: dict[str, DirectoryResult], repository: str, commit: str,
) -> str:
    boundary = "This reflects the active index. Files excluded from indexing may still exist on GitHub."
    if request.file:
        path = request.file
        listing = listings[request.directories[0]]
        if path in listing.files:
            text = f"Yes, {_link(repository, commit, path)} is an indexed file."
        elif listing.truncated:
            text = f"The listing was truncated. I can’t verify whether {_label(path)} is indexed."
        else:
            text = f"No indexed file matches {_label(path)}."
        return f"{text}\n\n{boundary}"

    sections = []
    for directory in request.directories:
        listing = listings[directory]
        if not listing.present:
            sections.append(f"No indexed directory matches {_label(directory)}.")
            continue
        label = _link(repository, commit, directory, directory=True) if directory else "the repository root"
        rows = [f"Indexed contents of {label} (immediate entries only):", ""]
        rows.extend(f"- {_link(repository, commit, path, directory=True)}/" for path in listing.directories)
        rows.extend(f"- {_link(repository, commit, path)}" for path in listing.files)
        if listing.truncated:
            rows.extend(("", "The listing was truncated. More entries may be indexed."))
        elif not listing.files and not listing.directories:
            rows.append("No indexed entries.")
        sections.append("\n".join(rows))
    return "\n\n".join([*sections, boundary])
