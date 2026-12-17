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
          <p className="atlas-page-subtitle">Not available yet</p>
        </div>
      </header>

      <section
        className="atlas-placeholder-card"
        aria-label={`${route.label} status`}
      >
        <div className="atlas-light-header">
          <span className="atlas-kpi-badge warm">
            <HourglassMedium size={18} weight="duotone" />
          </span>
          <span className="atlas-tag warm">Not Implemented Yet</span>
        </div>

        <div className="atlas-empty-box">
          <p className="atlas-empty-title">{route.label} is not connected</p>
          <p className="atlas-empty-desc">{route.summary}</p>
        </div>

        <div>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => navigate("overview")}
          >
            <ArrowLeft size={15} />
            Back to Overview
          </button>
        </div>
      </section>
    </div>
  );
}
