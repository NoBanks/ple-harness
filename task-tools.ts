// Copyright 2026 Google LLC
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

/**
 * Routes pi's read, write, edit, and bash tools to the task container through
 * the taskbridge Relay (TASK_RELAY_URL). The tools resolve relative paths and
 * run commands in the task's working directory (TASK_WORKDIR).
 */
import {
  type ExtensionAPI,
  createBashToolDefinition,
  createEditToolDefinition,
  createReadToolDefinition,
  createWriteToolDefinition,
} from '@earendil-works/pi-coding-agent';
import {readFile} from 'node:fs/promises';
import http from 'node:http';
import {tmpdir} from 'node:os';
import path from 'node:path';

const RELAY = process.env.TASK_RELAY_URL ?? "";
const WORKDIR = process.env.TASK_WORKDIR ?? "/";
const MAX_EXEC_SEC = 600;
const IMAGES: Record<string, string> = {
	".png": "image/png",
	".jpg": "image/jpeg",
	".jpeg": "image/jpeg",
	".gif": "image/gif",
	".webp": "image/webp",
};

interface RelayResponse {
	ok?: boolean;
	error?: string;
	truncated?: boolean;
	size?: number;
	content_b64?: string;
	output?: string;
	timed_out?: boolean;
	exit_code: number;
}

function relay(route: string, body: object): Promise<RelayResponse> {
	const url = new URL(`${RELAY}/${route}`);
	const data = Buffer.from(JSON.stringify(body));
	return new Promise((resolve, reject) => {
		const req = http.request(
			{
				hostname: url.hostname,
				port: url.port,
				path: url.pathname,
				method: "POST",
				headers: { "Content-Type": "application/json", "Content-Length": data.length },
			},
			(res) => {
				const chunks: Buffer[] = [];
				res.on("data", (chunk) => chunks.push(chunk));
				res.on("end", () => {
					try {
						const out = JSON.parse(Buffer.concat(chunks).toString() || "{}") as RelayResponse;
						if (res.statusCode !== 200) reject(new Error(out.error ?? `relay answered ${res.statusCode}`));
						else if (out.ok === false) reject(new Error(out.error));
						else resolve(out);
					} catch (err) {
						reject(err);
					}
				});
			},
		);
		req.on("error", reject);
		req.end(data);
	});
}

function quote(s: string): string {
	return `'${s.replace(/'/g, `'\\''`)}'`;
}

/**
 * Wraps `tool` so relative paths (e.g., "../data.csv") resolve and commands
 * start in `workdir`.
 *
 * `pi` uses the cwd of the context passed to a tool (which defaults to pi's own
 * scratch directory), so the tool receives a derived context whose `cwd` is
 * `workdir`. `Object.create` preserves the context's other properties, which pi
 * reads lazily.
 */
// tslint:disable-next-line:no-any
export function inTask(tool: any, workdir: string): any {
	return {
		...tool,
		// tslint:disable-next-line:no-any
		execute: (id: string, params: unknown, signal: unknown, onUpdate: unknown, ctx: any) =>
			tool.execute(id, params, signal, onUpdate, ctx && Object.create(ctx, { cwd: { value: workdir } })),
	};
}

/**
 * Returns a bash call's time limit in seconds: pi's `timeout` when it is a
 * positive number (or numeric string), capped at `max`. Zero, a negative
 * number, or an omitted value returns `max`, since 0 represents "no limit" in
 * pi.
 */
export function execLimit(timeout: unknown, max: number): number {
	const seconds = typeof timeout === "string" && timeout.trim() !== "" ? Number(timeout) : timeout;
	const usable = typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0;
	return usable ? Math.max(1, Math.ceil(Math.min(seconds, max))) : max;
}

/**
 * Formats `exec` output as shown by a bash call, appending a truncation notice
 * at the end when the evaluator cut the middle of the output.
 */
export function execOutput(output: string, truncated: boolean): string {
	const note = "\n[the output was over 100 KB, so its middle was cut; write it to a file and read that in parts]\n";
	return truncated ? output + note : output;
}

/**
 * Returns true if `p` is pi's own temporary log file holding a long command's
 * output (`<tmp>/pi-bash-<16 hex>.log`), which stays local to the harness.
 */
export function isLocalTemp(p: string, tmp: string): boolean {
	return path.dirname(p) === tmp && /^pi-[a-z]+-[0-9a-f]{16}\.log$/.test(path.basename(p));
}

/**
 * A session's budget: tool calls and a clock. The harness sets it through the
 * PLE_PACE_* environment variables; the model is told where it stands in its
 * tool results, and calls past `hard` are refused.
 */
export interface Pace {
	soft: number; // tool calls the session is planned for
	hard: number; // tool calls after which further calls are refused
	used: number; // calls made by earlier runs of the same session
	t0: number; // epoch seconds when the budget's clock started, 0 for none
	t1: number; // epoch seconds when the session is stopped, 0 for none
	role: "solve" | "check";
}

/** Reads the budget from the environment; null when the harness set none. */
export function paceFromEnv(env: Record<string, string | undefined>): Pace | null {
	const num = (key: string) => {
		const n = Number(env[key] ?? "");
		return Number.isFinite(n) && n > 0 ? n : 0;
	};
	const soft = Math.floor(num("PLE_PACE_SOFT"));
	if (soft < 1) return null;
	const hard = Math.floor(num("PLE_PACE_HARD"));
	const t0 = num("PLE_PACE_T0");
	const t1 = num("PLE_PACE_T1");
	const timed = t0 > 0 && t1 > t0;
	return {
		soft,
		hard: hard >= soft ? hard : Math.ceil(soft * 1.3),
		used: Math.floor(num("PLE_PACE_USED")),
		t0: timed ? t0 : 0,
		t1: timed ? t1 : 0,
		role: env.PLE_PACE_ROLE === "check" ? "check" : "solve",
	};
}

/** The share of the budget that is used: by calls or by the clock, whichever is further on. */
export function paceFraction(calls: number, now: number, p: Pace): number {
	const byTime = p.t1 > p.t0 ? (now - p.t0) / (p.t1 - p.t0) : 0;
	return Math.max(calls / p.soft, byTime);
}

const PACE_STEPS: Record<Pace["role"], Array<[number, string]>> = {
	solve: [
		[
			0.3,
			"About a third of your budget is used. Stop gathering. In your next calls, write a complete first version of" +
				" every required deliverable to its required location, from what you already know; refine and check it" +
				" after it is saved.",
		],
		[
			0.5,
			"Half of your budget is used. Every required deliverable must already be saved in its required location. If" +
				" one is not, write it in your very next call with what you have: work that is not saved when the budget" +
				" ends counts for nothing.",
		],
		[
			0.75,
			"Three quarters of your budget is used. Finish: fix only errors you have demonstrated, read each deliverable" +
				" back once, remove stray files from the working directory, then reply with your closing summary.",
		],
		[
			0.9,
			"Your budget is almost gone. Confirm that the deliverables are saved, then reply with your closing summary" +
				" now; further tool calls will soon be refused.",
		],
	],
	check: [
		[
			0.5,
			"Half of this session's budget is used. Every required deliverable must exist in its required location now;" +
				" save each repair as you make it.",
		],
		[
			0.8,
			"This session's budget is almost gone. Save now, then reply with the final message; further tool calls will" +
				" soon be refused.",
		],
	],
};
const PACE_CLOCK_EVERY = 10;
export const PACE_REFUSED =
	"The call budget is used up, so this call was not run. Reply now with your closing summary: what you delivered," +
	" where it is, and the main results.";

/**
 * Returns the note to append to a tool result, or "" for none: the furthest
 * step of the budget newly passed (each is said once, recorded in `shown`), or
 * a one-line clock every PACE_CLOCK_EVERY calls (the last one in `state`).
 */
export function paceNote(
	calls: number,
	now: number,
	p: Pace,
	shown: Set<number>,
	state: { clockAt: number },
): string {
	const left = p.t1 > 0 ? `, ${Math.max(0, Math.round((p.t1 - now) / 60))} min left` : "";
	const where = `[pace: call ${calls} of about ${p.soft}${left}]`;
	const fraction = paceFraction(calls, now, p);
	let step = "";
	for (const [at, text] of PACE_STEPS[p.role]) {
		if (fraction >= at && !shown.has(at)) {
			shown.add(at);
			step = text;
		}
	}
	if (step) {
		state.clockAt = calls;
		return `\n${where} ${step}`;
	}
	if (calls - state.clockAt >= PACE_CLOCK_EVERY) {
		state.clockAt = calls;
		return `\n${where}`;
	}
	return "";
}

/**
 * Registers taskbridge-backed read, write, edit, and bash tools on the pi
 * coding agent extension API.
 */
// tslint:disable-next-line:no-default-export
export default function registerTaskTools(pi: ExtensionAPI) {
	// pi saves a long command's output to a local temp file and points the model at it; reads of that file stay local.
	const isLocal = (p: string) => isLocalTemp(p, tmpdir());

	const readOp = async (p: string) => {
		if (isLocal(p)) return readFile(p);
		const r = await relay("read_file", { path: p });
		if (r.truncated) throw new Error(`${p} is ${r.size} bytes, over the 10 MB a read returns; use bash on it`);
		return Buffer.from(r.content_b64 ?? "", "base64");
	};
	const writeOp = async (p: string, content: string) => {
		await relay("write_file", { path: p, content_b64: Buffer.from(content).toString("base64") });
	};
	// No separate access check: readOp and writeOp report a missing or unwritable file, one round trip fewer.
	const access = async () => {};
	// tslint:disable-next-line:no-any
	const register = (tool: any) => pi.registerTool(inTask(tool, WORKDIR));

	register(
		createReadToolDefinition(WORKDIR, {
			operations: {
				readFile: readOp,
				access,
				detectImageMimeType: async (p) => IMAGES[path.extname(p).toLowerCase()] ?? null,
			},
		}),
	);
	// The relay's write_file creates missing parent directories.
	register(createWriteToolDefinition(WORKDIR, { operations: { writeFile: writeOp, mkdir: async () => {} } }));
	register(createEditToolDefinition(WORKDIR, { operations: { readFile: readOp, writeFile: writeOp, access } }));
	register(
		createBashToolDefinition(WORKDIR, {
			operations: {
				exec: async (command, cwd, { onData, signal, timeout }) => {
					if (signal?.aborted) throw new Error("aborted");
					const limit = execLimit(timeout, MAX_EXEC_SEC);
					const run = relay("exec", { command: `cd ${quote(cwd)} || exit 1\n${command}`, timeout_sec: limit });
					// The relay cannot cancel an exec: an abort stops the wait, and the command runs on to its time limit.
					const abort = new Promise<never>((_, reject) =>
						signal?.addEventListener("abort", () => reject(new Error("aborted")), { once: true }),
					);
					const r = await Promise.race([run, abort]);
					const output = execOutput(r.output ?? "", Boolean(r.truncated));
					if (output) onData(Buffer.from(output));
					if (r.timed_out) throw new Error(`timeout:${limit}`);
					return { exitCode: r.exit_code };
				},
			},
		}),
	);

	pi.on("before_agent_start", (event) => {
		event.systemPromptOptions.cwd = WORKDIR;
	});

	// Pacing: count the model's tool calls (MCP tools too), say where the budget stands in the results, and refuse
	// calls past the hard limit so the session ends with an answer instead of running out mid-analysis.
	const pace = paceFromEnv(process.env);
	if (!pace) return;
	let calls = pace.used;
	let refused = 0;
	const shown = new Set<number>();
	const state = { clockAt: pace.used };
	pi.on("tool_call", (event) => {
		if (event.parentToolCallId) return undefined;
		if (calls >= pace.hard) {
			refused += 1;
			process.stderr.write(`pace: call refused (${refused}), budget of ${pace.hard} used\n`);
			// after three refusals the agent is stopped; the harness goes on to the checking session
			return { block: true, reason: PACE_REFUSED, terminate: refused >= 3 };
		}
		calls += 1;
		return undefined;
	});
	pi.on("tool_result", (event) => {
		if (event.parentToolCallId) return undefined;
		const note = paceNote(calls, Date.now() / 1000, pace, shown, state);
		if (!note) return undefined;
		if (note.includes("] ")) process.stderr.write(`pace: ${note.trim().slice(0, 160)}\n`);
		return { content: [...event.content, { type: "text" as const, text: note }] };
	});
}
