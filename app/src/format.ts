export function timecode(seconds: number, fps?: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00.0";
  const total = Math.max(0, seconds);
  const minutes = Math.floor(total / 60);
  const rest = total - minutes * 60;
  const whole = Math.floor(rest);
  const tenth = Math.floor((rest - whole) * 10);
  const label = `${minutes}:${String(whole).padStart(2, "0")}.${tenth}`;
  return fps ? `${label}` : label;
}

export function short(seconds: number): string {
  if (!Number.isFinite(seconds)) return "0s";
  if (seconds < 10) return `${seconds.toFixed(2).replace(/0$/, "")}s`;
  return `${seconds.toFixed(1)}s`;
}

export function round(value: number, places = 3): number {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
}

// The op layer wants explicit time strings for source and timeline points.
export function timeValue(seconds: number): string {
  return `${round(Math.max(0, seconds))}s`;
}

export function slug(value: string): string {
  return value
    .replace(/[^a-zA-Z0-9-_ ]/g, "")
    .trim()
    .replace(/\s+/g, "-");
}

export function ago(iso: string | null): string {
  if (!iso) return "";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const delta = Math.max(0, (Date.now() - then) / 1000);
  if (delta < 45) return "just now";
  if (delta < 3600) return `${Math.round(delta / 60)}m ago`;
  if (delta < 86400) return `${Math.round(delta / 3600)}h ago`;
  return `${Math.round(delta / 86400)}d ago`;
}

export function compact(value: unknown, limit = 90): string {
  let text: string;
  try {
    text = JSON.stringify(value);
  } catch {
    text = String(value);
  }
  if (!text) return "";
  text = text.replace(/"[^"]+":/g, (match) => match.slice(1, -2) + ":");
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

export function clockRuler(seconds: number): string {
  if (seconds >= 60) {
    const m = Math.floor(seconds / 60);
    const s = Math.round(seconds % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }
  return `${Number(seconds.toFixed(seconds < 10 ? 1 : 0))}s`;
}

export function tickStep(duration: number, width: number): number {
  const target = 72; // px between labels
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];
  const pxPerSecond = width / Math.max(duration, 0.001);
  return steps.find((step) => step * pxPerSecond >= target) ?? 300;
}
