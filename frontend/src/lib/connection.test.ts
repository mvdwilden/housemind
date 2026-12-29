import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Connection } from "./connection.svelte";

// The screen's connection without a browser: a socket that opens, falls away and comes back.
class Socket {
  static OPEN = 1;
  static CONNECTING = 0;
  static all: Socket[] = [];
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  constructor() {
    Socket.all.push(this);
  }
  send(text: string): void {
    this.sent.push(JSON.parse(text) as Record<string, unknown>);
  }
  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }
  close(): void {
    this.drop();
  }
  drop(): void {
    this.readyState = 3;
    this.onclose?.();
  }
  say(message: Record<string, unknown>): void {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const texts = { "ui.not_sent": "No connection.", "ui.not_sure": "Not sure.", "ui.offline": "Retrying" };
const words = (conn: Connection) => conn.notices.map((n) => `${n.kind}: ${n.text}`);

function connected(): { conn: Connection; socket: Socket } {
  const conn = new Connection();
  conn.connect();
  const socket = Socket.all[Socket.all.length - 1];
  socket.open();
  socket.say({ type: "snapshot", snapshot: { texts, fallback: {}, prefs: {} } });
  return { conn, socket };
}

beforeEach(() => {
  vi.useFakeTimers();
  Socket.all = [];
  const page = { location: { href: "http://localhost/" }, addEventListener: () => undefined, isSecureContext: true };
  vi.stubGlobal("WebSocket", Socket);
  vi.stubGlobal("window", Object.assign(page, { parent: page }));
  vi.stubGlobal("document", { hidden: false, addEventListener: () => undefined, visibilityState: "visible", activeElement: null });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a tap", () => {
  it("without a connection says that it did not arrive, and its switch goes back", () => {
    const { conn, socket } = connected();
    socket.drop();
    const heard: boolean[] = [];
    expect(conn.send({ type: "house_setting", key: "calendar", value: true }, (ok) => heard.push(ok))).toBe(false);
    expect(heard).toEqual([false]);
    expect(words(conn)).toEqual(["problem: No connection."]);
  });

  it("on its way when the connection falls away says that it is not sure", () => {
    const { conn, socket } = connected();
    const heard: boolean[] = [];
    conn.send({ type: "pause", minutes: 60 }, (ok) => heard.push(ok));
    socket.drop();
    expect(heard).toEqual([false]);
    expect(words(conn)).toEqual(["problem: Not sure."]);
  });

  it("that was answered says nothing when the connection falls away later", () => {
    const { conn, socket } = connected();
    const heard: boolean[] = [];
    conn.send({ type: "pause", minutes: 60 }, (ok) => heard.push(ok));
    const n = socket.sent[socket.sent.length - 1].n as number;
    socket.say({ type: "done", n, ok: true });
    socket.drop();
    expect(heard).toEqual([true]);
    expect(conn.notices).toHaveLength(0);
  });

  it("the screen makes by itself says nothing", () => {
    const { conn, socket } = connected();
    socket.drop();
    conn.get("devices");
    conn.send({ type: "set_pref", key: "brain_tab", value: "rules" });
    expect(conn.notices).toHaveLength(0);
  });

  it("on a line that is open and dead is said within a dozen seconds, and a new one is tried", () => {
    const { conn, socket } = connected();
    const heard: boolean[] = [];
    conn.send({ type: "pause", minutes: 60 }, (ok) => heard.push(ok));
    vi.advanceTimersByTime(9_000);
    expect(conn.notices).toHaveLength(0);
    vi.advanceTimersByTime(2_000);
    expect(heard).toEqual([false]);
    expect(words(conn)).toEqual(["problem: Not sure."]);
    expect(conn.online).toBe(false);
    vi.advanceTimersByTime(1_000);
    const back = Socket.all[Socket.all.length - 1];
    expect(back).not.toBe(socket);
    socket.say({ type: "done", n: 1, ok: true }); // the old line says nothing any more
    back.open();
    expect(conn.online).toBe(true);
    expect(heard).toEqual([false]);
  });

  it("that HouseMind read and is still at work on is waited for, with the ones after it", () => {
    const { conn, socket } = connected();
    const heard: string[] = [];
    conn.send({ type: "talk", text: "why" }, (ok) => heard.push(`one ${ok}`));
    socket.say({ type: "got", n: socket.sent[socket.sent.length - 1].n });
    conn.send({ type: "pause", minutes: 60 }, (ok) => heard.push(`two ${ok}`));
    vi.advanceTimersByTime(40_000);
    expect(heard).toEqual([]);
    expect(conn.online).toBe(true);
    const [one, two] = socket.sent.slice(-2).map((m) => m.n);
    socket.say({ type: "done", n: one, ok: true });
    socket.say({ type: "got", n: two });
    socket.say({ type: "done", n: two, ok: true });
    vi.advanceTimersByTime(30_000);
    expect(heard).toEqual(["one true", "two true"]);
    expect(conn.notices).toHaveLength(0);
  });

  it("that HouseMind did not keep is a message of its own kind, above the windows", () => {
    const { conn, socket } = connected();
    socket.say({ type: "saved", text: "Not kept.", brief: false, problem: true });
    socket.say({ type: "saved", text: "Something else.", brief: false, problem: true });
    expect(words(conn)).toEqual(["problem: Not kept.", "problem: Something else."]);
  });

  it("more than HouseMind reads: what was still waiting is lost, said once", () => {
    const { conn, socket } = connected();
    const heard: boolean[] = [];
    conn.send({ type: "pause", minutes: 60 }, (ok) => heard.push(ok));
    socket.say({ type: "saved", text: "Too fast.", brief: false, problem: true, lost: true });
    socket.drop();
    expect(heard).toEqual([false]);
    expect(words(conn)).toEqual(["problem: Too fast."]);
  });
});

describe("connected again", () => {
  it("asks every list this screen has anew, also with the tab still open (audit P3-16)", () => {
    const { conn, socket } = connected();
    conn.get("devices");
    conn.send({ type: "get", what: "naming" });
    conn.get("devices");
    conn.get("logbook", { period: "day", day: "2026-12-01" }); // comes again with every picture
    socket.drop();
    vi.advanceTimersByTime(1000);
    const back = Socket.all[Socket.all.length - 1];
    expect(back).not.toBe(socket);
    back.open();
    expect(back.sent.map((m) => (m.type === "get" ? `get ${String(m.what)}` : m.type))).toEqual(["hello", "get devices", "get naming"]);
  });
});

describe("a try to connect that hangs", () => {
  it("is given up after ten seconds, and the next one follows", () => {
    const { socket } = connected();
    socket.drop();
    vi.advanceTimersByTime(1000);
    expect(Socket.all).toHaveLength(2);
    vi.advanceTimersByTime(9900);
    expect(Socket.all).toHaveLength(2); // still trying
    vi.advanceTimersByTime(100 + 2000);
    expect(Socket.all).toHaveLength(3);
  });

  it("that did connect is left alone", () => {
    const { conn, socket } = connected();
    vi.advanceTimersByTime(60000);
    expect(socket.readyState).toBe(1);
    expect(conn.online).toBe(true);
    expect(Socket.all).toHaveLength(1);
  });
});

describe("Vesta's window", () => {
  const choices = [{ id: "house", text: "How is the house?", kind: "tap" }];

  it("closed before she answered stays closed, and a new tap opens it", () => {
    const { conn, socket } = connected();
    conn.send({ type: "orb_tap" });
    conn.closeVesta();
    socket.say({ type: "say", text: "What can I do for you?", choices, listen: true });
    vi.advanceTimersByTime(10_000);
    expect(conn.vesta.open).toBe(false);
    expect(conn.listening).toBe(false);
    conn.send({ type: "orb_tap" });
    socket.say({ type: "say", text: "What can I do for you?", choices });
    expect(conn.vesta.open).toBe(true);
  });

  it("closed after she answered opens for a yes or no question", () => {
    const { conn, socket } = connected();
    conn.send({ type: "orb_tap" });
    socket.say({ type: "say", text: "What can I do for you?", choices });
    conn.closeVesta();
    socket.say({ type: "say", text: "Shall I keep this rule?", confirm: "token" });
    expect(conn.vesta.open).toBe(true);
  });
});
