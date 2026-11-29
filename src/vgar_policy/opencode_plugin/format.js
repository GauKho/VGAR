export function duration(value) {
  if (!Number.isFinite(value)) return "Unavailable";
  const seconds = Math.max(0, Math.floor(value));
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

export function policyState(policy) {
  if (!policy.enabled) return "Disabled";
  if (policy.unavailable) return "Unavailable";
  if (policy.pending_runs) return policy.phase || "Initializing";
  if (policy.fallbacks || policy.runs?.some(run => !["HANDOFF_READY_FOR_REVIEW", "READY_FOR_REVIEW", "PASS"].includes(run.status))) return "Failed";
  return policy.model_runs || policy.cached_responses ? "Completed" : "Waiting";
}

export function formatStats(data, { details = false } = {}) {
  if (data.status !== "OK") return "Session data unavailable.";
  const c = data.coding, p = data.policy, t = c.tokens;
  const n = value => Number.isFinite(value) ? value.toLocaleString("en-US") : "Unavailable";
  const lines = [
    `Coding     ${c.model?.id || "Unknown"} · ${c.busy ? "Running" : "Idle"}`,
    `Tokens     ${n(t.input)} in | ${n(t.output)} out`,
    `Cache      ${n(t.cache_read)} read`,
    `Processing ${duration(c.processing_seconds)}`,
    "",
    `Policy     ${p.enabled ? "xLAM · " : ""}${policyState(p)}`,
  ];
  if (p.enabled && !p.unavailable) {
    lines.push(`Tokens     ${n(p.prompt_tokens)} in | ${n(p.completion_tokens)} out`,
      `Retrieval  ${duration(p.wall_seconds)} | ${n(p.tool_calls)} calls`,
      `Errors     ${n(p.tool_errors)} | Fallback: ${p.fallbacks ? "Yes" : "No"}`);
  }
  if (p.enabled && p.unavailable) lines.push("Policy data unavailable.");
  if (details) {
    lines.push("", "DETAILS", `Provider   ${c.model?.providerID || "Unknown"}`,
      `Reasoning  ${n(t.reasoning)}`, `Cache write ${n(t.cache_write)}`,
      `Span       ${duration(c.span_seconds)}`, `VGAR       ${data.vgar_enabled ? "Enabled" : "Disabled"}`);
    if (p.enabled && !p.unavailable) lines.push(`Generation ${duration(p.generate_seconds)}`,
      `Requests   ${n(p.requests)} | Completed ${n(p.model_runs)}`,
      `Pending    ${n(p.pending_runs)} | Cached ${n(p.cached_responses)}`);
    lines.push("", "Coding: provider ledger. Policy: Qwen tokenizer.",
      "Counts update when usage is recorded, not per streamed token.",
      "Processing includes tools; span includes between-turn idle.",
      "Retrieval overlaps coding time. Do not add them together.",
      "Selected session only; child sessions excluded.",
      "Completed means retrieval finished, not repair correctness.",
      "Viewing stats does not call a model.");
  }
  return lines.join("\n");
}
