import * as React from "react";
import { cn } from "@/lib/utils";

const FIELD =
  "h-9 min-w-0 max-w-full rounded-md border border-input bg-background px-3 py-1 text-base shadow-xs transition-[color,box-shadow] outline-none placeholder:text-muted-foreground selection:bg-primary selection:text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50 md:text-sm dark:bg-input/30 focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-destructive/20";

const CHOICE =
  "size-4 shrink-0 cursor-pointer accent-brand outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50";

const FILE =
  "w-full max-w-full text-sm text-muted-foreground file:mr-3 file:h-9 file:cursor-pointer file:rounded-md file:border file:border-input file:bg-background file:px-3 file:text-sm file:font-medium file:text-foreground file:shadow-xs hover:file:bg-accent focus-visible:outline-none focus-visible:file:ring-[3px] focus-visible:file:ring-ring/50";

/** shadcn/ui Input. Checkboxes and radio buttons stay native controls in the brand colour. */
export function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  const style =
    type === "checkbox" || type === "radio"
      ? CHOICE
      : type === "file"
        ? FILE
        : type === "number"
          ? cn(FIELD, "w-32 tabular-nums")
          : type === "date"
            ? cn(FIELD, "w-44")
            : FIELD;
  return <input type={type} data-slot="input" className={cn(style, className)} {...props} />;
}
