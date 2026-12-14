import type { EngineEvent, EventsReplay } from "@contracts/engine-api";

export type StreamStatus = "connecting" | "open" | "reconnecting" | "closed";

export interface WsLike {
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev: unknown) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  send(data: string): void;
  close(): void;
}

export interface EventStreamOptions {
  url: () => string;
  replay: (afterSeq: number) => Promise<EventsReplay>;
  makeSocket?: (url: string) => WsLike;
  /** Each engine event exactly once, in sequence order. */
  onEvent: (ev: EngineEvent) => void;
  /** The engine restarted, or events were lost beyond the replay buffer: re-read jobs from the API. */
  onResync: (reason: "engine_restarted" | "gap") => void;
  onStatus?: (s: StreamStatus) => void;
  /** Download / library events: not numbered, delivered as they arrive (the UI re-reads lists after a reconnect). */
  onSide?: (msg: Record<string, unknown>) => void;
  backoffMs?: number[];
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
}

/**
 * The engine's WebSocket with reconnection. Every event carries a sequence number; after a reconnect the stream asks
 * the engine for exactly the events it missed (GET /events?after=N) and never delivers one twice. A new
 * instance_id means the engine itself restarted: the stream then asks the UI to resynchronise from /jobs.
 */
export class EventStream {
  private ws: WsLike | null = null;
  private lastSeq = 0;
  private instanceId: string | null = null;
  private attempt = 0;
  private timer: unknown = null;
  private stopped = false;
  private status: StreamStatus = "connecting";
  private pending: EngineEvent[] | null = null;   // live events that arrive while a replay is in flight

  constructor(private readonly o: EventStreamOptions) {}

  get seq() { return this.lastSeq; }
  get engineInstance() { return this.instanceId; }

  start(): void {
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer !== null) (this.o.clearTimer ?? clearTimeout)(this.timer as never);
    this.timer = null;
    const ws = this.ws;
    this.ws = null;
    if (ws) {
      ws.onclose = null;
      ws.close();
    }
    this.setStatus("closed");
  }

  private setStatus(s: StreamStatus) {
    if (s !== this.status) {
      this.status = s;
      this.o.onStatus?.(s);
    }
  }

  private connect(): void {
    if (this.stopped) return;
    this.setStatus(this.attempt === 0 ? "connecting" : "reconnecting");
    const make = this.o.makeSocket ?? ((u: string) => new WebSocket(u) as unknown as WsLike);
    let ws: WsLike;
    try {
      ws = make(this.o.url());
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;
    ws.onmessage = (m) => this.onMessage(m.data);
    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
      this.scheduleReconnect();
    };
    ws.onerror = () => { /* onclose follows */ };
  }

  private scheduleReconnect(): void {
    if (this.stopped) return;
    this.setStatus("reconnecting");
    const steps = this.o.backoffMs ?? [300, 1000, 2000, 4000, 8000];
    const ms = steps[Math.min(this.attempt, steps.length - 1)];
    this.attempt += 1;
    this.timer = (this.o.setTimer ?? setTimeout)(() => {
      this.timer = null;
      this.connect();
    }, ms);
  }

  private onMessage(raw: unknown): void {
    let msg: Record<string, unknown>;
    try {
      msg = JSON.parse(String(raw));
    } catch {
      return;
    }
    if (msg.type === "hello") {
      void this.onHello(String(msg.instance_id ?? ""), Number(msg.last_seq ?? 0));
      return;
    }
    if (typeof msg.seq !== "number") {
      if (msg.type === "download" || msg.type === "library_changed" || msg.type === "history_deleted"
          || msg.type === "setup_forge" || msg.type === "setup_llm") this.o.onSide?.(msg);
      return;
    }
    const ev = msg as unknown as EngineEvent;
    if (this.pending) {
      this.pending.push(ev);
      return;
    }
    this.deliver(ev);
  }

  private deliver(ev: EngineEvent): void {
    if (ev.seq <= this.lastSeq) return;            // already seen (replay overlap)
    this.lastSeq = ev.seq;
    this.o.onEvent(ev);
  }

  private async onHello(instanceId: string, engineSeq: number): Promise<void> {
    this.attempt = 0;
    const first = this.instanceId === null;
    if (!first && instanceId !== this.instanceId) {
      // A different engine process: its sequence numbers start over and our jobs may be gone.
      this.instanceId = instanceId;
      this.lastSeq = engineSeq;
      this.setStatus("open");
      this.o.onResync("engine_restarted");
      return;
    }
    this.instanceId = instanceId;
    if (first) {
      this.lastSeq = engineSeq;                     // the UI loads current state from /jobs itself
      this.setStatus("open");
      return;
    }
    if (engineSeq <= this.lastSeq) {
      this.setStatus("open");
      return;
    }
    this.pending = [];
    try {
      const r = await this.o.replay(this.lastSeq);
      if (r.instance_id !== this.instanceId || !r.complete) {
        this.lastSeq = r.last_seq;
        this.o.onResync(r.instance_id !== this.instanceId ? "engine_restarted" : "gap");
      } else {
        for (const ev of r.events) this.deliver(ev);
      }
    } catch {
      this.o.onResync("gap");
    } finally {
      const live = this.pending ?? [];
      this.pending = null;
      for (const ev of live) this.deliver(ev);
      this.setStatus("open");
    }
  }
}
