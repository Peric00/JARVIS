import { useEffect, useRef } from "react";
import Icon from "./Icon";
import type { AgentId } from "./agents";

// One watcher for all orbs: an orb that is scrolled out of view or on a hidden page stands still.
const watcher = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) target.toggleAttribute("data-away", !isIntersecting);
}, { rootMargin: "60px" });

// A small living orb for each agent: its own colour inside, and its real status as the ring around it
// (the ring reads the nearest data-status). Only transforms and opacity move, so nine of them cost
// almost nothing beside the large WebGL orb. The status is always written out next to it as well.
export default function AgentOrb({ id, size = "medium" }: { id: AgentId; size?: "small" | "medium" | "large" }) {
  const orb = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const node = orb.current!;
    watcher.observe(node);
    return () => watcher.unobserve(node);
  }, []);
  return (
    <span ref={orb} className={`agent-orb ${size}`} data-tone={id} aria-hidden="true">
      <i className="agent-orb-halo" />
      <span className="agent-orb-glass">
        <i className="agent-orb-plasma" />
        <i className="agent-orb-plasma second" />
      </span>
      <i className="agent-orb-ring" />
      <Icon name={id} />
    </span>
  );
}
