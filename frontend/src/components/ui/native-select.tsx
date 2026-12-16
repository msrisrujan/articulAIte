import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * shadcn/ui Native Select: a real <select> styled like the other fields, so keyboard,
 * screen reader and test behaviour stay the browser's own.
 */
export function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "h-9 min-w-0 max-w-full cursor-pointer appearance-none rounded-md border border-input bg-background bg-[image:var(--select-chevron)] bg-[length:16px] bg-[position:right_0.6rem_center] bg-no-repeat py-1 pr-9 pl-3 text-base shadow-xs transition-[color,box-shadow] outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 md:text-sm dark:bg-input/30 [&[multiple]]:h-auto [&[multiple]]:bg-none [&[multiple]]:pr-3",
        className,
      )}
      {...props}
    />
  );
}
