import { test } from "node:test";
import assert from "node:assert/strict";
import { createTraceMeter } from "./index.js";
import { createServer } from "node:http";
import { once } from "node:events";

async function receiver(t) {
  const spans = [];
  const server = createServer(async (req, res) => {
    let data = "";
    for await (const chunk of req) data += chunk;
    spans.push(JSON.parse(data).resourceSpans[0].scopeSpans[0].spans[0]);
    res.end('{"spans_written":1}');
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  const tm = createTraceMeter({
    endpoint: "http://127.0.0.1:" + server.address().port + "/v1/traces",
  });
  return { tm, spans };
}

test("Nested calls, cache accounting and streamed usage with no prompt data", async (t) => {
  const { tm, spans } = await receiver(t);
  const model = { modelId: "gpt-4o", provider: "openai.responses" };
  const usage = {
    inputTokens: { total: 10, cacheRead: 5 },
    outputTokens: { total: 7 },
  };
  const mw = tm.middleware();
  await tm.trace("task", async () => {
    const generated = await mw.wrapGenerate({
      model,
      doGenerate: async () => ({ text: "sensitive", usage }),
    });
    assert.equal(generated.text, "sensitive");
    const r = await mw.wrapStream({
      model,
      doStream: async () => ({
        stream: new ReadableStream({
          start(c) {
            c.enqueue({ type: "finish", usage });
            c.close();
          },
        }),
      }),
    });
    for await (const event of r.stream) assert.deepEqual(event.usage, usage);
  });
  assert.equal(spans.length, 3);
  for (const s of spans.slice(0, 2)) {
    assert.equal(s.traceId, spans[2].traceId);
    assert.equal(s.parentSpanId, spans[2].spanId);
    assert.equal(
      s.attributes.find((a) => a.key.includes("cache_read")).value.intValue,
      "5",
    );
  }
  await assert.rejects(
    tm.trace("failure", () => {
      throw Error("sensitive");
    }),
    /sensitive/,
  );
  assert.equal(spans[3].status.code, 2);
  assert.ok(!JSON.stringify(spans).includes("sensitive"));
});
test("Local only, independent of availability", async () => {
  assert.throws(() => createTraceMeter({ endpoint: "https://example.com" }));
  let errors = 0;
  const tm = createTraceMeter({
    endpoint: "http://127.0.0.1:1",
    onError: () => errors++,
  });
  assert.equal(await tm.trace("ok", () => 42), 42);
  assert.equal(errors, 1);
});

test("Cancelled streams record one failed step without the cancellation reason", async (t) => {
  const { tm, spans } = await receiver(t);
  const result = await tm.middleware({ version: "v3" }).wrapStream({
    model: { modelId: "gpt-4o", provider: "openai.responses" },
    doStream: async () => ({ stream: new ReadableStream() }),
  });
  await result.stream.cancel("sensitive reason");
  assert.equal(spans.length, 1);
  assert.equal(spans[0].status.code, 2);
  assert.ok(
    spans[0].attributes.some(
      (a) => a.key === "tracemeter.cost.unknown" && a.value.boolValue === true,
    ),
  );
  assert.ok(!JSON.stringify(spans).includes("sensitive"));
});

test("Team ingestion only attaches the key to the configured product", async (t) => {
  const ingestKey = "a".repeat(43);
  const path = "/collect/support/v1/traces";
  for (const endpoint of [
    "http://example.test" + path,
    "https://example.test/v1/traces",
    "https://user@example.test" + path,
    "https://example.test" + path + "?test",
  ])
    assert.throws(() => createTraceMeter({ endpoint, ingestKey }));
  assert.throws(() =>
    createTraceMeter({
      endpoint: "https://example.test" + path,
      ingestKey: "bad",
    }),
  );
  const requests = [];
  const server = createServer((req, res) => {
    requests.push([req.url, req.headers.authorization]);
    req.resume();
    res.writeHead(307, { Location: "/unintended" });
    res.end();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  const tm = createTraceMeter({
    endpoint: "http://127.0.0.1:" + server.address().port + path,
    ingestKey,
  });
  await tm.trace("task", async () => 42);
  assert.deepEqual(requests, [[path, "Bearer " + ingestKey]]);
});
