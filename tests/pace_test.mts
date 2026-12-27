// Offline test of the pacing in task-tools.ts: the pure functions and the two Pi hooks, with a fake Pi.
// Run where Pi's package is installed: node --experimental-strip-types tests/pace_test.mts
import assert from 'node:assert/strict';

const m = await import('../task-tools.ts');
let n = 0;
const ok = (name: string) => console.log(`PASS  ${++n}. ${name}`);

// 1. reading the budget
assert.equal(m.paceFromEnv({}), null);
assert.equal(m.paceFromEnv({ PLE_PACE_SOFT: 'x' }), null);
assert.deepEqual(m.paceFromEnv({ PLE_PACE_SOFT: '100' }), { soft: 100, hard: 130, used: 0, t0: 0, t1: 0, role: 'solve' });
assert.deepEqual(
	m.paceFromEnv({ PLE_PACE_SOFT: '30', PLE_PACE_HARD: '40', PLE_PACE_USED: '7', PLE_PACE_T0: '1000', PLE_PACE_T1: '4000', PLE_PACE_ROLE: 'check' }),
	{ soft: 30, hard: 40, used: 7, t0: 1000, t1: 4000, role: 'check' },
);
// a clock that does not run forward is ignored
assert.equal(m.paceFromEnv({ PLE_PACE_SOFT: '30', PLE_PACE_T0: '4000', PLE_PACE_T1: '1000' })!.t1, 0);
ok('paceFromEnv');

// 2. notes by calls only: a clock line every 10 calls, each step said once, in order
{
	const p = m.paceFromEnv({ PLE_PACE_SOFT: '100' })!;
	const shown = new Set<number>(), state = { clockAt: 0 };
	const said: Record<number, string> = {};
	for (let c = 1; c <= 100; c++) {
		const t = m.paceNote(c, 0, p, shown, state);
		if (t) said[c] = t;
	}
	assert.deepEqual(Object.keys(said).map(Number), [10, 20, 30, 40, 50, 60, 70, 75, 85, 90, 100]);
	assert.match(said[10], /^\n\[pace: call 10 of about 100\]$/);
	assert.match(said[30], /third of your budget/);
	assert.match(said[50], /Half of your budget/);
	assert.match(said[75], /Three quarters/);
	assert.match(said[90], /almost gone/);
	assert.doesNotMatch(said[60], /budget is/);
	ok('paceNote by calls');
}

// 3. the clock drives it when calls are slow; the furthest step passed is the one said
{
	const p = m.paceFromEnv({ PLE_PACE_SOFT: '100', PLE_PACE_T0: '1000', PLE_PACE_T1: '7000' })!;
	const shown = new Set<number>(), state = { clockAt: 0 };
	assert.equal(m.paceNote(1, 1100, p, shown, state), '');
	const t = m.paceNote(2, 4600, p, shown, state); // 60% of the time, 2 calls
	assert.match(t, /\[pace: call 2 of about 100, 40 min left\] Half of your budget/);
	assert.equal(m.paceNote(3, 4700, p, shown, state), '');
	assert.match(m.paceNote(4, 6500, p, shown, state), /almost gone/);
	assert.equal(m.paceFraction(50, 4000, p), 0.5);
	ok('paceNote by time');
}

// 4. the hooks, with a fake Pi
function fakePi() {
	const handlers: Record<string, Function> = {};
	const tools: string[] = [];
	return {
		handlers,
		tools,
		api: {
			registerTool: (t: { name: string }) => tools.push(t.name),
			on: (name: string, fn: Function) => {
				handlers[name] = fn;
			},
		},
	};
}
{
	for (const k of Object.keys(process.env)) if (k.startsWith('PLE_PACE_')) delete process.env[k];
	const none = fakePi();
	m.default(none.api as never);
	assert.deepEqual(none.tools.sort(), ['bash', 'edit', 'read', 'write']);
	assert.equal(none.handlers.tool_call, undefined, 'no budget set: no pacing hooks');
	ok('no budget: tools only');

	Object.assign(process.env, { PLE_PACE_SOFT: '10', PLE_PACE_HARD: '12', PLE_PACE_ROLE: 'solve' });
	const pi = fakePi();
	m.default(pi.api as never);
	const notes: Record<number, string> = {};
	for (let c = 1; c <= 12; c++) {
		assert.equal(pi.handlers.tool_call({ toolCallId: `c${c}`, toolName: 'bash', input: {} }), undefined, `call ${c} runs`);
		const r = pi.handlers.tool_result({ toolCallId: `c${c}`, input: {}, content: [{ type: 'text', text: 'out' }], isError: false });
		if (r) {
			assert.equal(r.content[0].text, 'out', 'the tool output is kept');
			notes[c] = r.content[1].text;
		}
	}
	assert.deepEqual(Object.keys(notes).map(Number), [3, 5, 8, 9]);
	assert.match(notes[3], /third/);
	assert.match(notes[9], /almost gone/);
	// nested calls (made by another tool) are not counted or noted
	assert.equal(pi.handlers.tool_call({ toolCallId: 'c1/1', parentToolCallId: 'c1', toolName: 'bash', input: {} }), undefined);
	assert.equal(pi.handlers.tool_result({ toolCallId: 'c1/1', parentToolCallId: 'c1', input: {}, content: [], isError: false }), undefined);
	const r13 = pi.handlers.tool_call({ toolCallId: 'c13', toolName: 'bash', input: {} });
	assert.deepEqual(r13, { block: true, reason: m.PACE_REFUSED, terminate: false });
	assert.equal(pi.handlers.tool_call({ toolCallId: 'c14', toolName: 'write', input: {} }).terminate, false);
	assert.equal(pi.handlers.tool_call({ toolCallId: 'c15', toolName: 'read', input: {} }).terminate, true);
	ok('hooks: notes, refusal past the hard limit, stop after three refusals');

	// a restarted run starts from the calls already used
	Object.assign(process.env, { PLE_PACE_SOFT: '10', PLE_PACE_HARD: '12', PLE_PACE_USED: '11' });
	const again = fakePi();
	m.default(again.api as never);
	assert.equal(again.handlers.tool_call({ toolCallId: 'd1', toolName: 'bash', input: {} }), undefined);
	const r = again.handlers.tool_result({ toolCallId: 'd1', input: {}, content: [], isError: false });
	assert.match(r.content[0].text, /call 12 of about 10\] Your budget is almost gone/);
	assert.equal(again.handlers.tool_call({ toolCallId: 'd2', toolName: 'bash', input: {} }).block, true);
	ok('restart: calls carried over');
}
console.log('ALL PASS');
