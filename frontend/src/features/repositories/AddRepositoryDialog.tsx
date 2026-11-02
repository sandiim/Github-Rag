import { useEffect, useRef, type RefObject } from "react";
import { GitBranch, X } from "lucide-react";

import { AddRepositoryForm } from "./AddRepositoryForm";

export function AddRepositoryDialog({ onAdd, onClose, returnFocusTo }: {
  onAdd: (url: string) => Promise<void>;
  onClose: () => void;
  returnFocusTo: RefObject<HTMLButtonElement | null>;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    return () => returnFocusTo.current?.focus();
  }, [returnFocusTo]);

  return <div className="modal-backdrop" onMouseDown={event => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <div
      ref={dialogRef}
      className="repository-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="add-repository-title"
      onKeyDown={event => {
        if (event.key === "Escape") {
          event.preventDefault();
          onClose();
          return;
        }
        if (event.key !== "Tab") return;
        const controls = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
        ) ?? []);
        if (controls.length === 0) return;
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }}
    >
      <header className="modal-header">
        <div className="modal-title-group">
          <span className="modal-icon" aria-hidden="true"><GitBranch size={18} /></span>
          <div>
            <h2 id="add-repository-title">Add repository</h2>
            <p>Connect a GitHub repository to index and explore.</p>
          </div>
        </div>
        <button className="icon-button" type="button" aria-label="Close add repository dialog"
          title="Close" onClick={onClose}>
          <X size={18} />
        </button>
      </header>
      <AddRepositoryForm autoFocus onAdd={async url => {
        await onAdd(url);
        onClose();
      }} />
    </div>
  </div>;
}
