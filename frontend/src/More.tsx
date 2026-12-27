import type { ReactNode } from "react";
import Icon from "./Icon";

// Technical details stay one tap away. Nothing is removed from a view, it is only folded until asked for.
export default function More({ open, label, onToggle, children }: {
  open?: boolean;
  label?: string;  // Instead of "Visa mer" and "Visa mindre".
  onToggle?: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <details className="more" open={open} onToggle={onToggle && ((event) => onToggle(event.currentTarget.open))}>
      <summary>
        {label ?? <><span className="more-closed">Visa mer</span><span className="more-open">Visa mindre</span></>}
        <Icon name="chevron" size={13} />
      </summary>
      <div className="more-body">{children}</div>
    </details>
  );
}
