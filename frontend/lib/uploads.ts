/** Client-side upload pre-checks for fast feedback. The backend re-validates everything
 * (extension, content signature, size) and is the only authority. */
export const ALLOWED_EXTENSIONS = ["pdf", "docx", "txt", "md", "csv"] as const;
export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

export function validateFile(file: Pick<File, "name" | "size">): string | null {
  const ext = file.name.includes(".") ? file.name.split(".").pop()!.toLowerCase() : "";
  if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(ext)) {
    return `${file.name}: unsupported type. Allowed: ${ALLOWED_EXTENSIONS.join(", ")}`;
  }
  if (file.size === 0) return `${file.name}: the file is empty`;
  if (file.size > MAX_UPLOAD_BYTES) return `${file.name}: larger than ${MAX_UPLOAD_BYTES / (1024 * 1024)} MiB`;
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
