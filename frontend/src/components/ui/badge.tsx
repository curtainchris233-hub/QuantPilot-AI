import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

export const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-micro font-medium transition-colors",
  {
    variants: {
      variant: {
        default: "border-transparent bg-accent text-white",
        secondary: "border-line bg-canvas text-inkSoft",
        accent: "border-blue-200 bg-accentSoft text-accentStrong",
        positive: "border-emerald-200 bg-positiveSoft text-positive",
        negative: "border-red-200 bg-negativeSoft text-negative",
        caution: "border-amber-200 bg-cautionSoft text-amber-800",
        outline: "border-lineStrong bg-white text-inkSoft",
      },
    },
    defaultVariants: {
      variant: "secondary",
    },
  },
);

export interface UiBadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...rest }: UiBadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...rest} />;
}
