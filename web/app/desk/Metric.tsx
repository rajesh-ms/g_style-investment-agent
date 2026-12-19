import type { ReactNode } from "react";

/** Keep the column name beside its value when a row stacks on a narrow screen. */
export function Metric({ label, children }: { label: string; children: ReactNode }) {
  return <td><span className="compact-label" aria-hidden="true">{label}</span>{children}</td>;
}
