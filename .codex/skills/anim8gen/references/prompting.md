# Anim8gen Prompting

Use this template for each generated frame:

```text
<style> sprite frame of <subject>, <view> view, single centered full-body
subject, pose for frame <index> (<label>): <frame pose>. Compact readable
silhouette, consistent identity with the reference, full body inside the image,
isolated on a transparent background, no shadows, no ground, no text, no
watermark, no labels, no UI overlay, no extra subjects, no props unless
requested, no motion marks, no baked preview effects.
```

For a `chroma-key` package, replace "isolated on a transparent background, no
shadows, no ground" with "solid flat <key> chroma-key background, no shadows,
no gradients, no background objects", using the spec's
`segmentation.chromaKey`.

For animation packages, use references aggressively:

- If the user provides an existing image, sprite, contact sheet, or frame set,
  verify the paths and copy them into `.anim8gen/runs/<id>/reference/`.
- Use the strongest identity/style image as the canonical reference.
- If the user provides a frame set, use corresponding frames as pose references
  where possible.
- If no reference is provided, create or accept canonical frame 0 first.
- If two planned frames are intentionally identical, generate the pose once and
  reuse the accepted source for the repeated frame instead of prompting the
  image model again.

Declare the intended registration point before generation:

- Use bottom-center/feet anchors for grounded full-body characters and objects.
- Use body-center anchors for floating sprites, projectiles, pickups, spell
  effects, explosions, smoke, or objects that expand/rotate around the middle.
- Use head-center anchors for portraits, talking heads, blinks, or expressions.
- For in-place sprite loops, preserve transparent padding and keep the same
  floor/contact line across frames. Asymmetric paws, tails, robes, weapons, or
  spell effects should extend into padding rather than recentering the body.

Pass the canonical image to `imagegen2` with `--image` for every later frame.
Put it first when multiple references are used. For adjacent-frame continuity,
consider passing the previous accepted frame as an additional reference when
that does not over-constrain the requested pose.

Do not let reference consistency erase the action. Later-frame prompts should
say both "keep the same design" and "make the action unmistakable." If a
candidate merely shifts, scales, or wiggles without showing the requested pose
or effect, reject and retry with a larger visible beat.

For character sprites, include anatomy constraints when relevant: exactly the
expected number of legs, arms, paws, fins, wings, eyes, fingers, held weapons,
and facial features. Treat extra appendages or malformed anatomy as rejected
artifacts, even if the pose is otherwise readable.

## Walks and runs

Asked in words for "the other leg forward", the image model tends to draw the
same leg again, and the loop limps. Give it a drawn leg pose for each frame:

```bash
python3 "$(python3 <skill-dir>/scripts/skill_paths.py walk-guides)" \
  --out .anim8gen/runs/<id>/reference/legs --heading down-right --tilt 25
```

- `--heading` is the way the character walks on the screen: right, left, down
  (toward the viewer), up, or between two. `--tilt` is how far the camera
  looks down: 0 from the side, about 25 to 30 for isometric. `--gait run` for
  a run, `--frames 2` for only the two wide steps.
- It draws a mannequin for each frame and prints a `prompt` for each. Use that
  sentence unchanged in the frame's prompt, after the identity lock, and pass
  the canonical reference as the first `--image` and the guide as the last.
  Leave out other pose references: the model copies their legs.
- Use its frame order and labels: left-ahead, right-passing, right-ahead,
  left-passing.
- It's for two-legged characters.

Name identity locks explicitly in each later-frame prompt:

```text
Keep exactly the same character design as the reference: same hair color, face,
helmet/hat state, clothing colors, weapon shape, held hand, proportions, and
pixel-art rendering. Change only the pose for this frame.
```

Keep each retry targeted. Preserve the accepted identity, style, camera, and
background instructions, then name the one failure that caused the retry.

Retry prompts should name the specific failure:

```text
Retry frame 002. Keep the same cat identity and side view as the reference, but
make the paw visibly raised and touching the mouth. Keep the magenta background
flat and remove all labels or motion marks.
```
