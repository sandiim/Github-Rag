import { useEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
import { Braces, PanelLeftClose, PanelLeftOpen, Plus } from "lucide-react";
import { ApiClient } from "./api-client/client";
import { ChatPanel } from "./features/chat/ChatPanel";
import { SourceViewer } from "./features/chat/SourceViewer";
import { ResizeHandle } from "./features/layout/ResizeHandle";
import type { StreamingState } from "./features/chat/MessageList";
import { AddRepositoryDialog } from "./features/repositories/AddRepositoryDialog";
import { RepositorySidebar } from "./features/repositories/RepositorySidebar";
import { WelcomeScreen } from "./features/welcome/WelcomeScreen";
import type { Message, Repository, Citation } from "./types/api";

const api = new ApiClient();

function SidebarToggle({ expanded, onClick, buttonRef }: {
  expanded: boolean; onClick: () => void; buttonRef: RefObject<HTMLButtonElement | null>
}) {
  const label = expanded ? "Close sidebar" : "Open sidebar";
  return <button
    type="button"
    className="sidebar-toggle"
    aria-label={label}
    aria-expanded={expanded}
    aria-controls="repository-sidebar"
    title={label}
    ref={buttonRef}
    onClick={onClick}
  >
    {expanded ? <PanelLeftClose aria-hidden="true" size={20} /> :
      <PanelLeftOpen aria-hidden="true" size={20} />}
  </button>;
}

export default function App() {
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [repositoriesLoading, setRepositoriesLoading] = useState(true);
  const [repositoryLoadError, setRepositoryLoadError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [error, setError] = useState("");
  const [streaming, setStreaming] = useState<StreamingState | null>(null);
  const [conversationLoading, setConversationLoading] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [desktopSidebarCollapsed, setDesktopSidebarCollapsed] = useState(false);
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [sidebarWidth, setSidebarWidth] = useState(320);
  const [sourceWidth, setSourceWidth] = useState(450);
  const [viewportWidth, setViewportWidth] = useState(window.innerWidth);
  const isMobile = viewportWidth <= 700;
  const sidebarVisible = isMobile ? mobileSidebarOpen : !desktopSidebarCollapsed;
  const closeToggleRef = useRef<HTMLButtonElement>(null);
  const openToggleRef = useRef<HTMLButtonElement>(null);
  const addDialogTriggerRef = useRef<HTMLButtonElement>(null);
  const lastSidebarVisible = useRef(sidebarVisible);
  const activeStream = useRef<AbortController | null>(null);
  const currentRepository = useRef<string | null>(null);
  const waitTimer = useRef<number | null>(null);
  const selected = repositories.find(repository => repository.id === selectedId) ?? null;
  const sidebarMax = Math.max(220, Math.min(
    480, viewportWidth * 0.4,
    viewportWidth - (selectedCitation && viewportWidth > 1200 ? sourceWidth : 0) - 360
  ));
  const visibleSidebarWidth = Math.max(220, Math.min(sidebarWidth, sidebarMax));
  const sourceMax = Math.max(220, Math.min(
    680, viewportWidth - (sidebarVisible && !isMobile ? visibleSidebarWidth : 0) -
      (viewportWidth > 1200 ? 360 : 240)
  ));
  const visibleSourceWidth = Math.max(220, Math.min(sourceWidth, sourceMax));
  const hasActiveJob = repositories.some(repository =>
    repository.ingestion?.state === "queued" || repository.ingestion?.state === "running"
  );

  const refresh = async () => setRepositories(await api.repositories());

  useEffect(() => {
    let active = true;
    void api.repositories().then(items => {
      if (!active) return;
      setRepositories(items);
      setRepositoryLoadError("");
    }).catch(failure => {
      if (active) setRepositoryLoadError((failure as Error).message);
    }).finally(() => {
      if (active) setRepositoriesLoading(false);
    });
    return () => {
      active = false;
      activeStream.current?.abort();
    };
  }, []);

  const openAddRepository = (trigger: HTMLButtonElement) => {
    addDialogTriggerRef.current = trigger;
    setAddDialogOpen(true);
  };

  useEffect(() => {
    const updateWidth = () => setViewportWidth(window.innerWidth);
    window.addEventListener("resize", updateWidth);
    return () => window.removeEventListener("resize", updateWidth);
  }, []);

  useEffect(() => {
    if (lastSidebarVisible.current === sidebarVisible) return;
    lastSidebarVisible.current = sidebarVisible;
    (sidebarVisible ? closeToggleRef : openToggleRef).current?.focus();
  }, [sidebarVisible]);

  useEffect(() => {
    if (!hasActiveJob) return;
    const timer = window.setInterval(() => {
      void refresh().catch(failure => setError((failure as Error).message));
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasActiveJob]);

  const select = async (id: string) => {
    activeStream.current?.abort();
    activeStream.current = null;
    currentRepository.current = id;
    if (waitTimer.current !== null) window.clearTimeout(waitTimer.current);
    setStreaming(null);
    setMessages([]);
    setSelectedId(id);
    setConversationLoading(true);
    setMobileSidebarOpen(false);
    setSelectedCitation(null);
    try {
      const conversation = await api.conversation(id);
      if (currentRepository.current === id) setMessages(conversation.messages);
    } catch (failure) {
      if (currentRepository.current === id) {
        setMessages([]);
        setError((failure as Error).message);
      }
    } finally {
      if (currentRepository.current === id) setConversationLoading(false);
    }
  };

  const showWelcome = () => {
    activeStream.current?.abort();
    activeStream.current = null;
    currentRepository.current = null;
    if (waitTimer.current !== null) window.clearTimeout(waitTimer.current);
    waitTimer.current = null;
    setSelectedId(null);
    setStreaming(null);
    setConversationLoading(false);
    setSelectedCitation(null);
    setMobileSidebarOpen(false);
    setError("");
  };

  const rebuild = async (id: string) => {
    setError("");
    try {
      const updated = await api.rebuild(id);
      setRepositories(current => current.map(repository => repository.id === id ? updated : repository));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Repository rebuild failed");
    }
  };

  return (
    <div className={`app${desktopSidebarCollapsed && !isMobile ? " sidebar-collapsed" : ""}`}
      style={{ "--sidebar-width": `${visibleSidebarWidth}px` } as CSSProperties}>
      <aside id="repository-sidebar" className={`repository-panel${mobileSidebarOpen ? " open" : ""}`}
        aria-label="Repository sidebar" inert={!sidebarVisible}>
        <div className="sidebar-content">
          <div className="sidebar-header">
            <button type="button" className="sidebar-brand" aria-label="Go to welcome page"
              title="Go to welcome page" onClick={showWelcome}>
              <span className="brand-mark" aria-hidden="true"><Braces size={18} /></span>
              <div className="brand-copy">
                <span className="brand-title">Repository Rag</span>
                <span>Code intelligence</span>
              </div>
            </button>
            {sidebarVisible && <SidebarToggle expanded buttonRef={closeToggleRef} onClick={() => {
              if (isMobile) setMobileSidebarOpen(false);
              else setDesktopSidebarCollapsed(true);
            }} />}
          </div>

          <button className="add-repository-trigger" type="button"
            onClick={event => openAddRepository(event.currentTarget)}>
            <Plus aria-hidden="true" size={17} />
            Add repository
          </button>

          <div className="sidebar-section">
            <div className="section-heading">
              <h2 className="section-title">Repositories</h2>
              <span className="section-count" aria-label={`${repositories.length} repositories`}>
                {repositories.length}
              </span>
            </div>
            <RepositorySidebar
              repositories={repositories}
              selectedRepositoryId={selectedId}
              onSelect={select}
              onRebuild={rebuild}
            />
          </div>
        </div>
        {!desktopSidebarCollapsed && !isMobile && <ResizeHandle
          label="Resize repository sidebar"
          value={visibleSidebarWidth}
          min={220}
          max={() => sidebarMax}
          direction={1}
          onResize={setSidebarWidth}
          className="repository-resize-handle"
        />}
      </aside>
      <div className="main-container">
        {!sidebarVisible && <div className="main-sidebar-toggle">
          <SidebarToggle expanded={false} buttonRef={openToggleRef} onClick={() => {
            if (isMobile) setMobileSidebarOpen(true);
            else setDesktopSidebarCollapsed(false);
          }} />
        </div>}
        {selected ? <ChatPanel
          repository={selected} 
          messages={messages} 
          streaming={streaming}
          conversationLoading={conversationLoading} 
          onClear={() => setMessages([])}
          onRebuild={async () => {
            if (selected) await rebuild(selected.id);
          }}
          onCitationClick={setSelectedCitation}
          onSend={async question => {
          if (!selected) return;
          if (activeStream.current) return;
          const repositoryId = selected.id;
          const controller = new AbortController();
          activeStream.current = controller;
          setError("");
          setMessages(current => [...current, { role: "user", content: question, citations: [] }]);
          setMessages(current => [...current, { role: "assistant", content: "", citations: [] }]);
          setStreaming({ stage: "retrieving", waiting: true });
          try {
            await api.askStream(repositoryId, question, event => {
              if (activeStream.current !== controller) return;
              if (event.type === "status") {
                setStreaming({ stage: event.stage, waiting: true });
              } else if (event.type === "delta") {
                setMessages(current => current.map((message, index) => index === current.length - 1
                  ? { ...message, content: message.content + event.text } : message));
                setStreaming({ stage: "generating", waiting: false });
                if (waitTimer.current !== null) window.clearTimeout(waitTimer.current);
                waitTimer.current = window.setTimeout(() => {
                  if (activeStream.current === controller) setStreaming({ stage: "generating", waiting: true });
                }, 650);
              } else if (event.type === "checkpoint" || event.type === "complete") {
                setMessages(current => current.map((message, index) => index === current.length - 1
                  ? { ...message, content: event.text, citations: event.citations } : message));
                if (waitTimer.current !== null) window.clearTimeout(waitTimer.current);
                if (event.type === "complete") {
                  setStreaming(null);
                  activeStream.current = null;
                } else {
                  setStreaming({ stage: "generating", waiting: true });
                }
              } else if (event.type === "error") {
                throw new Error(event.message);
              }
            }, controller.signal);
          } catch (failure) {
            if (activeStream.current !== controller) return;
            activeStream.current = null;
            if (waitTimer.current !== null) window.clearTimeout(waitTimer.current);
            setStreaming(null);
            setError((failure as Error).message);
            try {
              const saved = await api.conversation(repositoryId);
              if (currentRepository.current === repositoryId) setMessages(saved.messages);
            } catch {
              if (currentRepository.current === repositoryId) setMessages(current => current.slice(0, -2));
            }
            throw failure;
          }
        }} /> : <WelcomeScreen
          repositories={repositories}
          loading={repositoriesLoading}
          error={repositoryLoadError}
          onSelect={select}
          onAddRepository={openAddRepository}
        />}
        {selectedCitation && selected && (
          <SourceViewer
            repositoryId={selected.id}
            citation={selectedCitation} 
            onClose={() => setSelectedCitation(null)} 
            width={visibleSourceWidth}
            onResize={setSourceWidth}
            maxWidth={() => sourceMax}
          />
        )}
      </div>
      {addDialogOpen && <AddRepositoryDialog
        onClose={() => setAddDialogOpen(false)}
        returnFocusTo={addDialogTriggerRef}
        onAdd={async url => {
          const repository = await api.addRepository(url);
          setRepositories(current => current.some(item => item.id === repository.id)
            ? current.map(item => item.id === repository.id ? repository : item)
            : [...current, repository]);
          await select(repository.id);
        }}
      />}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
