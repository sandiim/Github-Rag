import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClient } from "../../api-client/client";
import { SourceViewer } from "./SourceViewer";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const citation = {
  path: "src/my file.py", startLine: 2, endLine: 3,
  url: "https://github.com/acme/widgets/blob/abc123/src/my%20file.py#L2-L3"
};
const resizeProps = { width: 450, onResize: () => {}, maxWidth: () => 680 };

describe("SourceViewer", () => {
  it("shows indexed source with numbered highlighted lines and a commit-pinned GitHub link", async () => {
    const scrollIntoView = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrollIntoView;
    vi.spyOn(ApiClient.prototype, "source").mockResolvedValue({
      path: citation.path, commitSha: "abc123", content: "first\nsecond\nthird\nfourth"
    });

    render(<SourceViewer repositoryId="repo-1" citation={citation} onClose={() => {}} {...resizeProps} />);

    const line = await screen.findByText("second");
    expect(line.closest(".source-line")).toHaveClass("is-cited");
    expect(screen.getByText("third").closest(".source-line")).toHaveClass("is-cited");
    expect(screen.getByText("first").closest(".source-line")).not.toHaveClass("is-cited");
    expect(within(line.closest(".source-line") as HTMLElement).getByText("2")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open on GitHub/ })).toHaveAttribute("href", citation.url);
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ block: "center" }));
  });

  it("reuses the file when another citation in the same file is opened", async () => {
    const source = vi.spyOn(ApiClient.prototype, "source").mockResolvedValue({
      path: citation.path, commitSha: "abc123", content: "first\nsecond\nthird"
    });
    const { rerender } = render(<SourceViewer repositoryId="repo-2" citation={citation} onClose={() => {}} {...resizeProps} />);
    await screen.findByText("second");
    rerender(<SourceViewer repositoryId="repo-2" citation={{ ...citation, startLine: 1, endLine: 1 }} onClose={() => {}} {...resizeProps} />);

    await waitFor(() => expect(screen.getByText("first").closest(".source-line")).toHaveClass("is-cited"));
    expect(source).toHaveBeenCalledTimes(1);
    expect(source).toHaveBeenCalledWith("repo-2", "abc123", "src/my file.py");
  });

  it("shows an external fallback when the indexed source is unavailable", async () => {
    vi.spyOn(ApiClient.prototype, "source").mockRejectedValue(new Error("Source file was not found"));

    render(<SourceViewer repositoryId="missing-repo" citation={citation} onClose={() => {}} {...resizeProps} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Source file was not found");
    expect(screen.getByRole("link", { name: "View on GitHub instead" })).toHaveAttribute("href", citation.url);
  });
});
