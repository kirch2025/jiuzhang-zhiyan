import type { ReactNode } from "react";

export type ResearchDecisionTone =
  | "accent"
  | "ready"
  | "watch"
  | "blocked"
  | "manual"
  | "neutral";

export type ResearchDecisionItem = {
  label: string;
  value: ReactNode;
  detail: ReactNode;
  tone?: ResearchDecisionTone;
};

type Props = {
  ariaLabel: string;
  code: string;
  title: string;
  description: string;
  steps: string[];
  items: ResearchDecisionItem[];
};

export function ResearchDecisionBar({
  ariaLabel,
  code,
  title,
  description,
  steps,
  items,
}: Props) {
  return (
    <section className="research-decision-bar" aria-label={ariaLabel}>
      <header>
        <div>
          <span>{code}</span>
          <h2>{title}</h2>
        </div>
        <p>{description}</p>
        <ol aria-label={`${title}工作流`}>
          {steps.map((step, index) => (
            <li key={step}>
              <b>{String(index + 1).padStart(2, "0")}</b>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </header>
      <div className="research-decision-grid">
        {items.map((item) => {
          const usesCompactValue =
            typeof item.value === "string" && Array.from(item.value).length >= 10;

          return <article
            key={item.label}
            data-tone={item.tone ?? "neutral"}
            className={usesCompactValue ? "is-long-value" : undefined}
          >
            <span>{item.label}</span>
            <strong>{item.value}</strong>
            <em>{item.detail}</em>
          </article>;
        })}
      </div>
    </section>
  );
}
