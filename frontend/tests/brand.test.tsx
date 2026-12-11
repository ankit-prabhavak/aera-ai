import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Brand, Wordmark } from "@/components/brand";

describe("Brand", () => {
  it("links home with an accessible name, and the wordmark reads as AERA", () => {
    render(<Brand href="/dashboard" />);
    expect(screen.getByRole("link", { name: "AERA home" })).toHaveAttribute("href", "/dashboard");
    expect(screen.getByText("AERA")).toHaveClass("sr-only");
  });

  it("hides the stylised lowercase text from assistive technology", () => {
    const { container } = render(<Wordmark />);
    expect(container.querySelector('[aria-hidden="true"]')).toHaveTextContent("aera");
  });
});
