import { LinkSimple } from "@phosphor-icons/react/dist/icons/LinkSimple";
import { WarningCircle } from "@phosphor-icons/react/dist/icons/WarningCircle";
import type { ContextWarning, EvidenceReference } from "../../services/api";

interface EvidencePanelProps {
  title: string;
  evidence: EvidenceReference[];
  warnings?: ContextWarning[];
  conflictNote?: string | null;
}

export function EvidencePanel({
  title,
  evidence,
  warnings = [],
  conflictNote,
}: EvidencePanelProps) {
  return (
    <section className="atlas-card" aria-label="Source and evidence detail">
      <div className="atlas-card-header">
        <div>
          <h2 className="atlas-card-title">{title}</h2>
          <p className="atlas-card-subtitle">
            Source records, observed timestamps, and derivation metadata
          </p>
        </div>
        <span className="atlas-tag">{evidence.length} links</span>
      </div>

      {conflictNote && (
        <div className="atlas-error-banner" role="status">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">
              Conflict flagged for review
            </span>
            <span className="atlas-error-banner-desc">{conflictNote}</span>
          </div>
          <WarningCircle size={18} color="var(--accent-warm)" />
        </div>
      )}

      {warnings.length > 0 && (
        <div className="atlas-briefing-list">
          {warnings.map((w, idx) => (
            <div key={`${w.code}-${w.record_id}-${idx}`} className="atlas-briefing-row">
              <span className="atlas-briefing-left">
                <WarningCircle size={16} color="var(--accent-warm)" />
                <span className="atlas-briefing-title" style={{ fontSize: "0.82rem" }}>
                  {w.message}
                </span>
              </span>
              <span className="atlas-tag warm">{w.code}</span>
            </div>
          ))}
        </div>
      )}

      {evidence.length === 0 ? (
        <div className="atlas-empty-box">
          <p className="atlas-empty-title">No source evidence attached</p>
          <p className="atlas-empty-desc">
            Records created manually without a source note have no linked external evidence yet.
          </p>
        </div>
      ) : (
        <div className="atlas-briefing-list">
          {evidence.map((ev) => (
            <div key={ev.evidence_id} className="atlas-evidence-item">
              <div className="atlas-light-header">
                <span className="atlas-briefing-left">
                  <LinkSimple size={15} color="var(--accent-green-secondary)" />
                  <strong style={{ fontSize: "0.85rem" }}>
                    {ev.title || ev.external_id}
                  </strong>
                </span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <span className="atlas-tag">{ev.source_type}</span>
                  <span className={`atlas-tag ${ev.is_derived ? "warm" : "green"}`}>
                    {ev.is_derived ? "derived" : "source fact"}
                  </span>
                  {ev.conflict_flag && (
                    <span className="atlas-tag warm">contradiction</span>
                  )}
                  {ev.freshness_status !== "current" && (
                    <span className="atlas-tag warm">{ev.freshness_status}</span>
                  )}
                </div>
              </div>

              {ev.excerpt_ref && (
                <p className="atlas-empty-desc" style={{ marginTop: 6 }}>
                  Excerpt: {ev.excerpt_ref}
                </p>
              )}

              <div className="atlas-evidence-meta">
                <span>Method: {ev.extraction_method}</span>
                <span>Observed: {new Date(ev.observed_at).toLocaleString()}</span>
                {ev.uri && <span>URI: {ev.uri}</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
