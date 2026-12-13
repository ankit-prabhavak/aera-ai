import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom implements window.scrollTo but not Element.prototype.scrollTo, which the chat panel calls
// to keep the latest message in view. A no-op is enough: tests do not assert on scroll position.
if (typeof Element.prototype.scrollTo !== "function") {
  Element.prototype.scrollTo = () => {};
}

afterEach(() => cleanup());