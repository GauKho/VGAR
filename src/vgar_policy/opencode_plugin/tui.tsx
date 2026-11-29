import { Plugin } from "@opencode/plugin/tui";
import { createEffect, createSignal, onCleanup, Show } from "solid-js";
import { watchStats } from "./live.js";
import { readStats } from "./reader.js";
import { formatStats } from "./format.js";

const PANEL = "vgar.live-stats";

function StatsPanel(props) {
  const [report, setReport] = createSignal(null);
  const [updated, setUpdated] = createSignal("");
  const [error, setError] = createSignal("");
  createEffect(() => {
    const sessionID = props.panel.sessionID;
    setReport(null);
    setUpdated("");
    setError("");
    const watcher = watchStats({
      read: (signal) => readStats(sessionID, signal),
      update: (report) => {
        if (report.status !== "OK") throw new Error("Session data unavailable.");
        setReport(report);
        setUpdated(new Date(report.generated_at).toLocaleTimeString("en-GB", { hour12: false }));
        setError("");
      },
      failed: (reason) => setError(String(reason?.message || reason).slice(0, 180)),
    });
    onCleanup(() => watcher.stop());
  });
  props.context.keymap.layer(() => ({
    commands: [
      { id: "vgar.stats.close", bind: "escape", run: props.panel.close },
      { id: "vgar.stats.fullscreen", bind: "f", run: props.panel.toggleFullscreen },
      { id: "vgar.stats.details", bind: "d", run: () => props.setDetails(value => !value) },
    ],
    bindings: ["vgar.stats.close", "vgar.stats.fullscreen", "vgar.stats.details"],
  }));
  return (
    <box flexDirection="column" height="100%" padding={1} gap={1}>
      <text>{() => `VGAR STATS${updated() ? ` · Updated ${updated()}` : " · Loading"}`}</text>
      <Show when={error()}><text>{() => `Refresh unavailable.${updated() ? " Showing the last recorded snapshot." : " Waiting for session data."}`}</text></Show>
      <scrollbox flexGrow={1} focused={props.panel.focused}>
        <text>{() => report() ? formatStats(report(), { details: props.details() }) : "Reading local session data…"}</text>
      </scrollbox>
      <text>Esc Close · D Details · F Fullscreen</text>
    </box>
  );
}

export default Plugin.define({
  id: "vgar.session-stats.cli",
  setup(context) {
    const [details, setDetails] = createSignal(false);
    const dispose = context.ui.slot({
      append: "session.panel",
      render: (panel) => <Show when={panel.name === PANEL}><StatsPanel context={context} panel={panel} details={details} setDetails={setDetails} /></Show>,
    });
    context.keymap.layer(() => ({
      mode: "global", priority: 10,
      commands: [{
        id: "vgar.stats", title: "VGAR stats", group: "VGAR", palette: true,
        bind: "ctrl+g", slash: { name: "vgarstat" },
        run: async () => {
          if (context.ui.panel.current()?.name === PANEL) return context.ui.panel.close();
          setDetails(false);
          if (context.ui.panel.open(PANEL)) return;
          await context.ui.dialog.alert({ title: "VGAR STATS", message: "No session selected. Open a session, then use /vgarstat or Ctrl+G." });
        },
      }],
      bindings: ["vgar.stats"],
    }));
    return () => {
      if (context.ui.panel.current()?.name === PANEL) context.ui.panel.close();
      dispose();
    };
  },
});
