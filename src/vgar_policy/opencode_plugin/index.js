import { Plugin } from "@opencode/plugin";

// The server part only enables discovery of the local TUI part. No tools,
// prompts, network requests or model hooks are added to the coding session.
export default Plugin.define({ id: "vgar.session-stats", setup() {} });
