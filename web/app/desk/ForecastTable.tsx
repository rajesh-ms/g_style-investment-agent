import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import styles from "./forecast.module.css";

type RegionProps = {
  name: string;
  children: ReactNode;
  onWidth?: (width: number) => void;
};

export function ScrollRegion({ name, children, onWidth }: RegionProps) {
  const view = useRef<HTMLDivElement>(null);
  const hint = useId();
  const [overflow, setOverflow] = useState(false);
  useEffect(() => {
    const el = view.current!;
    const observer = new ResizeObserver(() => {
      onWidth?.(el.clientWidth);
      setOverflow(el.scrollWidth > el.clientWidth);
    });
    observer.observe(el);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    return () => observer.disconnect();
  }, [onWidth]);
  return <>
    {overflow && <small id={hint}>Scroll horizontally for more {onWidth ? "dates" : "columns"}.</small>}
    <div className={styles.scroll} ref={view} tabIndex={0} role="region" aria-label={name}
      aria-describedby={overflow ? hint : undefined}>
      {children}
    </div>
  </>;
}

export function Table({ name, columns, children }: { name: string; columns: string[]; children: ReactNode }) {
  return <ScrollRegion name={`${name} data`}>
    <table aria-label={name}>
      <thead><tr>{columns.map(c => <th scope="col" key={c}>{c}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </ScrollRegion>;
}
