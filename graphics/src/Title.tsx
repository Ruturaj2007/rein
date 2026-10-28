import React from "react";
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {clamp, FONT, INK, MUTED, shadow} from "./theme";

export type TitleProps = {
  durationInFrames: number;
  fps: number;
  width: number;
  height: number;
  props: {
    text: string;
    subtitle: string;
    accent: string;
  };
};

export const Title: React.FC<TitleProps> = ({props: content}) => {
  const frame = useCurrentFrame();
  const {fps, width, height, durationInFrames} = useVideoConfig();
  const enter = spring({frame, fps, config: {damping: 200, mass: 0.8}});
  const exit = interpolate(
    frame,
    [durationInFrames - Math.round(fps * 0.55), durationInFrames - 1],
    [1, 0],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const opacity = clamp(enter) * exit;
  const titleSize = Math.round(width * 0.062);
  const subtitleSize = Math.round(width * 0.021);

  return (
    <AbsoluteFill style={{fontFamily: FONT, color: INK}}>
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          padding: `0 ${Math.round(width * 0.09)}px`,
          opacity,
          transform: `translateY(${(1 - clamp(enter)) * 26}px)`,
        }}
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: Math.round(height * 0.026),
            textAlign: "center",
          }}
        >
          <div
            style={{
              width: Math.round(width * 0.032),
              height: Math.max(2, Math.round(height * 0.0022)),
              borderRadius: 2,
              background: content.accent,
              transform: `scaleX(${clamp(enter)})`,
              transformOrigin: "center",
            }}
          />
          <div
            style={{
              ...shadow,
              fontSize: titleSize,
              lineHeight: 1.04,
              fontWeight: 550,
              letterSpacing: -titleSize * 0.022,
              whiteSpace: "pre-wrap",
            }}
          >
            {content.text}
          </div>
          {content.subtitle ? (
            <div
              style={{
                ...shadow,
                fontSize: subtitleSize,
                lineHeight: 1.35,
                color: MUTED,
                fontWeight: 450,
                letterSpacing: subtitleSize * 0.02,
                maxWidth: width * 0.68,
              }}
            >
              {content.subtitle}
            </div>
          ) : null}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
