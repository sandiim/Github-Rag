import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { ApiClient } from "./api-client/client";

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("welcome workspace", () => {
  it("returns to the welcome screen from the clickable Repository Rag brand", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    render(<App />);

    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    expect(await screen.findByRole("heading", { name: "widgets" })).toBeVisible();

    const brand = screen.getByRole("button", { name: "Go to welcome page" });
    expect(brand).toHaveTextContent("Repository Rag");
    await userEvent.click(brand);

    expect(await screen.findByRole("main", { name: "Repository RAG welcome" })).toBeVisible();
  });

  it("filters and selects an existing repository from the quick selector", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "frontend-app", status: "ready" },
      { id: "repo-2", name: "data-pipeline", status: "indexing" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "data-pipeline", messages: [] });
    render(<App />);

    const welcome = await screen.findByRole("main", { name: "Repository RAG welcome" });
    expect(within(welcome).getByRole("heading", { name: "Understand any codebase." })).toBeVisible();
    const search = within(welcome).getByRole("combobox", { name: "Search connected repositories" });
    await userEvent.type(search, "data");
    expect(within(welcome).queryByRole("option", { name: /frontend-app/ })).not.toBeInTheDocument();
    await userEvent.click(within(welcome).getByRole("option", { name: "data-pipeline · indexing" }));

    expect(await screen.findByRole("heading", { name: "data-pipeline" })).toBeVisible();
  });

  it("opens the existing add repository dialog from the welcome action", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    render(<App />);

    await userEvent.click(await screen.findByRole("button", { name: "Connect a new GitHub repository" }));

    expect(screen.getByRole("dialog", { name: "Add repository" })).toBeVisible();
  });

  it("shows a loading state while repositories are being fetched", () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockReturnValue(new Promise(() => {}));
    render(<App />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading repositories");
  });

  it("shows repository loading errors within the welcome screen", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockRejectedValue(new Error("Repository service unavailable"));
    render(<App />);

    const welcome = await screen.findByRole("main", { name: "Repository RAG welcome" });
    expect(within(welcome).getByRole("alert")).toHaveTextContent("Repository service unavailable");
  });

  it("shows an honest empty state and informational feature cards", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    render(<App />);

    const welcome = await screen.findByRole("main", { name: "Repository RAG welcome" });
    expect(within(welcome).getByText("No repositories connected yet.")).toBeVisible();
    expect(within(welcome).getByRole("heading", { name: "Explore Architecture" })).toBeVisible();
    expect(within(welcome).getByRole("heading", { name: "Ask About Code" })).toBeVisible();
    expect(within(welcome).getByRole("heading", { name: "Verify Answers" })).toBeVisible();
  });
});

describe("streaming chat", () => {
  it("shows draft text, then a linked checkpoint, then the saved answer", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    const citation = {
      path: "src/app.py", startLine: 10, endLine: 10,
      url: "https://github.com/acme/widgets/blob/abc/src/app.py#L10-L10"
    };
    let continueStream: (() => void) | undefined;
    const askStream = vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(async (_id, _question, onEvent) => {
      onEvent({ type: "status", stage: "generating" });
      onEvent({ type: "delta", text: "The app " });
      await new Promise<void>(resolve => { continueStream = resolve; });
      onEvent({ type: "checkpoint", text: "The app [src/app.py:10-10]", citations: [citation] });
      onEvent({ type: "complete", text: "The app [src/app.py:10-10]", citations: [citation] });
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Ask about this repository" })).toBeEnabled());
    fireEvent.change(screen.getByRole("textbox", { name: "Ask about this repository" }), {
      target: { value: "Where is the app?" }
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(screen.getByText("The app")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(await screen.findByText("Waiting for more")).toHaveAttribute("role", "status");
    continueStream?.();
    await waitFor(() => expect(screen.getByRole("link", {
      name: "Citation 1: src/app.py, lines 10 to 10"
    }))
      .toHaveAttribute("href", citation.url));
    expect(askStream).toHaveBeenCalledOnce();
    const composer = screen.getByRole("textbox", { name: "Ask about this repository" });
    await waitFor(() => expect(composer).toBeEnabled());
    fireEvent.change(composer, { target: { value: "Follow-up question" } });
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
  });

  it("removes an unsaved draft and shows an error if generation fails", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(async (_id, _question, onEvent) => {
      onEvent({ type: "delta", text: "Unverified draft" });
      onEvent({ type: "error", message: "Answer generation failed. Please try again." });
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Ask about this repository" })).toBeEnabled());
    fireEvent.change(screen.getByRole("textbox", { name: "Ask about this repository" }), {
      target: { value: "Where?" }
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Answer generation failed");
    await waitFor(() => expect(screen.queryByText("Unverified draft")).not.toBeInTheDocument());
    expect(screen.getByRole("textbox", { name: "Ask about this repository" })).toHaveValue("Where?");
  });

  it("aborts the old answer when another repository is selected", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" },
      { id: "repo-2", name: "gadgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "repo", messages: [] });
    let oldSignal: AbortSignal | undefined;
    vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(async (_id, _question, onEvent, signal) => {
      oldSignal = signal;
      onEvent({ type: "delta", text: "Old draft" });
      await new Promise<void>((_resolve, reject) => {
        signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
      });
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Ask about this repository" })).toBeEnabled());
    fireEvent.change(screen.getByRole("textbox", { name: "Ask about this repository" }), {
      target: { value: "Where?" }
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Old draft");

    fireEvent.click(screen.getByRole("button", { name: "gadgets · ready" }));

    await waitFor(() => expect(oldSignal?.aborted).toBe(true));
    await waitFor(() => expect(screen.queryByText("Old draft")).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { name: "gadgets" })).toBeInTheDocument();
  });
});

describe("resizable sidebars", () => {
  it("opens the add repository modal and keeps it open when submission fails", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    vi.spyOn(ApiClient.prototype, "addRepository").mockRejectedValue(new Error("Repository URL is invalid"));
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Add repository" }));
    const dialog = screen.getByRole("dialog", { name: "Add repository" });
    const input = screen.getByRole("textbox", { name: "GitHub repository URL" });
    expect(dialog).toBeVisible();
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: "https://github.com/acme/widgets" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add repository" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Repository URL is invalid");
    expect(screen.getByRole("dialog", { name: "Add repository" })).toBeVisible();
  });

  it("adds and selects a repository from the modal", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    vi.spyOn(ApiClient.prototype, "addRepository").mockResolvedValue({
      id: "repo-1", name: "widgets", status: "queued"
    });
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    render(<App />);

    await userEvent.click(await screen.findByRole("button", { name: "Add repository" }));
    const dialog = screen.getByRole("dialog", { name: "Add repository" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "GitHub repository URL" }),
      "https://github.com/acme/widgets");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add repository" }));

    expect(await screen.findByRole("heading", { name: "widgets" })).toBeVisible();
    expect(screen.queryByRole("dialog", { name: "Add repository" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "widgets · queued" })).toHaveAttribute("aria-current", "true");
  });

  it("reports a repository rebuild failure from the actions menu", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "rebuild").mockRejectedValue(new Error("Rebuild unavailable"));
    render(<App />);

    await userEvent.click(await screen.findByRole("button", { name: "Repository actions for widgets" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Rebuild index" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Rebuild unavailable");
  });

  it("closes the add repository modal with Escape and restores trigger focus", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    render(<App />);

    const trigger = await screen.findByRole("button", { name: "Add repository" });
    await userEvent.click(trigger);
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Add repository" }), { key: "Escape" });

    expect(screen.queryByRole("dialog", { name: "Add repository" })).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it("restores the resized sidebar width and conversation after collapsing", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({
      title: "widgets", messages: [{ role: "assistant", content: "Saved answer", citations: [] }]
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    await screen.findByText("Saved answer");
    const sidebar = screen.getByRole("complementary", { name: "Repository sidebar" });

    const handle = screen.getByRole("separator", { name: "Resize repository sidebar" });
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle).toHaveAttribute("aria-valuenow", "336");
    fireEvent.click(screen.getByRole("button", { name: "Close sidebar" }));

    const app = document.querySelector(".app");
    expect(app).toHaveClass("sidebar-collapsed");
    const openButton = screen.getByRole("button", { name: "Open sidebar" });
    expect(openButton).toBeVisible();
    await waitFor(() => expect(openButton).toHaveFocus());
    expect(document.querySelector("#repository-sidebar")).toBe(sidebar);
    expect(screen.getByText("Saved answer")).toBeInTheDocument();
    expect(screen.queryByRole("separator", { name: "Resize repository sidebar" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open sidebar" }));
    expect(app).not.toHaveClass("sidebar-collapsed");
    await waitFor(() => expect(screen.getByRole("button", { name: "Close sidebar" })).toHaveFocus());
    expect(screen.getByRole("separator", { name: "Resize repository sidebar" }))
      .toHaveAttribute("aria-valuenow", "336");
    expect(document.querySelector("#repository-sidebar")).toBe(sidebar);
    expect(screen.getByText("Saved answer")).toBeInTheDocument();
  });

  it("stays expanded on desktop when selecting another repository", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" },
      { id: "repo-2", name: "gadgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockImplementation(async id => ({
      title: id, messages: [{ role: "assistant", content: `Answer for ${id}`, citations: [] }]
    }));
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    await screen.findByText("Answer for repo-1");
    fireEvent.click(screen.getByRole("button", { name: "gadgets · ready" }));
    await screen.findByText("Answer for repo-2");

    expect(document.querySelector(".app")).not.toHaveClass("sidebar-collapsed");
    expect(screen.getByRole("button", { name: "Close sidebar" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Close sidebar" }));
    expect(screen.getByText("Answer for repo-2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open sidebar" }));
    expect(screen.getByText("Answer for repo-2")).toBeInTheDocument();
  });

  it("closes the mobile overlay after selecting a repository", async () => {
    vi.stubGlobal("innerWidth", 390);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    render(<App />);

    fireEvent.click(screen.getByRole("button", { name: "Open sidebar" }));
    expect(screen.getByRole("complementary", { name: "Repository sidebar" })).toHaveClass("open");
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    expect(screen.getByRole("complementary", { name: "Repository sidebar" })).not.toHaveClass("open");
    expect(document.querySelector(".app")).not.toHaveClass("sidebar-collapsed");
  });

  it("keeps the repository list and form in a dedicated sidebar scroll area", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue(
      Array.from({ length: 30 }, (_, index) => ({
        id: `repo-${index}`, name: `very-long-repository-name-${index}-with-extra-details`, status: "ready"
      }))
    );
    render(<App />);

    await screen.findByRole("button", {
      name: "very-long-repository-name-29-with-extra-details · ready"
    });
    const sidebar = screen.getByRole("complementary", { name: "Repository sidebar" });
    const content = sidebar.querySelector(".sidebar-content");
    if (!content) throw new Error("Sidebar scroll content was not rendered");
    expect(content.querySelectorAll(".repo-select")).toHaveLength(30);
    expect(content).toContainElement(screen.getByRole("button", { name: "Add repository" }));
    expect(content).not.toContainElement(screen.queryByRole("textbox", { name: "GitHub repository URL" }));
    expect(content).not.toContainElement(screen.getByRole("separator", { name: "Resize repository sidebar" }));
  });

  it("resizes the repository sidebar with the keyboard and pointer", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([]);
    render(<App />);

    const handle = screen.getByRole("separator", { name: "Resize repository sidebar" });
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle).toHaveAttribute("aria-valuenow", "336");
    expect(document.querySelector(".app")).toHaveStyle("--sidebar-width: 336px");

    fireEvent.pointerDown(handle, { clientX: 336, pointerId: 1, button: 0 });
    fireEvent.pointerMove(window, { clientX: 380, pointerId: 1 });
    fireEvent.pointerUp(window, { pointerId: 1 });
    expect(handle).toHaveAttribute("aria-valuenow", "380");

    fireEvent.keyDown(handle, { key: "Home" });
    expect(handle).toHaveAttribute("aria-valuenow", "220");
    fireEvent.keyDown(handle, { key: "End" });
    expect(handle).toHaveAttribute("aria-valuenow", "480");
  });

  it("resizes the source preview from its left edge", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    const citation = {
      path: "src/app.py", startLine: 1, endLine: 1,
      url: "https://github.com/acme/widgets/blob/abc/src/app.py#L1-L1"
    };
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [
      { role: "assistant", content: "See [src/app.py:1-1].", citations: [citation] }
    ] });
    vi.spyOn(ApiClient.prototype, "source").mockResolvedValue({
      path: citation.path, commitSha: "abc", content: "print('hello')"
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    fireEvent.click(await screen.findByRole("link", {
      name: "Citation 1: src/app.py, lines 1 to 1"
    }));

    const handle = screen.getByRole("separator", { name: "Resize source preview" });
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle).toHaveAttribute("aria-valuenow", "466");
    expect(screen.getByRole("complementary", { name: "Source preview" }))
      .toHaveStyle("--source-width: 466px");

    fireEvent.pointerDown(handle, { clientX: 1000, pointerId: 2, button: 0 });
    fireEvent.pointerMove(window, { clientX: 950, pointerId: 2 });
    fireEvent.pointerUp(window, { pointerId: 2 });
    expect(handle).toHaveAttribute("aria-valuenow", "516");
  });

  it("uses the visible preview width when the window narrows", async () => {
    vi.stubGlobal("innerWidth", 1440);
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" }
    ]);
    const citation = {
      path: "src/app.py", startLine: 1, endLine: 1,
      url: "https://github.com/acme/widgets/blob/abc/src/app.py#L1-L1"
    };
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [
      { role: "assistant", content: "See [src/app.py:1-1].", citations: [citation] }
    ] });
    vi.spyOn(ApiClient.prototype, "source").mockResolvedValue({
      path: citation.path, commitSha: "abc", content: "print('hello')"
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    fireEvent.click(await screen.findByRole("link", {
      name: "Citation 1: src/app.py, lines 1 to 1"
    }));
    vi.stubGlobal("innerWidth", 1000);
    fireEvent(window, new Event("resize"));

    const handle = screen.getByRole("separator", { name: "Resize source preview" });
    expect(handle).toHaveAttribute("aria-valuenow", "440");
    fireEvent.pointerDown(handle, { clientX: 600, pointerId: 3, button: 0 });
    fireEvent.pointerMove(window, { clientX: 620, pointerId: 3 });
    fireEvent.pointerUp(window, { pointerId: 3 });
    expect(handle).toHaveAttribute("aria-valuenow", "420");
  });
});


describe("agent mode", () => {
  afterEach(() => localStorage.removeItem("repository-rag-mode"));

  it("streams execution, permits switching back and restores saved fallback details", async () => {
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" },
    ]);
    const history = vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    vi.spyOn(ApiClient.prototype, "agentAvailability").mockResolvedValue({ available: true, reason: null });
    const trace = {
      event: "agent_tool_execution", request_id: "request-1", elapsed_ms: 1,
      tool: "read_file", status: "running",
    };
    const report = {
      request_id: "request-1", requested_mode: "agent" as const, actual_mode: "rag_fallback" as const,
      repository_id: "repo-1", commit_sha: "abc", model: "local model", first_event_ms: 0,
      precommit_ms: 5, tool_budget: 4, fallback_reason: "insufficient_agent_evidence",
      citation_validation: "complete", citation_count: 0, events: [trace],
    };
    let finish: (() => void) | undefined;
    const stream = vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(
      async (_id, _question, emit, _signal, mode) => {
        expect(mode).toBe("agent");
        emit({ type: "execution", event: trace });
        await new Promise<void>(resolve => { finish = resolve; });
        emit({ type: "complete", text: "Saved answer", citations: [], execution: report });
      }
    );
    const first = render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    const header = screen.getByRole("heading", { name: "widgets" }).closest("header")!;
    expect(within(header).getByRole("button", { name: "Traditional RAG" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Agentic RAG" }));
    await screen.findByText("Agent available");
    expect(screen.queryByRole("button", { name: "Retry Connection" })).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Ask about this repository" }), "Explain widgets");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(stream).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Traditional RAG" })).toBeEnabled();
    expect(await screen.findByText("Live execution timeline")).toBeVisible();
    expect(screen.getByRole("button", { name: "Stop generation" })).toBeVisible();
    finish?.();
    expect(await screen.findByText("Saved answer")).toBeVisible();
    expect(screen.getByText("RAG fallback", { selector: ".execution-mode" })).toBeVisible();

    first.unmount();
    history.mockResolvedValue({ title: "widgets", messages: [
      { role: "assistant", content: "Saved answer", citations: [], execution: report },
      { role: "assistant", content: "Old answer", citations: [] },
    ] });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    expect(await screen.findByText("Old answer")).toBeVisible();
    expect(screen.getByRole("button", { name: "Agentic RAG" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByText("Execution details")).toHaveLength(1);
  });

  it("blocks only Agentic submission when Qwen is missing and preserves the Traditional draft", async () => {
    localStorage.setItem("repository-rag-mode", "agent");
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" },
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    vi.spyOn(ApiClient.prototype, "agentAvailability").mockResolvedValue({ available: true, reason: null });
    vi.spyOn(ApiClient.prototype, "modelAvailability").mockResolvedValue({
      traditional: { model: "github-rag-llama3.1:8k", available: true, reason: null },
      agent: { model: "github-rag-qwen:8k", available: false, reason: "model_missing" },
    });
    const send = vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(async (_, __, onEvent) => {
      onEvent({ type: "complete", text: "Traditional answer", citations: [] });
    });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    const qwen = await screen.findByText("Qwen 27B");
    expect(qwen.closest('[role="status"]')).toHaveTextContent("Model unavailable");
    expect(screen.getByRole("button", { name: "Retry Model Check" })).toBeVisible();
    const input = screen.getByRole("textbox");
    await userEvent.type(input, "Keep this draft");
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Traditional RAG" }));
    const llama = await screen.findByText("Llama 3.1 8B");
    expect(llama.closest('[role="status"]')).toHaveTextContent("Llama 3.1 8B · 8K context · Installed");
    expect(input).toHaveValue("Keep this draft");
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(send).toHaveBeenCalledWith("repo-1", "Keep this draft", expect.any(Function),
      expect.any(AbortSignal), "traditional");
  });

  it("preserves a draft while MCP is offline and sends it through Traditional RAG after switching", async () => {
    localStorage.setItem("repository-rag-mode", "agent");
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([{ id: "repo-1", name: "widgets", status: "ready" }]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "widgets", messages: [] });
    vi.spyOn(ApiClient.prototype, "agentAvailability").mockResolvedValue({ available: false, reason: "mcp_unavailable" });
    const stream = vi.spyOn(ApiClient.prototype, "askStream").mockImplementation(
      async (_id, question, emit, _signal, mode) => {
        expect(question).toBe("Explain the widgets");
        expect(mode).toBe("traditional");
        emit({ type: "complete", text: "Traditional answer", citations: [] });
      }
    );
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    expect(await screen.findByText(/MCP is unavailable/)).toBeVisible();
    const composer = screen.getByRole("textbox", { name: "Ask about this repository" });
    await userEvent.type(composer, "Explain the widgets");
    expect(composer).toHaveValue("Explain the widgets");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    fireEvent.submit(composer.closest("form")!);
    expect(stream).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Traditional RAG" }));
    expect(composer).toHaveValue("Explain the widgets");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Traditional answer")).toBeVisible();
  });

  it("rechecks after a restart, distinguishes denial, and clears stale availability on repository change", async () => {
    localStorage.setItem("repository-rag-mode", "agent");
    vi.spyOn(ApiClient.prototype, "repositories").mockResolvedValue([
      { id: "repo-1", name: "widgets", status: "ready" },
      { id: "repo-2", name: "other", status: "ready" },
    ]);
    vi.spyOn(ApiClient.prototype, "conversation").mockResolvedValue({ title: "repo", messages: [] });
    let finishCheck: ((status: { available: boolean; reason: string }) => void) | undefined;
    const availability = vi.spyOn(ApiClient.prototype, "agentAvailability")
      .mockReturnValueOnce(new Promise(resolve => { finishCheck = resolve; }))
      .mockResolvedValueOnce({ available: true, reason: null })
      .mockResolvedValue({ available: false, reason: "repository_not_allowlisted" });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "widgets · ready" }));
    expect(await screen.findByText("Checking agent availability…")).toBeVisible();
    const composer = screen.getByRole("textbox", { name: "Ask about this repository" });
    await userEvent.type(composer, "Draft after restart");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Retry Connection" })).not.toBeInTheDocument();
    finishCheck?.({ available: false, reason: "mcp_unavailable" });
    expect(await screen.findByText(/MCP is unavailable/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry Connection" }));
    expect(await screen.findByText("Agent available")).toBeVisible();
    expect(composer).toHaveValue("Draft after restart");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
    await userEvent.click(await screen.findByRole("button", { name: "other · ready" }));
    expect(await screen.findByText("Repository is outside the MCP allowlist.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Retry Connection" })).not.toBeInTheDocument();
    expect(availability).toHaveBeenLastCalledWith("repo-2", expect.any(AbortSignal));
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(composer).toBeEnabled();
  });
});
