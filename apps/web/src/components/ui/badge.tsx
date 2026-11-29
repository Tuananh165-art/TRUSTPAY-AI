import React from "react";
import type { SemanticTone } from "@/lib/format";

export type BadgeVariant = SemanticTone | "trust";

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
}

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  pass: "border-emerald-600/30 bg-emerald-500/10 text-status-pass",
  warn: "border-amber-600/30 bg-amber-500/10 text-status-warn",
  danger: "border-red-600/30 bg-red-500/10 text-status-danger",
  trust: "border-teal-600/30 bg-teal-500/10 text-trust",
  neutral: "border-subtle bg-elevated text-secondary",
};

export function Badge({
  className = "",
  variant = "neutral",
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={[
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium leading-tight",
        BADGE_CLASSES[variant],
        className,
      ].join(" ")}
      {...props}
    >
      {children}
    </span>
  );
}
