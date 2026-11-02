import { useState } from "react";

export function AddRepositoryForm({ onAdd, autoFocus = false }: {
  onAdd: (url: string) => Promise<void>;
  autoFocus?: boolean;
}) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  return <form className="add-repository-form" onSubmit={async event => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onAdd(url);
      setUrl("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Repository import failed");
    } finally {
      setBusy(false);
    }
  }}>
    <label htmlFor="repository-url">GitHub repository URL</label>
    <input
      id="repository-url"
      aria-label="GitHub repository URL"
      autoFocus={autoFocus}
      autoComplete="url"
      placeholder="https://github.com/owner/repository"
      required
      type="url"
      value={url}
      onChange={event => setUrl(event.target.value)}
    />
    <p className="form-hint">Public repositories work immediately. Private repositories use the server's GitHub access.</p>
    {error && <p className="form-error" role="alert">{error}</p>}
    <button className="modal-submit" disabled={busy}>{busy ? "Adding…" : "Add repository"}</button>
  </form>;
}
