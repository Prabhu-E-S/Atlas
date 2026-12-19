import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { NotePencil } from "@phosphor-icons/react/dist/icons/NotePencil";
import { PencilSimple } from "@phosphor-icons/react/dist/icons/PencilSimple";
import { Play } from "@phosphor-icons/react/dist/icons/Play";
import { Prohibit } from "@phosphor-icons/react/dist/icons/Prohibit";
import { ShieldCheck } from "@phosphor-icons/react/dist/icons/ShieldCheck";
import { Warning } from "@phosphor-icons/react/dist/icons/Warning";
import { XCircle } from "@phosphor-icons/react/dist/icons/XCircle";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  cancelActionPlan,
  createActionPlan,
  decideActionStep,
  editActionStep,
  executeActionPlan,
  fetchActionPlans,
  fetchLocalArtifacts,
  reconcileActionStep,
  type ActionPlanRecord,
  type ActionStepRecord,
  type LocalActionArtifactRecord,
  type ProjectRecord,
} from "../../services/api";

interface ActionPlanApprovalPanelProps {
  actionExecutionReady: boolean;
  projects?: ProjectRecord[];
  onPlanExecuted?: () => void;
}

export function ActionPlanApprovalPanel({
  actionExecutionReady,
  projects = [],
  onPlanExecuted,
}: ActionPlanApprovalPanelProps) {
  const [plans, setPlans] = useState<ActionPlanRecord[]>([]);
  const [artifacts, setArtifacts] = useState<LocalActionArtifactRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [userRequest, setUserRequest] = useState("");
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [untrustedInputPresent, setUntrustedInputPresent] = useState(false);
  const [creating, setCreating] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const [editingStepId, setEditingStepId] = useState<string | null>(null);
  const [editingArgsJson, setEditingArgsJson] = useState("");
  const [editingTarget, setEditingTarget] = useState("");
  const [editingEffects, setEditingEffects] = useState("");

  const loadPlansAndArtifacts = useCallback(
    async (signal?: AbortSignal) => {
      if (!actionExecutionReady) {
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const [plansRes, artifactsRes] = await Promise.all([
          fetchActionPlans({ limit: 15, offset: 0 }, { signal }),
          fetchLocalArtifacts({ limit: 20, offset: 0 }, { signal }),
        ]);
        setPlans(plansRes.items);
        setArtifacts(artifactsRes.items);
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setError(
          err instanceof ApiClientError
            ? err.message
            : "Failed to load controlled action plans.",
        );
      } finally {
        setLoading(false);
      }
    },
    [actionExecutionReady],
  );

  useEffect(() => {
    if (!actionExecutionReady) {
      return;
    }
    const controller = new AbortController();
    void loadPlansAndArtifacts(controller.signal);
    return () => controller.abort();
  }, [actionExecutionReady, loadPlansAndArtifacts]);

  if (!actionExecutionReady) {
    return null;
  }

  const updatePlanInState = (updated: ActionPlanRecord) => {
    setPlans((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  };

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!userRequest.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const created = await createActionPlan({
        user_request: userRequest.trim(),
        project_id: selectedProjectId || null,
        untrusted_input_present: untrustedInputPresent,
      });
      setPlans((prev) => [created, ...prev]);
      setUserRequest("");
      setUntrustedInputPresent(false);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to create action plan.",
      );
    } finally {
      setCreating(false);
    }
  };

  const handleOpenEdit = (step: ActionStepRecord) => {
    setEditingStepId(step.id);
    setEditingArgsJson(JSON.stringify(step.arguments, null, 2));
    setEditingTarget(step.target);
    setEditingEffects(step.expected_effects);
    setError(null);
  };

  const handleSaveEdit = async (planId: string, stepId: string) => {
    let parsedArgs: Record<string, unknown>;
    try {
      const raw = JSON.parse(editingArgsJson);
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
        throw new Error("Arguments must be a JSON object.");
      }
      parsedArgs = raw as Record<string, unknown>;
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Invalid step payload JSON.",
      );
      return;
    }

    setBusyKey(`edit:${stepId}`);
    setError(null);
    try {
      const updated = await editActionStep(planId, stepId, {
        arguments: parsedArgs,
        target: editingTarget.trim() || null,
        expected_effects: editingEffects.trim() || null,
      });
      updatePlanInState(updated);
      setEditingStepId(null);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to save edited step payload.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleDecideStep = async (
    planId: string,
    step: ActionStepRecord,
    decision: "approve" | "reject",
  ) => {
    setBusyKey(`${decision}:${step.id}`);
    setError(null);
    try {
      const updated = await decideActionStep(planId, step.id, {
        decision,
        expected_payload_hash: step.payload_hash,
      });
      updatePlanInState(updated);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to record step decision.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleExecutePlan = async (planId: string) => {
    setBusyKey(`exec:${planId}`);
    setError(null);
    try {
      const updated = await executeActionPlan(planId, {});
      updatePlanInState(updated);
      const artRes = await fetchLocalArtifacts({ limit: 20, offset: 0 });
      setArtifacts(artRes.items);
      if (onPlanExecuted) {
        onPlanExecuted();
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to execute action plan.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleReconcileStep = async (
    planId: string,
    stepId: string,
    resolvedStatus: "completed" | "failed",
  ) => {
    setBusyKey(`reconcile:${stepId}`);
    setError(null);
    try {
      const updated = await reconcileActionStep(planId, stepId, {
        resolved_status: resolvedStatus,
        note:
          resolvedStatus === "completed"
            ? "Operator verified effect was applied."
            : "Operator verified no effect applied; require fresh approval.",
      });
      updatePlanInState(updated);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to reconcile step.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleCancelPlan = async (planId: string) => {
    setBusyKey(`cancel:${planId}`);
    setError(null);
    try {
      const updated = await cancelActionPlan(planId, {
        reason: "Cancelled by user in task execution workspace.",
      });
      updatePlanInState(updated);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to cancel action plan.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const formatTimestamp = (iso: string | null) => {
    if (!iso) return "—";
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  };

  return (
    <section
      className="atlas-card"
      aria-label="Controlled task execution and approval cards"
      style={{ marginTop: 18 }}
    >
      <div className="atlas-card-header">
        <div>
          <h2
            className="atlas-card-title"
            style={{ display: "flex", alignItems: "center", gap: 8 }}
          >
            <ShieldCheck
              size={18}
              color="var(--accent-green-primary)"
              weight="fill"
            />
            Controlled Action Plans &amp; Approval Cards
          </h2>
          <p className="atlas-card-subtitle">
            Review exact target, account, side effects, expiration, and canonical
            payload hash before execution. Payload edits invalidate prior
            approvals.
          </p>
        </div>
        <span className="atlas-tag green">{plans.length} plan(s)</span>
      </div>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Action plan error</span>
            <span className="atlas-error-banner-desc">{error}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => void loadPlansAndArtifacts()}
          >
            Refresh
          </button>
        </div>
      )}

      <form
        onSubmit={(e) => void handleCreatePlan(e)}
        className="atlas-card"
        style={{ background: "rgba(255,255,255,0.02)", marginBottom: 16 }}
      >
        <div className="atlas-form-grid">
          <label className="atlas-field" style={{ gridColumn: "1 / -1" }}>
            <span>Plan Request</span>
            <input
              type="text"
              required
              value={userRequest}
              placeholder="e.g. Create urgent follow up task for Q2 launch and draft email to team@example.com"
              onChange={(e) => setUserRequest(e.target.value)}
            />
          </label>
          {projects.length > 0 && (
            <label className="atlas-field">
              <span>Link Project</span>
              <select
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
              >
                <option value="">Personal Workspace</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label
            className="atlas-field"
            style={{
              flexDirection: "row",
              alignItems: "center",
              gap: 8,
              alignSelf: "end",
            }}
          >
            <input
              type="checkbox"
              checked={untrustedInputPresent}
              onChange={(e) => setUntrustedInputPresent(e.target.checked)}
              style={{ width: "auto" }}
            />
            <span>Derived from untrusted external input (email / web / PR)</span>
          </label>
        </div>
        <div style={{ marginTop: 12 }}>
          <button
            type="submit"
            className="atlas-btn atlas-btn-light"
            disabled={creating}
          >
            {creating ? "Building Plan..." : "Create Controlled Plan"}
          </button>
        </div>
      </form>

      {loading && plans.length === 0 ? (
        <div className="atlas-skeleton" style={{ height: 96 }} />
      ) : plans.length === 0 ? (
        <div className="atlas-empty-box">
          <p className="atlas-empty-title">No controlled action plans yet</p>
          <p className="atlas-empty-desc">
            Create a local task, note, or unsent draft plan above to inspect
            payload-hash approval cards and idempotent execution history.
          </p>
        </div>
      ) : (
        <div style={{ display: "grid", gap: 16 }}>
          {plans.map((plan) => {
            const canExecute =
              plan.status !== "cancelled" &&
              plan.status !== "completed" &&
              plan.status !== "outcome_unknown" &&
              plan.steps.some(
                (s) => s.status === "approved" || s.status === "pending",
              );
            const canCancel =
              plan.status !== "cancelled" && plan.status !== "completed";

            return (
              <div
                key={plan.id}
                className="atlas-card"
                style={{ background: "rgba(255,255,255,0.02)" }}
              >
                <div className="atlas-card-header">
                  <div>
                    <strong className="atlas-briefing-title">
                      {plan.title}
                    </strong>
                    <p className="atlas-empty-desc" style={{ marginTop: 4 }}>
                      {plan.summary}
                      {plan.untrusted_input_present
                        ? " • Untrusted source flagged (explicit review enforced)"
                        : ""}
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <span
                      className={`atlas-tag ${
                        plan.status === "completed"
                          ? "green"
                          : plan.status === "outcome_unknown" ||
                              plan.status === "cancelled"
                            ? "warm"
                            : ""
                      }`}
                    >
                      {plan.status}
                    </span>
                    {canExecute && (
                      <button
                        type="button"
                        className="atlas-btn atlas-btn-light"
                        style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                        disabled={busyKey === `exec:${plan.id}`}
                        onClick={() => void handleExecutePlan(plan.id)}
                      >
                        <Play size={13} weight="fill" />
                        Execute Ready Steps
                      </button>
                    )}
                    {canCancel && (
                      <button
                        type="button"
                        className="atlas-btn atlas-btn-elevated"
                        style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                        disabled={busyKey === `cancel:${plan.id}`}
                        onClick={() => void handleCancelPlan(plan.id)}
                      >
                        <Prohibit size={13} />
                        Cancel Plan
                      </button>
                    )}
                  </div>
                </div>

                {plan.rollback_warning && (
                  <div
                    className="atlas-error-banner"
                    role="status"
                    style={{ marginBottom: 12 }}
                  >
                    <Warning size={16} />
                    <div className="atlas-error-banner-text">
                      <span className="atlas-error-banner-title">
                        Cancellation &amp; Rollback Notice
                      </span>
                      <span className="atlas-error-banner-desc">
                        {plan.rollback_warning}
                        {plan.cancellation_reason
                          ? ` (${plan.cancellation_reason})`
                          : ""}
                      </span>
                    </div>
                  </div>
                )}

                <div style={{ display: "grid", gap: 10 }}>
                  {plan.steps.map((step) => {
                    const isEditing = editingStepId === step.id;
                    const editable = ![
                      "completed",
                      "reconciled",
                      "running",
                      "cancelled",
                    ].includes(step.status);

                    return (
                      <div
                        key={step.id}
                        className="atlas-capability-item"
                        style={{ padding: 12 }}
                      >
                        <div className="atlas-light-header">
                          <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                            <strong>
                              Step #{step.step_index + 1}: {step.tool_name}
                            </strong>
                            <span className="atlas-tag">{step.risk_class}</span>
                            <span className="atlas-tag">
                              {step.reversible ? "Reversible" : "Non-reversible"}
                            </span>
                          </span>
                          <span
                            className={`atlas-tag ${
                              step.status === "completed" ||
                              step.status === "reconciled" ||
                              step.status === "approved"
                                ? "green"
                                : step.status === "outcome_unknown" ||
                                    step.status === "failed" ||
                                    step.status === "rejected"
                                  ? "warm"
                                  : ""
                            }`}
                          >
                            {step.status}
                          </span>
                        </div>

                        <div
                          style={{
                            display: "grid",
                            gap: 4,
                            marginTop: 8,
                            fontSize: "0.8rem",
                          }}
                        >
                          <div>
                            <strong>Target:</strong> {step.target}
                          </div>
                          <div>
                            <strong>Account:</strong>{" "}
                            {step.account_label ?? "local-workspace"}
                          </div>
                          <div>
                            <strong>Expected Side Effect:</strong>{" "}
                            {step.expected_effects}
                          </div>
                          <div>
                            <strong>Requested Permission:</strong>{" "}
                            {step.risk_class}
                            {step.approval_status
                              ? ` (${step.approval_status})`
                              : ""}
                          </div>
                          <div>
                            <strong>Approval Expires:</strong>{" "}
                            {formatTimestamp(step.approval_expires_at)}
                          </div>
                          <div style={{ fontFamily: "var(--font-mono)" }}>
                            <strong>Payload Hash:</strong> {step.payload_hash}
                          </div>
                          {step.prerequisites.length > 0 && (
                            <div>
                              <strong>Prerequisites:</strong> Step(s){" "}
                              {step.prerequisites
                                .map((p) => `#${Number(p) + 1}`)
                                .join(", ")}
                            </div>
                          )}
                        </div>

                        {isEditing ? (
                          <div
                            className="atlas-form-grid"
                            style={{ marginTop: 10 }}
                          >
                            <label className="atlas-field">
                              <span>Target</span>
                              <input
                                type="text"
                                value={editingTarget}
                                onChange={(e) => setEditingTarget(e.target.value)}
                              />
                            </label>
                            <label className="atlas-field">
                              <span>Expected Effects</span>
                              <input
                                type="text"
                                value={editingEffects}
                                onChange={(e) =>
                                  setEditingEffects(e.target.value)
                                }
                              />
                            </label>
                            <label
                              className="atlas-field"
                              style={{ gridColumn: "1 / -1" }}
                            >
                              <span>
                                Content / Payload JSON (saving invalidates prior
                                approval)
                              </span>
                              <textarea
                                rows={4}
                                value={editingArgsJson}
                                onChange={(e) =>
                                  setEditingArgsJson(e.target.value)
                                }
                                style={{ fontFamily: "var(--font-mono)" }}
                              />
                            </label>
                            <div style={{ display: "flex", gap: 8 }}>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-light"
                                disabled={busyKey === `edit:${step.id}`}
                                onClick={() =>
                                  void handleSaveEdit(plan.id, step.id)
                                }
                              >
                                Save &amp; Re-Hash
                              </button>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-elevated"
                                onClick={() => setEditingStepId(null)}
                              >
                                Cancel Edit
                              </button>
                            </div>
                          </div>
                        ) : (
                          <pre
                            style={{
                              marginTop: 8,
                              padding: 8,
                              borderRadius: 6,
                              background: "rgba(0,0,0,0.28)",
                              fontFamily: "var(--font-mono)",
                              fontSize: "0.75rem",
                              overflowX: "auto",
                            }}
                          >
                            {JSON.stringify(step.arguments, null, 2)}
                          </pre>
                        )}

                        {step.result_summary && (
                          <p className="atlas-empty-desc" style={{ marginTop: 6 }}>
                            {step.result_summary}
                            {step.error_code ? ` [${step.error_code}]` : ""}
                          </p>
                        )}

                        <div
                          style={{
                            display: "flex",
                            gap: 8,
                            marginTop: 10,
                            flexWrap: "wrap",
                          }}
                        >
                          {step.status === "awaiting_approval" && (
                            <>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-light"
                                style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                                disabled={busyKey === `approve:${step.id}`}
                                onClick={() =>
                                  void handleDecideStep(plan.id, step, "approve")
                                }
                              >
                                <CheckCircle size={13} weight="fill" />
                                Approve Step
                              </button>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-elevated"
                                style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                                disabled={busyKey === `reject:${step.id}`}
                                onClick={() =>
                                  void handleDecideStep(plan.id, step, "reject")
                                }
                              >
                                <XCircle size={13} weight="fill" />
                                Reject Step
                              </button>
                            </>
                          )}
                          {editable && !isEditing && (
                            <button
                              type="button"
                              className="atlas-btn atlas-btn-elevated"
                              style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                              onClick={() => handleOpenEdit(step)}
                            >
                              <PencilSimple size={13} />
                              Edit Payload
                            </button>
                          )}
                          {step.status === "outcome_unknown" && (
                            <>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-light"
                                style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                                disabled={busyKey === `reconcile:${step.id}`}
                                onClick={() =>
                                  void handleReconcileStep(
                                    plan.id,
                                    step.id,
                                    "completed",
                                  )
                                }
                              >
                                Mark Applied
                              </button>
                              <button
                                type="button"
                                className="atlas-btn atlas-btn-elevated"
                                style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                                disabled={busyKey === `reconcile:${step.id}`}
                                onClick={() =>
                                  void handleReconcileStep(
                                    plan.id,
                                    step.id,
                                    "failed",
                                  )
                                }
                              >
                                Mark Not Applied
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {artifacts.length > 0 && (
        <div style={{ marginTop: 18 }}>
          <h3 className="atlas-card-title" style={{ fontSize: "0.95rem" }}>
            Local Action Artifacts (Notes &amp; Unsent Drafts) ({artifacts.length})
          </h3>
          <div className="atlas-briefing-list" style={{ marginTop: 8 }}>
            {artifacts.map((art) => (
              <div key={art.id} className="atlas-briefing-row">
                <div className="atlas-briefing-left">
                  {art.artifact_type === "unsent_draft" ? (
                    <EnvelopeSimple size={16} />
                  ) : (
                    <NotePencil size={16} />
                  )}
                  <div>
                    <strong className="atlas-briefing-title">
                      {art.title}
                    </strong>
                    <span className="atlas-empty-desc" style={{ display: "block" }}>
                      {art.recipient ? `To ${art.recipient} • ` : ""}
                      {art.body.slice(0, 140)}
                    </span>
                  </div>
                </div>
                <span
                  className={`atlas-tag ${
                    art.status === "unsent_review" ? "warm" : "green"
                  }`}
                >
                  {art.status === "unsent_review"
                    ? "Unsent Review — Never Sent"
                    : "Saved Local Note"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
