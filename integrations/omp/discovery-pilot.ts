import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  const allowedTools = ["inspect_dummy_reads", "read_dummy_evidence", "submit_dummy_report"];
  pi.on("tool_call", event => {
    if (!allowedTools.includes(event.toolName)) {
      return { block: true, reason: "Tool is not permitted by the synthetic pilot policy" };
    }
  });
  const run = process.env.DISCOVERY_PILOT_RUN;
  const executable = process.env.DISCOVERY_PILOT_EXECUTABLE;
  if (!run || !executable || !run.startsWith("/") || !executable.startsWith("/")) {
    throw new Error("DISCOVERY_PILOT_RUN and DISCOVERY_PILOT_EXECUTABLE must be absolute paths");
  }
  const z = pi.zod;
  const empty = z.object({}).strict();
  const evidence = z.object({ artifact: z.string(), field: z.string() }).strict();
  const claim = z.object({
    text: z.string(), kind: z.enum(["observation", "interpretation"]),
    status: z.enum(["supported", "contradicted", "unresolved"]),
    taxonomic_rank: z.null(), evidence: z.array(evidence), limitations: z.array(z.string()),
  }).strict();

  async function invoke(command: string, report?: unknown) {
    const args = [executable!, command, "--run", run!];
    if (report !== undefined) args.push("--json-stdin");
    const proc = Bun.spawn(args, { stdin: report === undefined ? "ignore" : "pipe", stdout: "pipe", stderr: "pipe" });
    if (report !== undefined) {
      proc.stdin.write(JSON.stringify(report));
      proc.stdin.end();
    }
    const [stdout, stderr, code] = await Promise.all([
      new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited,
    ]);
    if (code !== 0) throw new Error(`Pilot operation failed: ${stderr.slice(0, 2048)}`);
    const data = JSON.parse(stdout);
    return { content: [{ type: "text" as const, text: JSON.stringify(data) }], details: data };
  }

  pi.registerTool({ name: "inspect_dummy_reads", label: "Inspect dummy reads",
    description: "Compute a summary of the registered synthetic FASTQ input.",
    parameters: empty, async execute() { return invoke("inspect-fastq"); } });
  pi.registerTool({ name: "read_dummy_evidence", label: "Read dummy evidence",
    description: "Read the validated synthetic FASTQ summary.",
    parameters: empty, async execute() { return invoke("read-evidence"); } });
  pi.registerTool({ name: "submit_dummy_report", label: "Submit dummy report",
    description: "Submit claims with nonempty limitations and evidence. Each evidence artifact must be artifacts/fastq-summary.json with a summary field; organism identity must be unresolved.",
    parameters: z.object({ claims: z.array(claim) }).strict(),
    async execute(_id, params) { return invoke("submit-report", params); } });
  pi.on("session_start", () => {
    pi.setActiveTools(allowedTools);
  });
}
