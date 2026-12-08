import { describe, expect, it } from "vitest";

import { formatBytes, MAX_UPLOAD_BYTES, validateFile } from "@/lib/uploads";

describe("validateFile", () => {
  it.each(["a.pdf", "B.DOCX", "notes.txt", "readme.md", "data.csv"])("accepts %s", (name) => {
    expect(validateFile({ name, size: 100 })).toBeNull();
  });

  it.each(["virus.exe", "page.html", "archive.zip", "noextension", "a.pdf.exe"])("rejects %s", (name) => {
    expect(validateFile({ name, size: 100 })).toMatch(/unsupported type/);
  });

  it("rejects empty and oversized files", () => {
    expect(validateFile({ name: "a.txt", size: 0 })).toMatch(/empty/);
    expect(validateFile({ name: "a.txt", size: MAX_UPLOAD_BYTES + 1 })).toMatch(/larger than 20 MiB/);
    expect(validateFile({ name: "a.txt", size: MAX_UPLOAD_BYTES })).toBeNull();
  });
});

describe("formatBytes", () => {
  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
});
