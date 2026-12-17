import { ArrowLeft } from "@phosphor-icons/react/dist/icons/ArrowLeft";
import { HourglassMedium } from "@phosphor-icons/react/dist/icons/HourglassMedium";
import { useRouter } from "../../app/router";
import type { AppRoute } from "../../app/routes";

export function NotImplementedView({ route }: { route: AppRoute }) {
  const { navigate } = useRouter();

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">{route.label}</h1>
          <p className="atlas-page-subtitle">
            Not available yet — scheduled for {route.phase}.
          </p>
        </div>
        <span className="atlas-phase-pill">{route.phase.toUpperCase()}</span>
      </header>

      <section className="atlas-placeholder-card" aria-label={`${route.label} status`}>
        <div className="atlas-kpi-top">
          <span className="atlas-kpi-badge warm">
            <HourglassMedium size={20} weight="duotone" />
          </span>
          <span className="atlas-tag warm">Not Implemented Yet</span>
        </div>

        <div>
          <h2 className="atlas-card-title">What {route.label} will do</h2>
          <p className="atlas-empty-desc" style={{ marginTop: 8 }}>
            {route.summary}
          </p>
        </div>

        <div className="atlas-empty-box">
          <p className="atlas-empty-title">Why this view is empty right now</p>
          <p className="atlas-empty-desc">
            ATLAS builds one verifiable phase at a time without fake metrics or
            mock data. Prerequisites before enabling this page:{" "}
            <strong>{route.prerequisites}</strong>
          </p>
        </div>

        <div>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => navigate("overview")}
          >
            <ArrowLeft size={16} />
            Back to Overview
          </button>
        </div>
      </section>
    </div>
  );
}

