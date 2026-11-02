import { useEffect, useId, useMemo, useState, type KeyboardEvent } from "react";
import { Braces, FileCheck2, GitBranch, MessageSquareCode, Network, Plus, Search } from "lucide-react";

import type { Repository } from "../../types/api";

type WelcomeScreenProps = {
  repositories: Repository[];
  loading: boolean;
  error: string;
  onSelect: (id: string) => void;
  onAddRepository: (trigger: HTMLButtonElement) => void;
};

const features = [
  {
    title: "Explore Architecture",
    description: "Understand components and dependencies.",
    icon: Network,
  },
  {
    title: "Ask About Code",
    description: "Get contextual explanations of implementation details.",
    icon: MessageSquareCode,
  },
  {
    title: "Verify Answers",
    description: "Trace responses to their original source files and lines.",
    icon: FileCheck2,
  },
];

export function WelcomeScreen({ repositories, loading, error, onSelect, onAddRepository }: WelcomeScreenProps) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const listboxId = useId();
  const filteredRepositories = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    if (!normalizedQuery) return repositories;
    return repositories.filter(repository => repository.name.toLocaleLowerCase().includes(normalizedQuery));
  }, [query, repositories]);

  useEffect(() => {
    setActiveIndex(current => Math.min(current, Math.max(0, filteredRepositories.length - 1)));
  }, [filteredRepositories.length]);

  const selectActiveRepository = () => {
    const repository = filteredRepositories[activeIndex];
    if (repository) onSelect(repository.id);
  };

  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex(current => Math.min(current + 1, filteredRepositories.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex(current => Math.max(current - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      selectActiveRepository();
    }
  };

  return <main className="welcome-screen" aria-label="Repository RAG welcome">
    <div className="welcome-content">
      <header className="welcome-hero">
        <span className="welcome-brand-mark" aria-hidden="true"><Braces size={25} /></span>
        <h1>Understand any codebase.</h1>
        <p>Explore architecture, trace implementations, and get answers grounded in real source code.</p>
      </header>

      <section className="repository-quick-select" aria-labelledby="repository-quick-select-title">
        <div className="quick-select-heading">
          <div>
            <span className="quick-select-eyebrow">Start exploring</span>
            <h2 id="repository-quick-select-title">Choose a repository</h2>
          </div>
          <GitBranch aria-hidden="true" size={19} />
        </div>

        {loading ? <div className="welcome-state" role="status">Loading repositories…</div> :
          error ? <div className="welcome-state welcome-error" role="alert">{error}</div> :
            repositories.length === 0 ? <div className="welcome-state">No repositories connected yet.</div> : <>
              <div className="welcome-repository-search">
                <Search aria-hidden="true" size={17} />
                <input
                  type="search"
                  role="combobox"
                  aria-label="Search connected repositories"
                  aria-controls={listboxId}
                  aria-expanded="true"
                  aria-autocomplete="list"
                  aria-activedescendant={filteredRepositories[activeIndex]
                    ? `${listboxId}-${filteredRepositories[activeIndex].id}` : undefined}
                  placeholder="Search repositories"
                  value={query}
                  onChange={event => {
                    setQuery(event.target.value);
                    setActiveIndex(0);
                  }}
                  onKeyDown={handleSearchKeyDown}
                />
              </div>
              <div id={listboxId} className="welcome-repository-list" role="listbox"
                aria-label="Connected repositories">
                {filteredRepositories.length === 0 ?
                  <p className="welcome-no-results">No repositories match your search.</p> :
                  filteredRepositories.map((repository, index) => <button
                    key={repository.id}
                    id={`${listboxId}-${repository.id}`}
                    type="button"
                    className="welcome-repository-option"
                    role="option"
                    aria-selected={index === activeIndex}
                    aria-label={`${repository.name} · ${repository.status}`}
                    title={repository.name}
                    onFocus={() => setActiveIndex(index)}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => onSelect(repository.id)}
                  >
                    <span className="welcome-repository-name">{repository.name}</span>
                    <span className="welcome-repository-status">
                      <span className={`welcome-status-dot status-${repository.status}`} aria-hidden="true" />
                      {repository.status}
                    </span>
                  </button>)}
              </div>
            </>}

        <button type="button" className="welcome-add-repository"
          onClick={event => onAddRepository(event.currentTarget)}>
          <Plus aria-hidden="true" size={17} />
          Connect a new GitHub repository
        </button>
      </section>

      <section className="welcome-features" aria-label="Workspace capabilities">
        {features.map(feature => {
          const Icon = feature.icon;
          return <article className="welcome-feature-card" key={feature.title}>
            <span className="welcome-feature-icon" aria-hidden="true"><Icon size={19} /></span>
            <h2>{feature.title}</h2>
            <p>{feature.description}</p>
          </article>;
        })}
      </section>
    </div>
  </main>;
}
