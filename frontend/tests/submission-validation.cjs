// Run from frontend with node tests/submission-validation.cjs.
const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const vm = require("node:vm");
const { buildSync } = require("esbuild");
const source = buildSync({
  entryPoints: ["src/services/api.ts"], bundle: true, write: false,
  format: "iife", globalName: "client",
  define: { "import.meta.env.VITE_API_BASE_URL": '"/api"' },
}).outputFiles[0].text;

async function run() {
  const keys = [];
  let status;
  const client = vm.runInNewContext(source + "\nclient.createSubmissionClient()", {
    crypto: webcrypto,
    fetch: async (_, init) => {
      assert.equal(init.headers["Content-Type"], "application/json");
      const id = init.headers["Idempotency-Key"];
      assert.match(id, /^[\da-f-]{36}$/);
      keys.push(id);
      if (!status) throw new TypeError("lost response");
      return new Response("{}", { status });
    },
  });
  for (const save of [
    () => client.logProgress({ intent_type: "done", topics: [] }),
    () => client.logRestDay(),
    () => client.logPlatformProblem({ platform: "leetcode", problem_identifier: "42" }),
    () => client.submitRevisionReview({ problem_id: 42, confidence: 3 }),
  ]) {
    status = 0;
    await assert.rejects(save, /lost response/);
    status = 503;
    await assert.rejects(save);
    status = 200;
    await save();
    await save();
    const [first, retry, confirmed, repeat] = keys.slice(-4);
    assert.equal(first, retry);
    assert.equal(first, confirmed);
    assert.notEqual(first, repeat);
  }
  const review = confidence => client.submitRevisionReview({ problem_id: 42, confidence });
  status = 502;
  await assert.rejects(review(3));
  status = 409;
  await assert.rejects(review(4));
  status = 200;
  await review(4);
  assert.equal(new Set(keys.slice(-3)).size, 3);
  console.log("PASS four save paths, network and 503 retries, new actions, edits and conflicts");
}
run().catch(error => { console.error(error); process.exitCode = 1; });
