import React from "react";
import {Player} from "@remotion/player";
import {Title} from "../../../graphics/src/Title";
import {LowerThird} from "../../../graphics/src/LowerThird";

type CompositionInput = {props: Record<string, string>};
type CompositionComponent = React.ComponentType<
  CompositionInput & {durationInFrames: number; fps: number; width: number; height: number}
>;

const COMPONENTS: Record<string, CompositionComponent> = {
  title: Title as unknown as CompositionComponent,
  "lower-third": LowerThird as unknown as CompositionComponent,
};

export function GraphicPreview({
  composition,
  props,
  fps,
  width,
  height,
  duration,
}: {
  composition: string;
  props: Record<string, string>;
  fps: number;
  width: number;
  height: number;
  duration: number;
}) {
  const Component = COMPONENTS[composition];
  if (!Component) {
    return <div className="graphic-empty">No live preview for this composition.</div>;
  }
  const frames = Math.max(1, Math.round(duration * fps));
  return (
    <div className="graphic-preview">
      <Player
        component={Component}
        inputProps={{props}}
        durationInFrames={frames}
        fps={fps}
        compositionWidth={width}
        compositionHeight={height}
        style={{width: "100%"}}
        autoPlay
        loop
        controls={false}
        clickToPlay={false}
        doubleClickToFullscreen={false}
        acknowledgeRemotionLicense
      />
    </div>
  );
}
