import { describe, expect, it } from "vitest";
import type { EngineEvent, EventsReplay } from "@contracts/engine-api";
import { EventStream, type WsLike } from "./events";

class FakeSocket implements WsLike {
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  closed = false;
  send() {}
  close() { this.closed = true; }
  hello(instance: string, seq: number) { this.onmessage?.({ data: JSON.stringify({ type: "hello", instance_id: instance, last_seq: seq }) }); }
  ev(seq: number, type = "progress", job = "j1") {
    this.onmessage?.({ data: JSON.stringify({ seq, type, job_id: job, job_kind: "generate", t: seq, data: {} }) });
  }
  drop() { this.onclose?.({}); }
}

function harness(replayImpl?: (after: number) => Promise<EventsReplay>) {
  const sockets: FakeSocket[] = [];
  const got: number[] = [];
  const resyncs: string[] = [];
  const timers: Array<() => void> = [];
  const replays: number[] = [];
  const s = new EventStream({
    url: () => "ws://x",
    makeSocket: () => { const k = new FakeSocket(); sockets.push(k); return k; },
    replay: (after) => { replays.push(after); return replayImpl ? replayImpl(after) : Promise.resolve({ instance_id: "A", last_seq: after, events: [], complete: true }); },
    onEvent: (e: EngineEvent) => got.push(e.seq),
    onResync: (r) => resyncs.push(r),
    setTimer: (fn) => { timers.push(fn); return timers.length; },
    clearTimer: () => {},
  });
  return { s, sockets, got, resyncs, timers, replays, flush: () => new Promise((r) => setTimeout(r, 0)) };
}

describe("EventStream", () => {
  it("delivers live events once and in order", () => {
    const h = harness();
    h.s.start();
    h.sockets[0].hello("A", 4);
    h.sockets[0].ev(5); h.sockets[0].ev(6); h.sockets[0].ev(6); h.sockets[0].ev(3);
    expect(h.got).toEqual([5, 6]);
  });

  it("replays exactly the missed events after a reconnect, without duplicates", async () => {
    const h = harness(async (after) => ({
      instance_id: "A", last_seq: 9, complete: true,
      events: [7, 8, 9].filter((n) => n > after).map((seq) => ({ seq, type: "progress", job_id: "j1", job_kind: "generate", t: seq, data: {} } as EngineEvent)),
    }));
    h.s.start();
    h.sockets[0].hello("A", 5);
    h.sockets[0].ev(6);
    h.sockets[0].drop();
    expect(h.timers.length).toBe(1);
    h.timers[0]();                          // reconnect
    h.sockets[1].hello("A", 9);
    h.sockets[1].ev(9);                     // live event racing the replay
    h.sockets[1].ev(10);
    await h.flush();
    expect(h.replays).toEqual([6]);
    expect(h.got).toEqual([6, 7, 8, 9, 10]);
    expect(h.resyncs).toEqual([]);
  });

  it("asks for a resync when the engine restarted", async () => {
    const h = harness();
    h.s.start();
    h.sockets[0].hello("A", 3);
    h.sockets[0].drop();
    h.timers[0]();
    h.sockets[1].hello("B", 0);
    await h.flush();
    expect(h.resyncs).toEqual(["engine_restarted"]);
    h.sockets[1].ev(1);
    expect(h.got).toEqual([1]);
  });

  it("asks for a resync when the replay buffer no longer covers the gap", async () => {
    const h = harness(async () => ({ instance_id: "A", last_seq: 5000, events: [], complete: false }));
    h.s.start();
    h.sockets[0].hello("A", 1);
    h.sockets[0].drop();
    h.timers[0]();
    h.sockets[1].hello("A", 5000);
    await h.flush();
    expect(h.resyncs).toEqual(["gap"]);
    h.sockets[1].ev(5001);
    expect(h.got).toEqual([5001]);
  });

  it("backs off between attempts and stops cleanly", () => {
    const h = harness();
    h.s.start();
    h.sockets[0].drop();
    h.timers[0]();
    h.sockets[1].drop();
    expect(h.timers.length).toBe(2);
    h.s.stop();
    h.timers[1]();
    expect(h.sockets.length).toBe(2);       // no reconnect after stop
  });
});
