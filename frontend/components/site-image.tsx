import { ImageIcon } from "lucide-react";
/* eslint-disable @next/next/no-img-element -- slots hold arbitrary user-supplied files of unknown size */

import { IMAGES, type ImageName } from "@/lib/images";
import { cn } from "@/lib/utils";

/**
 * A named image slot. Renders the picture once `src` is set in lib/images.ts, and otherwise a labelled
 * placeholder describing exactly what to put here.
 */
export function SiteImage({
  name,
  className,
  onDark,
}: {
  name: ImageName;
  className?: string;
  onDark?: boolean;
}) {
  const slot: {
    src?: string;
    video?: string;
    alt: string;
    description: string;
    size: string;
  } = IMAGES[name];
  if (slot.video) {
    return (
      <div
      className={cn(
        "w-full overflow-hidden rounded-xl bg-black",
        className,
      )}
    >
      <video
        src={slot.video}
        poster={slot.src}
        aria-label={slot.alt}
        autoPlay
        muted
        loop
        playsInline
        preload="metadata"
        className="block h-full w-full object-contain"
      />
    </div>
    );
  }
  if (slot.src) {
    return (
      <img
        src={slot.src}
        alt={slot.alt}
        className={cn("h-full w-full rounded-xl object-cover", className)}
      />
    );
  }
  return (
    <div
      role="img"
      aria-label={`Image placeholder: ${slot.description}`}
      className={cn(
        "flex h-full min-h-48 w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed p-6 text-center",
        onDark
          ? "border-brand-foreground/30 bg-brand-foreground/5 text-brand-foreground/70"
          : "border-border bg-muted/60",
        className,
      )}
    >
      <ImageIcon
        className={cn("size-6", !onDark && "text-muted-foreground")}
        aria-hidden
      />
      <p className={cn("max-w-xs text-sm", !onDark && "text-muted-foreground")}>
        {slot.description}
      </p>
      <p
        className={cn(
          "text-xs",
          onDark ? "opacity-70" : "text-muted-foreground/80",
        )}
      >
        {slot.size}
      </p>
    </div>
  );
}

/** True once a slot has a picture, so callers can adjust the content that sits on top of it. */
export function hasBackground(name: ImageName): boolean {
  return Boolean((IMAGES[name] as { src?: string }).src);
}

/**
 * A decorative picture that fills its (relatively positioned) parent behind the content, shown in its
 * true colours. Renders nothing until a `src` is set for the slot.
 */
export function SiteBackground({ name }: { name: ImageName }) {
  const slot: { src?: string } = IMAGES[name] as { src?: string };
  if (!slot.src) return null;
  return (
    <img
      src={slot.src}
      alt=""
      aria-hidden
      className="absolute inset-0 size-full object-cover"
    />
  );
}
