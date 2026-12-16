import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

// shadcn/ui Button. Sizes follow the style guide: 36px default, 32px small, 40px large.
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-[color,background-color,border-color,box-shadow] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:border-ring disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4 cursor-pointer",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground shadow-xs hover:bg-primary/90",
        destructive:
          "border border-destructive/40 bg-background text-destructive shadow-xs hover:bg-destructive/10 focus-visible:ring-destructive/30",
        outline: "border bg-background shadow-xs hover:bg-accent hover:text-accent-foreground dark:bg-input/30 dark:border-input dark:hover:bg-input/50",
        secondary: "bg-secondary text-secondary-foreground shadow-xs hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground dark:hover:bg-accent/50",
        link: "h-auto px-0 py-0 text-brand underline underline-offset-4 decoration-brand/40 hover:decoration-brand",
      },
      size: {
        default: "h-9 px-4 py-2 has-[>svg]:px-3",
        sm: "h-8 gap-1.5 rounded-md px-3 has-[>svg]:px-2.5",
        lg: "h-10 rounded-md px-6 has-[>svg]:px-4",
        icon: "size-9",
      },
    },
    defaultVariants: { variant: "outline", size: "default" },
  },
);

type Variant = NonNullable<VariantProps<typeof buttonVariants>["variant"]>;

// The app's screens name a button's role with a word in className ("primary", "danger",
// "link"); those words pick the variant so every screen uses the same Button.
const LEGACY: Record<string, Variant> = { primary: "default", danger: "destructive", link: "link" };

function splitLegacy(className: string | undefined): [Variant | undefined, string | undefined] {
  if (!className) return [undefined, className];
  let variant: Variant | undefined;
  const rest = className
    .split(/\s+/)
    .filter((c) => {
      if (c in LEGACY) {
        variant = LEGACY[c];
        return false;
      }
      return true;
    })
    .join(" ");
  return [variant, rest || undefined];
}

export interface ButtonProps extends React.ComponentProps<"button">, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export function Button({ className, variant, size, asChild = false, ...props }: ButtonProps) {
  const [legacy, rest] = splitLegacy(className);
  const Comp = asChild ? Slot : "button";
  const v = variant ?? legacy;
  return (
    <Comp
      data-slot="button"
      data-variant={v ?? "outline"}
      className={cn(buttonVariants({ variant: v, size: v === "link" ? null : size }), rest)}
      {...props}
    />
  );
}
