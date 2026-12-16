import type { NavItem } from "../../app/routes";

export function PlaceholderPage({ item }: { item: NavItem }) {
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">{item.label}</h1>
      <p className="muted">{item.summary}</p>
      <p className="notice">Not built yet. Planned for milestone {item.milestone}.</p>
    </section>
  );
}
