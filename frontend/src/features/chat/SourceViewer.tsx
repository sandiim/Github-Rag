import { useEffect, useRef, useState, type CSSProperties } from "react";
import { ApiClient } from "../../api-client/client";
import { ResizeHandle } from "../layout/ResizeHandle";
import type { Citation } from "../../types/api";

const api = new ApiClient();
const fileCache = new Map<string, string>();

export function SourceViewer({ repositoryId, citation, onClose, width, onResize, maxWidth }: {
  repositoryId: string;
  citation: Citation;
  onClose: () => void;
  width: number;
  onResize: (width: number) => void;
  maxWidth: () => number;
}) {
  const [code, setCode] = useState<string | null>(null);
  const [error, setError] = useState("");
  const firstCitedLine = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    let cancelled = false;
    setCode(null);
    setError("");

    const load = async () => {
      try {
        const url = new URL(citation.url);
        const segments = url.pathname.split("/");
        const commitSha = url.protocol === "https:" && url.hostname === "github.com" && segments[3] === "blob"
          ? segments[4] : null;
        if (!commitSha) throw new Error("Citation has no indexed commit");
        const key = `${repositoryId}:${commitSha}:${citation.path}`;
        let content = fileCache.get(key);
        if (content === undefined) {
          content = (await api.source(repositoryId, commitSha, citation.path)).content;
          fileCache.set(key, content);
        }
        if (!cancelled) setCode(content);
      } catch (failure) {
        if (!cancelled) setError(failure instanceof Error ? failure.message : "Source preview unavailable");
      }
    };
    void load();
    return () => { cancelled = true; };
  }, [repositoryId, citation]);

  useEffect(() => {
    if (code !== null) firstCitedLine.current?.scrollIntoView?.({ block: "center" });
  }, [code, citation]);

  const lines = code?.replace(/\r\n/g, "\n").split("\n") ?? [];

  return (
    <aside className="source-viewer" aria-label="Source preview"
      style={{ "--source-width": `${width}px` } as CSSProperties}>
      <ResizeHandle
        label="Resize source preview"
        value={width}
        min={220}
        max={maxWidth}
        direction={-1}
        onResize={onResize}
        className="source-resize-handle"
      />
      <div className="source-header">
        <div className="source-title">
          <span className="file-path" title={citation.path}>{citation.path}</span>
          <span className="line-range">Lines {citation.startLine} - {citation.endLine}</span>
        </div>
        <div className="source-actions">
          <a href={citation.url} target="_blank" rel="noreferrer" className="open-github-link">
            Open on GitHub ↗
          </a>
          <button className="close-btn" onClick={onClose} aria-label="Close source preview">✕</button>
        </div>
      </div>
      <div className="source-content">
        {code === null && !error && <div className="source-status" role="status">Loading source...</div>}
        {error && (
          <div className="source-error" role="alert">
            <p>{error}</p>
            <a href={citation.url} target="_blank" rel="noreferrer">
              View on GitHub instead
            </a>
          </div>
        )}
        {code !== null && !error && (
          <pre className="source-code"><code>{lines.map((line, index) => {
            const number = index + 1;
            const cited = number >= citation.startLine && number <= citation.endLine;
            return <span
              className={`source-line${cited ? " is-cited" : ""}`}
              key={number}
              ref={number === citation.startLine ? firstCitedLine : undefined}
            ><span className="source-line-number" aria-hidden="true">{number}</span>{line}</span>;
          })}</code></pre>
        )}
      </div>
    </aside>
  );
}
