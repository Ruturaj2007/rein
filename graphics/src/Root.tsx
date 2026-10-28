import React from "react";
import {Composition} from "remotion";
import {LowerThird, LowerThirdProps} from "./LowerThird";
import {Title, TitleProps} from "./Title";

const metadata = {durationInFrames: 90, fps: 30, width: 1920, height: 1080};

const TitleComposition: React.FC<TitleProps> = (props) => <Title {...props} />;
const LowerThirdComposition: React.FC<LowerThirdProps> = (props) => (
  <LowerThird {...props} />
);

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="ReinTitle"
        component={TitleComposition}
        defaultProps={{
          ...metadata,
          props: {text: "A quiet title", subtitle: "", accent: "#e8c37a"},
        }}
        durationInFrames={metadata.durationInFrames}
        fps={metadata.fps}
        width={metadata.width}
        height={metadata.height}
        calculateMetadata={({props}) => ({
          durationInFrames: props.durationInFrames,
          fps: props.fps,
          width: props.width,
          height: props.height,
        })}
      />
      <Composition
        id="ReinLowerThird"
        component={LowerThirdComposition}
        defaultProps={{
          ...metadata,
          props: {
            name: "A name",
            role: "A role",
            accent: "#e8c37a",
            side: "left" as const,
          },
        }}
        durationInFrames={metadata.durationInFrames}
        fps={metadata.fps}
        width={metadata.width}
        height={metadata.height}
        calculateMetadata={({props}) => ({
          durationInFrames: props.durationInFrames,
          fps: props.fps,
          width: props.width,
          height: props.height,
        })}
      />
    </>
  );
};
