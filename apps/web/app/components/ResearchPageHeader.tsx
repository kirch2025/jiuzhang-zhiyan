import type { ReactNode } from "react";

type ResearchPageHeaderProps = {
  code: string;
  title: string;
  description: string;
  authorityLabel?: string;
  status: ReactNode;
  detail: ReactNode;
  action?: ReactNode;
};

export function ResearchPageHeader({
  code,
  title,
  description,
  authorityLabel = "POSTGRESQL AUTHORITY",
  status,
  detail,
  action,
}: ResearchPageHeaderProps) {
  return (
    <header className="market-research-header research-page-header">
      <div>
        <div className="module-code">{code}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="market-research-header-side">
        <div className="research-header-side-top">
          <span>{authorityLabel}</span>
          {action ? (
            <div className="research-header-actions">{action}</div>
          ) : null}
        </div>
        <strong>{status}</strong>
        <em>{detail}</em>
      </div>
    </header>
  );
}
