// One composition per story. Its length comes from the voice (words.json), so it always matches the narration.
import React from "react";
import { Composition } from "remotion";
import * as Barrel from "../stories/barrel/Short";
import * as Limes from "../stories/limes/Short";
export const FPS = 30;
const STORIES = [{ id: "barrel", m: Barrel }, { id: "limes", m: Limes }];
export const Root: React.FC = () => (
  <>
    {STORIES.map(({ id, m }) => (
      <Composition key={id} id={id} component={m.Short} durationInFrames={Math.ceil(m.DURATION * FPS)} fps={FPS}
        width={1080} height={1920} defaultProps={{ captions: true }} />
    ))}
  </>
);
