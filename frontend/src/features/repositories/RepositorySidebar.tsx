import { useEffect, useRef, useState } from "react";
import { GitBranch, MoreHorizontal, RefreshCw, Search } from "lucide-react";

import type { Repository } from "../../types/api";

type Props = {
  repositories: Repository[];
  selectedRepositoryId: string | null;
  onSelect: (id: string) => void;
  onRebuild: (id: string) => Promise<void>;
};

export function RepositorySidebar({ repositories, selectedRepositoryId, onSelect, onRebuild }: Props) {
  const [query, setQuery] = useState("");
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [rebuildingId, setRebuildingId] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement>(null);
  const filtered = repositories.filter(repository =>
    repository.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())
  );

  useEffect(() => {
    if (openMenuId === null) return;
    menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    const closeOnPointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setOpenMenuId(null);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpenMenuId(null);
        menuTriggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", closeOnPointerDown);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnPointerDown);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [openMenuId]);

  return (
    <nav aria-label="Repositories" className="repo-nav">
      <label className="repository-search">
        <Search aria-hidden="true" size={15} />
        <input
          type="search"
          aria-label="Search repositories"
          placeholder="Search repositories"
          value={query}
          onChange={event => setQuery(event.target.value)}
        />
      </label>
      <div className="repo-list">
        {filtered.map(repository => (
          <div className={`repo-row${repository.id === selectedRepositoryId ? " selected" : ""}`}
            key={repository.id}>
            <button
              className="repo-select"
              onClick={() => onSelect(repository.id)}
              aria-current={repository.id === selectedRepositoryId ? "true" : undefined}
              aria-label={`${repository.name} · ${repository.status}`}
            >
              <GitBranch className="repo-icon" aria-hidden="true" size={16} />
              <span className="repo-details">
                <span className="repo-name" title={repository.name}>{repository.name}</span>
                <small className="repo-status" title={repository.status}>
                  <span className={`status-dot status-${repository.status}`} aria-hidden="true" />
                  {repository.status}
                </small>
              </span>
            </button>
            <div className="repo-menu-container" ref={openMenuId === repository.id ? menuRef : undefined}>
              <button
                type="button"
                className="repo-menu-trigger"
                aria-label={`Repository actions for ${repository.name}`}
                aria-haspopup="menu"
                aria-expanded={openMenuId === repository.id}
                title="Repository actions"
                onClick={event => {
                  menuTriggerRef.current = event.currentTarget;
                  setOpenMenuId(current => current === repository.id ? null : repository.id);
                }}
              >
                <MoreHorizontal aria-hidden="true" size={16} />
              </button>
              {openMenuId === repository.id && <div className="repo-context-menu" role="menu">
                <button role="menuitem" disabled={rebuildingId === repository.id} onClick={() => {
                  setOpenMenuId(null);
                  menuTriggerRef.current?.focus();
                  setRebuildingId(repository.id);
                  void onRebuild(repository.id).finally(() => setRebuildingId(null));
                }}>
                  <RefreshCw aria-hidden="true" size={14} />
                  {rebuildingId === repository.id ? "Rebuilding…" : "Rebuild index"}
                </button>
              </div>}
            </div>
          </div>
        ))}
        {query.trim() && filtered.length === 0 &&
          <p className="repo-empty">No repositories match your search.</p>}
        {!query.trim() && repositories.length === 0 &&
          <p className="repo-empty">No repositories yet.</p>}
      </div>
    </nav>
  );
}
