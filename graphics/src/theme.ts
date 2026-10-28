import type {CSSProperties} from "react";

export const FONT =
  '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", Arial, sans-serif';

export const INK = "#f5f2ea";
export const MUTED = "rgba(245, 242, 234, 0.62)";

export const shadow: CSSProperties = {
  textShadow: "0 2px 24px rgba(0, 0, 0, 0.55), 0 1px 2px rgba(0, 0, 0, 0.35)",
};

export const clamp = (value: number, lo = 0, hi = 1) =>
  Math.min(hi, Math.max(lo, value));
