import { AsyncLocalStorage } from "node:async_hooks";
import { randomBytes } from "node:crypto";

const id = (n) => randomBytes(n).toString("hex");
const number = (value) => Number.isSafeInteger(value) && value >= 0;
const ns = (time) => String(BigInt(Math.round(time * 1e3)) * 1000n);
function usageAttrs({ model, provider, usage, costUSD, batch }) {
  const attrs = {};
  if (model) attrs["gen_ai.request.model"] = model;
  if (provider) attrs["gen_ai.system"] = provider;
  const input = usage?.inputTokens;
  const output = usage?.outputTokens;
  for (const [name, value] of Object.entries({
    input_tokens: input?.total ?? input,
    output_tokens: output?.total ?? output,
    "cache_read.input_tokens":
      input?.cacheRead ??
      usage?.inputTokenDetails?.cacheReadTokens ??
      usage?.cachedInputTokens,
    "cache_creation.input_tokens":
      input?.cacheWrite ?? usage?.inputTokenDetails?.cacheWriteTokens,
  }))
    if (number(value)) attrs["gen_ai.usage." + name] = value;
  if (batch === true) attrs["tracemeter.batch"] = true;
  if (Number.isFinite(costUSD) && costUSD >= 0)
    attrs["tracemeter.cost.usd"] = costUSD;
  else if (
    model &&
    (!number(attrs["gen_ai.usage.input_tokens"]) ||
      !number(attrs["gen_ai.usage.output_tokens"]))
  )
    attrs["tracemeter.cost.unknown"] = true;
  return Object.entries(attrs).map(([key, v]) => ({
    key,
    value:
      typeof v === "string"
        ? { stringValue: v }
        : typeof v === "boolean"
          ? { boolValue: v }
          : key === "tracemeter.cost.usd"
            ? { doubleValue: v }
            : { intValue: String(v) },
  }));
}

export function createTraceMeter({
  endpoint = "http://127.0.0.1:8765/v1/traces",
  ingestKey,
  timeoutMs = 1500,
  onError = () => {},
} = {}) {
  const url = new URL(endpoint);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    ingestKey !== undefined &&
    (!/^[A-Za-z0-9_-]{32,128}$/.test(ingestKey) ||
      typeof ingestKey !== "string")
  )
    throw new Error("Invalid product ingestion key");
  if (
    (!local && (!ingestKey || url.protocol !== "https:")) ||
    (ingestKey &&
      (!/^\/collect\/[a-z0-9][a-z0-9_-]{0,47}\/v1\/traces$/.test(
        url.pathname,
      ) ||
        url.search ||
        url.hash)) ||
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password
  )
    throw new Error(
      "TraceMeter requires a local endpoint or an HTTPS team collector with an ingestion key",
    );
  const context = new AsyncLocalStorage();
  function begin(name) {
    const parent = context.getStore();
    const start = Date.now(),
      clock = performance.now();
    const span = {
      name,
      traceId: parent?.traceId ?? id(16),
      spanId: id(8),
      parentSpanId: parent?.spanId,
      startTimeUnixNano: ns(start),
    };
    let sent = false;
    async function finish(metrics, failed = false) {
      if (sent) return;
      sent = true;
      try {
        span.endTimeUnixNano = ns(start + performance.now() - clock);
        span.status = { code: failed ? 2 : 1 };
        span.attributes = usageAttrs(metrics);
        const response = await fetch(url, {
          method: "POST",
          redirect: "error",
          signal: AbortSignal.timeout(timeoutMs),
          headers: {
            "Content-Type": "application/json",
            ...(ingestKey ? { Authorization: "Bearer " + ingestKey } : {}),
          },
          body: JSON.stringify({
            resourceSpans: [
              {
                scopeSpans: [
                  { scope: { name: "tracemeter.js" }, spans: [span] },
                ],
              },
            ],
          }),
        });
        if (!response.ok || (await response.json()).spans_written !== 1)
          throw new Error("TraceMeter could not record the step");
      } catch (error) {
        try {
          await onError(error);
        } catch {} // Telemetry must preserve application behavior.
      }
    }
    return { span, finish };
  }

  async function trace(name, fn, metrics = {}) {
    const { span, finish } = begin(name);
    try {
      const result = await context.run(span, fn);
      await finish({
        ...metrics,
        usage: metrics.usage ?? (metrics.model ? result?.usage : undefined),
      });
      return result;
    } catch (error) {
      await finish(metrics, true);
      throw error;
    }
  }

  function middleware({ version = "v4", provider } = {}) {
    const meta = (model) => ({
      provider: provider ?? model.provider?.split(".")[0],
      model: model.modelId,
    });
    return {
      specificationVersion: version,
      wrapGenerate: ({ doGenerate, model }) =>
        trace("generate", doGenerate, meta(model)),
      async wrapStream({ doStream, model }) {
        const { span, finish } = begin("stream");
        const info = meta(model);
        try {
          const result = await context.run(span, doStream);
          const reader = result.stream.getReader();
          let failed = false;
          let cancelled = false;
          const stream = new ReadableStream({
            async pull(controller) {
              try {
                const { value, done } = await reader.read();
                // Cancelling the source also resolves pending reads as done.
                // Only the cancel handler may finish the span in that case.
                if (cancelled) return;
                if (done) {
                  await finish(info, failed);
                  controller.close();
                  return;
                }
                if (value.type === "finish") info.usage = value.usage;
                if (value.type === "error") failed = true;
                controller.enqueue(value);
              } catch (err) {
                if (cancelled) return;
                await finish(info, true);
                controller.error(err);
              }
            },
            async cancel(reason) {
              cancelled = true;
              try {
                await reader.cancel(reason);
              } finally {
                await finish(info, true);
              }
            },
          });
          return { ...result, stream };
        } catch (error) {
          await finish(info, true);
          throw error;
        }
      },
    };
  }
  return {
    trace,
    middleware,
    record: (name, metrics) => begin(name).finish(metrics),
  };
}
