# TraceMeter for Node.js

Send timing and usage to the local Python dashboard over OTLP/HTTP. This is an ESM package with TypeScript declarations for Node.js 18 or newer.

## Connect from the dashboard

1. Run `tracemeter` and choose **Trace my application → Node.js**.
2. Download the matching `tracemeter-node.tgz` into your application folder. In that folder run `npm install ./tracemeter-node.tgz`. The SDK has no runtime dependencies. Keep the archive with your project if your package manifest references it.
3. Copy the connection snippet, which includes the port and database path for this dashboard. Use it before your first model call. The launcher confirms new calls in Local DB.

## Connect from a checkout

You can also install from a local checkout and use a dedicated dashboard.

```sh
npm install /path/to/tracemeter/sdk/js
tracemeter serve --open
```

Use the same machine for both processes. With the multi-project launcher, set `endpoint` to `http://127.0.0.1:8765/space/local/v1/traces` and adjust the port to match the printed URL.

## Record an offline example

To keep synthetic costs out of real projects, start a dedicated dashboard with `tracemeter serve --db example.db --open` on a free default port. Save the following as `example.mjs` and run `node example.mjs` in another terminal.

```js
import { createTraceMeter } from "@kazu-labs/tracemeter";

const meter = createTraceMeter({ onError: console.warn });
await meter.trace("reply", async () => {
  await meter.record("generate", {
    provider: "openai",
    model: "gpt-4o",
    usage: { inputTokens: 1000, outputTokens: 200, cachedInputTokens: 500 }
  });
});
```

This records synthetic counts. Use `meter.trace("generate", fn, {model, provider})` to time a real function returning `usage`. Provide `costUSD` for an exact charge or `batch: true` for batch pricing.

## Vercel AI SDK

Use your existing language model as `baseModel`. This middleware records `generateText` and `streamText` calls. Your provider's usual fees apply.

```ts
import { wrapLanguageModel, generateText } from "ai";
import { createTraceMeter } from "@kazu-labs/tracemeter";

const meter = createTraceMeter();
const model = wrapLanguageModel({
  model: baseModel,
  middleware: meter.middleware({ version: "v4", provider: "openai" }),
});
const result = await meter.trace("reply", () =>
  generateText({ model, prompt: "What is 3 + 4?" })
);
```

Match `version` to the model specification (`v2`, `v3` or `v4`). Set `provider` to the pricing key, such as `gemini` for Google. Consume or cancel streams so the step closes. Avoid duplicate instrumentation of a single request.

By default only loopback endpoints are accepted. Each finished step waits for a write, with a default timeout of 1.5 seconds. Export errors go to the optional `onError` callback. The app still receives the original result or error. Use static step names because names, provider and model IDs are recorded. The SDK omits prompts, answers and error messages. Test with `npm test` in this directory.

## Optional team collector

For server-side code, use the endpoint and ingestion key for one product from **Connect app** on your private team server. Set the key in the server environment. Keep it out of browser bundles.

```js
import { createTraceMeter } from "@kazu-labs/tracemeter";

const meter = createTraceMeter({
  endpoint: "https://traces.example.com/collect/support/v1/traces",
  ingestKey: process.env.TRACEMETER_INGEST_KEY,
  onError: console.warn,
});
```

Replace the hostname and product key. Remote endpoints require HTTPS, the matching collection path and a key. Redirects are rejected. Step names, IDs, timing, status and usage metadata are sent to this server.
