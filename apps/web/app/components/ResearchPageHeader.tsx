import type { ReactNode } from "react";
import { ResearchModelEvidenceStrip } from "./ResearchModelEvidenceStrip";

type ResearchPageHeaderProps = {
  code: string;
  title: string;
  description: string;
  authorityLabel?: string;
  status: ReactNode;
  detail: ReactNode;
  action?: ReactNode;
  showModelEvidence?: boolean;
};

export function ResearchPageHeader({
  code,
  title,
  description,
  authorityLabel = "POSTGRESQL AUTHORITY",
  status,
  detail,
  action,
  showModelEvidence = false,
}: ResearchPageHeaderProps) {
  const usesCompactStatus =
    typeof status === "string" && Array.from(status).length >= 24;

  return (
    <>
      <header className="market-research-header research-page-header" data-ui-standard="jz-research-v3">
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
          <strong className={usesCompactStatus ? "is-long-status" : undefined}>{status}</strong>
          <em>{detail}</em>
        </div>
      </header>
      {showModelEvidence ? <ResearchModelEvidenceStrip /> : null}
    </>
  );
}
