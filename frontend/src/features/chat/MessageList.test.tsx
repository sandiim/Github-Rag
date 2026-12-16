import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MessageList } from "./MessageList";
import type { Citation, Message } from "../../types/api";

const citation: Citation = {
  path: "stat.Rmd",
  startLine: 141,
  endLine: 220,
  url: "https://github.com/sandiim/R_analyse_multivari-e/blob/abc/stat.Rmd#L141-L220"
};

function listElement(
  messages: Message[],
  streaming: Parameters<typeof MessageList>[0]["streaming"] = null,
  onCitationClick: (citation: Citation) => void = () => {}
) {
  return (
    <MessageList
      messages={messages}
      streaming={streaming}
      onScrollToBottom={() => {}}
      onCitationClick={onCitationClick}
    />
  );
}

afterEach(cleanup);

describe("MessageList", () => {
  it("renders verified source markers as inline citation links without a trailing list", () => {
    render(listElement([{
      role: "assistant",
      content: "Preparation [stat.Rmd:141-220].\n\nAnalysis [stat.Rmd:141-220]. Unknown [other.Rmd:1-2].",
      citations: [citation]
    }]));

    const answer = screen.getByRole("article");
    const links = within(answer).getAllByRole("link");
    expect(links).toHaveLength(2);
    links.forEach(link => {
      expect(link).toHaveAttribute("href", citation.url);
      expect(link).toHaveAccessibleName("Citation 1: stat.Rmd, lines 141 to 220");
      expect(link).toHaveTextContent("[1]stat.RmdL141-220");
    });
    expect(answer).toHaveTextContent("Unknown [other.Rmd:1-2].");
    expect(within(answer).queryByRole("list")).not.toBeInTheDocument();
  });

  it("opens the source viewer when an inline citation link is clicked", async () => {
    const onCitationClick = vi.fn();
    render(listElement(
      [{ role: "assistant", content: "Preparation [stat.Rmd:141-220].", citations: [citation] }],
      null,
      onCitationClick
    ));

    await userEvent.click(screen.getByRole("link", {
      name: "Citation 1: stat.Rmd, lines 141 to 220"
    }));
    expect(onCitationClick).toHaveBeenCalledWith(citation);
  });

  it("keeps the source list for an older answer without inline markers", () => {
    render(listElement([{
      role: "assistant", content: "An older answer.", citations: [citation]
    }]));

    expect(screen.getByRole("list"))
      .toContainElement(screen.getByRole("link", {
        name: "Citation 1: stat.Rmd, lines 141 to 220"
      }));
  });

  it("shows a calm waiting status beside a provisional answer", () => {
    const { rerender } = render(listElement(
      [{ role: "assistant", content: "", citations: [] }],
      { stage: "retrieving", waiting: true }
    ));

    expect(screen.getByRole("status")).toHaveTextContent("Searching repository");
    rerender(listElement(
      [{ role: "assistant", content: "A draft", citations: [] }],
      { stage: "generating", waiting: true }
    ));
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for more");
    rerender(listElement(
      [{ role: "assistant", content: "A draft", citations: [] }],
      { stage: "generating", waiting: false }
    ));
    const idleStatus = screen.getByRole("status");
    expect(idleStatus).toHaveTextContent("Waiting for more");
    expect(idleStatus).toHaveClass("is-idle");
    rerender(listElement([{ role: "assistant", content: "A draft", citations: [] }], null));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});

it("renders verified structural links without creating line citations", () => {
  const onCitationClick = vi.fn();
  render(<MessageList
    messages={[{
      role: "assistant",
      content: "Indexed contents:\n\n- [README.md](https://github.com/pallets/markupsafe/blob/abc/README.md)\n- [src](https://github.com/pallets/markupsafe/tree/abc/src)/",
      citations: [],
      execution: {
        actual_mode: "agent", requested_mode: "agent", request_id: "structure", repository_id: "repo",
        commit_sha: "abc", model: "legacy-model", fallback_reason: null, tool_budget: 4, citation_count: 0,
        citation_validation: "not_required", first_event_ms: 0, precommit_ms: 1,
        events: [{ event: "agent_structure_grounded", request_id: "structure", elapsed_ms: 1, structure_count: 1 }],
      },
    }]}
    onScrollToBottom={() => {}}
    onCitationClick={onCitationClick}
  />);
  expect(screen.getByRole("link", { name: "README.md" })).toHaveAttribute("href",
    "https://github.com/pallets/markupsafe/blob/abc/README.md");
  expect(screen.getByRole("link", { name: "src" })).toHaveAttribute("href",
    "https://github.com/pallets/markupsafe/tree/abc/src");
  expect(screen.getByText("No source citations required")).toBeInTheDocument();
  expect(screen.getByText("Configured model")).toBeInTheDocument();
  expect(screen.getByText("legacy-model")).toBeInTheDocument();
  expect(onCitationClick).not.toHaveBeenCalled();
});
