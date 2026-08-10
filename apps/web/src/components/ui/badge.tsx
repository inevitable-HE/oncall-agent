import type { ReactNode } from "react";
import { cn } from "../../lib/utils";

type Tone = "gray" | "green" | "red" | "amber" | "blue";

const tones: Record<Tone, string> = {
  gray: "bg-slate-100 text-slate-600",
  green: "bg-emerald-100 text-emerald-700",
  red: "bg-red-100 text-red-700",
  amber: "bg-amber-100 text-amber-700",
  blue: "bg-blue-100 text-blue-700",
};

export function Badge({ tone = "gray", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={cn("inline-block rounded px-1.5 py-0.5 text-xs font-medium", tones[tone])}>
      {children}
    </span>
  );
}

export function statusTone(status: string): Tone {
  if (status === "success" || status === "completed" || status === "ready") return "green";
  if (status === "failed" || status === "error" || status === "timeout") return "red";
  if (status === "waiting_approval" || status === "validation_error") return "amber";
  if (status === "running" || status === "streaming" || status === "replanning") return "blue";
  return "gray";
}
