import React from "react";
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {clamp, FONT, INK, MUTED, shadow} from "./theme";

export type LowerThirdProps = {
  durationInFrames: number;
  fps: number;
  width: number;
  height: number;
  props: {
    name: string;
    role: string;
    accent: string;
    side: "left" | "right";
  };
};

export const LowerThird: React.FC<LowerThirdProps> = ({props: content}) => {
  const frame = useCurrentFrame();
  const {fps, width, height, durationInFrames} = useVideoConfig();
  const enter = clamp(
    spring({frame, fps, config: {damping: 200, mass: 0.75}}),
  );
  const exit = interpolate(
    frame,
    [durationInFrames - Math.round(fps * 0.45), durationInFrames - 1],
    [1, 0],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const nameSize = Math.round(width * 0.028);
  const roleSize = Math.round(width * 0.0135);
  const right = content.side === "right";
  const drift = (1 - enter) * (right ? 34 : -34);

  return (
    <AbsoluteFill style={{fontFamily: FONT, color: INK}}>
      <div
        style={{
          position: "absolute",
          bottom: Math.round(height * 0.09),
          left: right ? undefined : Math.round(width * 0.06),
          right: right ? Math.round(width * 0.06) : undefined,
          display: "flex",
          alignItems: "stretch",
          gap: Math.round(width * 0.013),
          padding: `${Math.round(height * 0.022)}px ${Math.round(width * 0.02)}px`,
          background: "rgba(10, 12, 14, 0.78)",
          border: "1px solid rgba(255, 255, 255, 0.09)",
          borderRadius: Math.max(6, Math.round(width * 0.005)),
          boxShadow: "0 18px 60px rgba(0,0,0,0.35)",
          opacity: exit,
          transform: `translateX(${drift}px)`,
          backdropFilter: "blur(14px)",
        }}
      >
        <div
          style={{
            width: Math.max(2, Math.round(width * 0.0024)),
            borderRadius: 2,
            background: content.accent,
            transform: `scaleY(${enter})`,
            transformOrigin: "top",
          }}
        />
        <div style={{display: "flex", flexDirection: "column", gap: roleSize * 0.55}}>
          <div
            style={{
              ...shadow,
              fontSize: nameSize,
              lineHeight: 1.1,
              fontWeight: 560,
              letterSpacing: -nameSize * 0.012,
              whiteSpace: "pre-wrap",
            }}
          >
            {content.name}
          </div>
          {content.role ? (
            <div
              style={{
                fontSize: roleSize,
                letterSpacing: roleSize * 0.14,
                textTransform: "uppercase",
                color: MUTED,
                fontWeight: 500,
              }}
            >
              {content.role}
            </div>
          ) : null}
        </div>
      </div>
    </AbsoluteFill>
  );
};
