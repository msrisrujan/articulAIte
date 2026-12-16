import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * A native range input drawn with the app's tokens. It stays a real `<input type="range">`,
 * so arrow keys, Page Up/Down, Home/End and screen readers behave as the browser does, and
 * nothing injects style tags (the page policy refuses them). Pass `aria-valuetext` with units.
 */
export function Slider({ className, ...props }: Omit<React.ComponentProps<"input">, "type">) {
  return (
    <input
      type="range"
      data-slot="slider"
      className={cn(
        "h-2 w-full min-w-0 cursor-pointer appearance-auto rounded-full accent-brand outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
