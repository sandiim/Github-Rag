import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CitationList } from "./CitationList";

describe("CitationList", () => {
  it("renders a citation as a commit-pinned external link", () => {
    render(
      <CitationList
        citations={[
          {
            path: "src/app.py",
            startLine: 10,
            endLine: 14,
            url: "https://github.com/acme/widgets/blob/abc/src/app.py#L10-L14"
          }
        ]}
      />
    );

    const link = screen.getByRole("link", { name: "Citation 1: src/app.py, lines 10 to 14" });
    expect(link).toHaveAttribute("href", expect.stringContaining("/blob/abc/"));
    expect(link).toHaveAttribute("title", "src/app.py");
    expect(link).toHaveTextContent("[1]app.pyL10-14");
    expect(link).not.toHaveTextContent("src/app.py");
  });
});
