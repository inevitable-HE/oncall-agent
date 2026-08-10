import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "../../lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn("rounded-lg border border-slate-200 bg-white p-4 shadow-sm", className)} {...props} />
  );
}

export function CardTitle({ children }: { children: ReactNode }) {
  return <h3 className="mb-2 text-sm font-semibold text-slate-700">{children}</h3>;
}
