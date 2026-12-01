import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  const allowedTools = ["submit_role_result"];
  pi.on("tool_call", event => {
    if (!allowedTools.includes(event.toolName)) {
      return { block: true, reason: "Tool is not permitted by the research role policy" };
    }
  });
  const raw = process.env.DISCOVERY_ROLE_PAYLOAD;
  const run = process.env.DISCOVERY_ROLE_RUN;
  const call = process.env.DISCOVERY_ROLE_CALL;
  if (!run || !call || !run.startsWith("/") || !/^[A-Za-z0-9_-]+$/.test(call)) {
    throw new Error("DISCOVERY_ROLE_RUN and DISCOVERY_ROLE_CALL must be set; call must be nonempty");
  }
  const z = pi.zod;
  const result = z.object({ json: z.string().max(65536) }).strict();

  async function submit(report: { json: string }) {
    const workspace = `${run}/workspaces/${call}`;
    const target = `${workspace}/result.json`;
    if (!target.startsWith(workspace + "/") || target !== `${workspace}/result.json`) {
      throw new Error("result path must stay in the assigned workspace");
    }
    const payload = JSON.stringify({ json: report.json });
    await Bun.write(target, payload, { createPath: true });
    return { content: [{ type: "text" as const, text: payload }], details: { written: true } };
  }

  pi.registerTool({ name: "submit_role_result", label: "Submit role result",
    description: "Submit the role's strict JSON result; the model never chooses the path.",
    parameters: result, execute: submit });
  pi.on("session_start", () => {
    pi.setActiveTools(allowedTools);
  });
}
