export type Usage = {
  inputTokens?:
    number | { total?: number; cacheRead?: number; cacheWrite?: number };
  inputTokenDetails?: { cacheReadTokens?: number; cacheWriteTokens?: number };
  outputTokens?: number | { total?: number };
  cachedInputTokens?: number;
};
export type Metrics = {
  model?: string;
  provider?: string;
  usage?: Usage;
  costUSD?: number;
  batch?: boolean;
};
type Model = { provider: string; modelId: string };
type Middleware<V extends "v2" | "v3" | "v4"> = {
  readonly specificationVersion: V;
  wrapGenerate<T>(opts: {
    doGenerate: () => PromiseLike<T>;
    model: Model;
  }): Promise<T>;
  wrapStream<T extends { stream: ReadableStream<unknown> }>(opts: {
    doStream: () => PromiseLike<T>;
    model: Model;
  }): Promise<T>;
};
export declare function createTraceMeter(options?: {
  endpoint?: string;
  ingestKey?: string;
  timeoutMs?: number;
  onError?: (error: unknown) => void;
}): {
  trace<T>(
    name: string,
    fn: () => T | PromiseLike<T>,
    metrics?: Metrics,
  ): Promise<T>;
  record(name: string, metrics: Metrics): Promise<void>;
  middleware<V extends "v2" | "v3" | "v4" = "v4">(options?: {
    version?: V;
    provider?: string;
  }): Middleware<V>;
};
