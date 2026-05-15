import { cn } from "@/lib/utils";
import { HTMLAttributes } from "react";

export function Badge({ className, ...props }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cn("inline-flex items-center rounded px-1.5 py-0.5 text-2xs font-medium border border-line bg-surface text-muted", className)}
      {...props}
    />
  );
}
