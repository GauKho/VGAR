import assert from "node:assert/strict";
import test from "node:test";
import { duration, formatStats, policyState } from "../../src/vgar_policy/opencode_plugin/format.js";

test("duration and unavailable status are explicit", () => {
  assert.equal(duration(191.9), "3m 11s");
  assert.equal(duration(null), "Unavailable");
  assert.equal(formatStats({ status: "NO_SESSION_YET" }), "Session data unavailable.");
});

function fixture(enabled = true) {
  return { status: "OK", vgar_enabled: true,
    coding: { model: { providerID: "opencode", id: "big-pickle" }, busy: false,
      tokens: { input: 1000, output: 30, reasoning: 10, cache_read: 10000, cache_write: 0 },
      processing_seconds: 20, span_seconds: 25 },
    policy: { enabled, requests: 1, cached_responses: 0, model_runs: 1, pending_runs: 0,
      prompt_tokens: 6500, completion_tokens: 161, wall_seconds: 178, generate_seconds: 49,
      tool_calls: 3, tool_errors: 0, fallbacks: 0, runs: [{status:"HANDOFF_READY_FOR_REVIEW"}] } };
}

test("compact view separates coding and policy and hides secondary counters", () => {
  const text = formatStats(fixture());
  assert.match(text, /Coding     big-pickle · Idle/);
  assert.match(text, /1,000 in \| 30 out/);
  assert.match(text, /6,500 in \| 161 out/);
  assert.match(text, /Retrieval  2m 58s \| 3 calls/);
  assert.doesNotMatch(text, /Reasoning|Cache write|Provider|Requests|DETAILS/);
});

test("OFF preserves coding totals and does not display meaningless policy zeros", () => {
  const text = formatStats(fixture(false));
  assert.match(text, /Policy     Disabled/);
  assert.doesNotMatch(text, /Retrieval|Fallback|6,500|0 calls/);
});

test("details explains sources and overlapping time without changing main totals", () => {
  const text = formatStats(fixture(), {details:true});
  assert.match(text, /Reasoning  10/);
  assert.match(text, /Cache write 0/);
  assert.match(text, /Span       0m 25s/);
  assert.match(text, /Do not add them together/);
  assert.match(text, /Viewing stats does not call a model/);
});

test("policy lifecycle and missing data are explicit, never reported as completed", () => {
  assert.equal(policyState({enabled:true}), "Waiting");
  assert.equal(policyState({enabled:true,pending_runs:1,phase:"Generating"}), "Generating");
  assert.equal(policyState({enabled:true,model_runs:1,fallbacks:1}), "Failed");
  assert.equal(policyState({enabled:true,runs:[{status:"NO_EVIDENCE"}]}), "Failed");
  const value=fixture();value.policy.unavailable="AMBIGUOUS_PENDING_REQUEST";
  const text=formatStats(value,{details:true});
  assert.match(text,/Policy     xLAM · Unavailable/);
  assert.doesNotMatch(text,/6,500|Generation|Completed 1/);
});
