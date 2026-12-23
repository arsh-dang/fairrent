// Who a public visitor is, and how often one address may ask (SPEC 15, AC-130, AC-132, AC-133).
// The counts are in memory, on one machine: an address is held only until its minute is over, and is
// never written down or logged.

export const COOKIE = "__Host-fairrent";
export const COOKIE_SECONDS = 86_400;
export const PER_MINUTE = 120;
const MINUTE = 60_000;
const MAX_ADDRESSES = 10_000;

export const isVisitor = (value: string | undefined): value is string =>
  value !== undefined && /^[0-9a-f]{64}$/.test(value);

export function newVisitor(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

/** The visitor's own cookie from a request, if it is one of ours. */
export function visitorOf(headers: Headers): string | undefined {
  for (const part of (headers.get("cookie") ?? "").split(";")) {
    const [name, value] = part.trim().split("=");
    if (name === COOKIE && isVisitor(value)) return value;
  }
  return undefined;
}

// the hosting platform's own header: it replaces whatever a visitor sends under this name
const ADDRESS_HEADER = "fly-client-ip";
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$/;

/** The eight groups of an IPv6 address, or null when it is not one. */
function groups(address: string): number[] | null {
  if (!/^[0-9a-f:.]+$/i.test(address) || !address.includes(":")) return null;
  let text = address.toLowerCase();
  const dotted = /(?:\d{1,3}\.){3}\d{1,3}$/.exec(text)?.[0];
  if (dotted) {
    if (!IPV4.test(dotted)) return null;
    const [a, b, c, d] = dotted.split(".").map(Number) as [number, number, number, number];
    const hex = (high: number, low: number) => (high * 256 + low).toString(16);
    text = `${text.slice(0, -dotted.length)}${hex(a, b)}:${hex(c, d)}`;
  }
  const halves = text.split("::");
  if (halves.length > 2) return null;
  const [head, tail] = halves.map((half) => (half ? half.split(":") : []));
  const missing = 8 - head!.length - (tail?.length ?? 0);
  if (halves.length === 1 ? missing !== 0 : missing < 1) return null;
  const all = [...head!, ...Array<string>(missing).fill("0"), ...(tail ?? [])];
  if (!all.every((part) => /^[0-9a-f]{1,4}$/.test(part))) return null;
  return all.map((part) => parseInt(part, 16));
}

/** One visitor's network: an IPv4 address, or the /64 of an IPv6 one. */
export function network(address: string): string | null {
  if (IPV4.test(address)) return address;
  const parts = groups(address);
  if (!parts) return null;
  if (parts.slice(0, 5).every((part) => part === 0) && parts[5] === 0xffff) {
    return [parts[6]! >> 8, parts[6]! & 255, parts[7]! >> 8, parts[7]! & 255].join(".");
  }
  const prefix = parts.slice(0, 4).map((part) => part.toString(16));
  return `${prefix.join(":")}::/64`;
}

/** The address the platform says the request came from. */
export function clientAddress(headers: Headers): string | null {
  const address = headers.get(ADDRESS_HEADER) ?? "";
  return network(address) === null ? null : address;
}

const windows = new Map<string, { started: number; count: number }>();

export const forgetAll = () => windows.clear();
export const held = () => windows.size;

/** Counts one request: null if it fits in this minute, else the seconds until the next. */
export function allow(who: string, now: number): number | null {
  // a new window goes to the end, so the finished ones are at the front
  for (const [key, old] of windows) {
    if (now - old.started < MINUTE) break;
    windows.delete(key);
  }
  let window = windows.get(who);
  if (!window) {
    // full: the oldest goes, so memory stays bounded
    if (windows.size >= MAX_ADDRESSES) windows.delete(windows.keys().next().value!);
    window = { started: now, count: 0 };
    windows.set(who, window);
  }
  if (window.count >= PER_MINUTE) return Math.ceil((window.started + MINUTE - now) / 1000);
  window.count += 1;
  return null;
}
