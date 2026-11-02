import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RepositorySidebar } from "./RepositorySidebar";

afterEach(cleanup);

describe("RepositorySidebar", () => {
  it("selects a repository from the persistent library", async () => {
    const onSelect = vi.fn();
    render(
      <RepositorySidebar
        repositories={[{ id: "a", name: "widgets", status: "ready" }]}
        selectedRepositoryId={null}
        onSelect={onSelect}
        onRebuild={async () => {}}
      />
    );

    await userEvent.click(screen.getByRole("button", { name: "widgets · ready" }));

    expect(onSelect).toHaveBeenCalledWith("a");
  });

  it("keeps long names discoverable while showing the status beside them", () => {
    const name = "an-extremely-long-repository-name-with-many-segments-and-details";
    render(
      <RepositorySidebar
        repositories={[{ id: "a", name, status: "ready" }]}
        selectedRepositoryId="a"
        onSelect={() => {}}
        onRebuild={async () => {}}
      />
    );

    const button = screen.getByRole("button", { name: `${name} · ready` });
    expect(button).toHaveAttribute("aria-current", "true");
    expect(screen.getByText(name)).toHaveAttribute("title", name);
    expect(screen.getByText("ready")).toBeVisible();
  });

  it("filters repositories locally and reports an empty result", async () => {
    render(
      <RepositorySidebar
        repositories={[
          { id: "a", name: "frontend-app", status: "ready" },
          { id: "b", name: "data-pipeline", status: "indexing" }
        ]}
        selectedRepositoryId={null}
        onSelect={() => {}}
        onRebuild={async () => {}}
      />
    );

    await userEvent.type(screen.getByRole("searchbox", { name: "Search repositories" }), "data");
    expect(screen.queryByRole("button", { name: "frontend-app · ready" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "data-pipeline · indexing" })).toBeVisible();

    await userEvent.clear(screen.getByRole("searchbox", { name: "Search repositories" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search repositories" }), "missing");
    expect(screen.getByText("No repositories match your search.")).toBeVisible();
  });

  it("offers the supported rebuild action from a keyboard-accessible menu", async () => {
    const onRebuild = vi.fn().mockResolvedValue(undefined);
    render(
      <RepositorySidebar
        repositories={[{ id: "a", name: "widgets", status: "ready" }]}
        selectedRepositoryId="a"
        onSelect={() => {}}
        onRebuild={onRebuild}
      />
    );

    const menuButton = screen.getByRole("button", { name: "Repository actions for widgets" });
    expect(menuButton).toHaveAttribute("aria-haspopup", "menu");
    await userEvent.click(menuButton);
    await userEvent.click(screen.getByRole("menuitem", { name: "Rebuild index" }));

    expect(onRebuild).toHaveBeenCalledWith("a");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("moves focus into the actions menu and returns it on Escape", async () => {
    render(
      <RepositorySidebar
        repositories={[{ id: "a", name: "widgets", status: "ready" }]}
        selectedRepositoryId="a"
        onSelect={() => {}}
        onRebuild={async () => {}}
      />
    );

    const trigger = screen.getByRole("button", { name: "Repository actions for widgets" });
    await userEvent.click(trigger);
    expect(screen.getByRole("menuitem", { name: "Rebuild index" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
