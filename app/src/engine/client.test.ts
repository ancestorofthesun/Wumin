import { describe, expect, it } from "vitest";
import { EngineClient, EngineRequestError } from "./client";

const ep = { url: "http://127.0.0.1:5555", token: "T".repeat(40), mediaToken: "m t" };

function fakeFetch(status: number, body: unknown, capture?: (url: string, init: RequestInit) => void): typeof fetch {
  return (async (url: string, init: RequestInit) => {
    capture?.(url, init);
    return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  }) as unknown as typeof fetch;
}

describe("EngineClient", () => {
  it("sends the token and parses JSON", async () => {
    let seen: RequestInit | undefined;
    const c = new EngineClient(ep, fakeFetch(200, { ok: true }, (_u, i) => (seen = i)));
    await c.health();
    expect((seen!.headers as Record<string, string>).Authorization).toBe(`Bearer ${ep.token}`);
  });

  it("accepts 202 for submitted jobs", async () => {
    const c = new EngineClient(ep, fakeFetch(202, { job: { id: "job_1", state: "queued" } }));
    expect((await c.submit({ description: "x" })).id).toBe("job_1");
  });

  it("turns engine errors into calm messages, keeping the technical detail", async () => {
    const c = new EngineClient(ep, fakeFetch(503, { error: { code: "forge_not_found", message: "No Forge Neo installation found." } }));
    const e = await c.status().catch((x) => x);
    expect(e).toBeInstanceOf(EngineRequestError);
    expect(e.friendly).toMatch(/couldn't find Forge/);
    expect(e.technical).toContain("No Forge Neo installation found.");
    expect(e.status).toBe(503);
  });

  it("reports an unreachable engine without throwing raw network errors", async () => {
    const c = new EngineClient(ep, (async () => { throw new TypeError("Failed to fetch"); }) as unknown as typeof fetch);
    const e = await c.health().catch((x) => x);
    expect(e.code).toBe("unreachable");
    expect(e.status).toBe(0);
  });

  it("builds image and websocket URLs with encoded tokens", () => {
    const c = new EngineClient(ep, fakeFetch(200, {}));
    expect(c.imageUrl("20261206_000000_abcdef")).toBe("http://127.0.0.1:5555/api/v1/history/20261206_000000_abcdef/image?mt=m%20t");
    expect(c.wsUrl()).toMatch(/^ws:\/\/127\.0\.0\.1:5555\/api\/v1\/ws\?token=T+$/);
  });
});
