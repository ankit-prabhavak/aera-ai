import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown } from "@/components/markdown";

describe("Markdown", () => {
  it("renders bold text, lists and tables instead of raw syntax", () => {
    render(<Markdown text={"**Key points**\n\n- one\n- two\n\n| A | B |\n|---|---|\n| x | y |"} />);
    expect(screen.getByText("Key points").tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "A" })).toBeInTheDocument();
    expect(screen.queryByText(/\*\*/)).toBeNull();
  });

  it("turns <br> inside a table cell into a line break without rendering HTML", () => {
    const { container } = render(<Markdown text={"| H |\n|---|\n| one<br>two |"} />);
    expect(container.querySelector("td br")).not.toBeNull();
    expect(screen.queryByText(/<br>/)).toBeNull();
  });

  it("never renders links, images or raw HTML", () => {
    const { container } = render(
      <Markdown text={'[click](https://evil.example) ![x](https://evil.example/i.png) <script>alert(1)</script>'} />,
    );
    expect(container.querySelector("a")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText(/click/)).toBeInTheDocument();
  });

  it("keeps citation markers as text", () => {
    render(<Markdown text="Twenty days [1]." />);
    expect(screen.getByText("Twenty days [1].")).toBeInTheDocument();
  });
});
