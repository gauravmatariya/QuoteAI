import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { RouterProvider } from "../lib/router";
import { HomePage } from "../pages/HomePage";

describe("HomePage & Interactive Line Comparison Card", () => {
  it("renders grounded hero headline, primary CTAs, and interactive 304 vs 316 comparison", () => {
    render(
      <RouterProvider>
        <HomePage onOpenShortcuts={vi.fn()} />
      </RouterProvider>
    );

    expect(
      screen.getByRole("heading", { name: /From buyer enquiry to verified quote/i })
    ).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Try sample RFQ/i }).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Create workspace/i })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Sign in/i }).length).toBeGreaterThan(0);

    // Buyer enquiry line
    expect(screen.getByText(/M8 x 40 SS 316 hex bolt, 2 boxes/i)).toBeInTheDocument();

    // Default 304 candidate shows brick conflict banner ABOVE comparison & highlights grade cell
    expect(screen.getByTestId("conflict-banner-FST-HEX-M8-40-304")).toBeInTheDocument();
    const conflictGradeCell = screen.getByTestId("conflict-cell-grade");
    expect(conflictGradeCell).toHaveTextContent("SS 304");

    // Clicking SS 316 switches to verified match with unit conversion note
    const tab316 = screen.getByRole("tab", { name: /FST-HEX-M8-40-316/i });
    fireEvent.click(tab316);

    expect(screen.queryByTestId("conflict-banner-FST-HEX-M8-40-304")).not.toBeInTheDocument();
    expect(screen.getByText("100 pcs (50 pcs/box)")).toBeInTheDocument();
  });
});
