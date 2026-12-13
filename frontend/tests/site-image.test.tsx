import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/images", () => ({
  IMAGES: {
    a: { alt: "A picture", description: "d", size: "s", src: "/images/a.jpg" },
    b: { alt: "A demo", description: "d", size: "s", video: "/images/demo.mp4", src: "/images/poster.jpg" },
    c: { alt: "Nothing", description: "Put a photo here", size: "1200 x 800" },
  },
}));

import { SiteImage } from "@/components/site-image";

describe("SiteImage", () => {
  it("renders a picture, a video with a poster, or a labelled placeholder", () => {
    const { container, rerender } = render(<SiteImage name={"a" as never} />);
    expect(screen.getByAltText("A picture")).toHaveAttribute("src", "/images/a.jpg");
    rerender(<SiteImage name={"b" as never} />);
    const video = container.querySelector("video")!;
    expect(video).toHaveAttribute("src", "/images/demo.mp4");
    expect(video).toHaveAttribute("poster", "/images/poster.jpg");
    expect(video).not.toHaveAttribute("controls"); // decorative looping demo
    rerender(<SiteImage name={"c" as never} />);
    expect(screen.getByRole("img", { name: /Put a photo here/ })).toBeInTheDocument();
  });
});

describe("SiteBackground", () => {
  it("renders nothing without a src and a decorative image with one", async () => {
    const { SiteBackground } = await import("@/components/site-image");
    const { container, rerender } = render(<SiteBackground name={"c" as never} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<SiteBackground name={"a" as never} />);
    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    expect(container.querySelector("img")).toHaveAttribute("src", "/images/a.jpg");
    expect(container.querySelector("span")).toBeNull(); // no colour veil over the picture
  });
});