# Anim8gen Review Checklist

Record a review note before accepting each frame candidate.

Required fields for `review/frame-reviews.json`:

- Frame index and label.
- Candidate path and retry number.
- Pose verdict.
- Identity verdict.
- Camera verdict.
- Hygiene verdict.
- Background and segmentation verdict.
- Decision: accepted, accepted-with-warning, rejected-pose,
  rejected-identity, rejected-background, or rejected-artifact.
- Retry reason or warning notes.

Also mirror the decision into the matching `candidates.jsonl` record as
`reviewStatus`, with a concise `reviewNotes` string. Keep raw generation
metadata such as request ids, refusals, and byte counts separate from review
status.

Reject frames with wrong pose, wrong identity, view drift, extra subjects, text,
watermarks, labels, complex backgrounds, baked effects, or crop/scale problems
that cannot be fixed with alignment metadata.

## Walks and runs

Each frame can look right alone while the loop limps, both steps leading with
the same leg.

- Put the two wide steps side by side, enlarged from the hips down, with their
  leg guides. Trace each front leg up to its hip: it must be the other hip in
  the second one.
- In an angled view one wide step shows a clear gap between the thighs, and
  the other shows the legs crossing. Two gaps, or two crossings, is a fault.
- The same for the two in-between frames: the leg that stands in one swings in
  the other.
- Reject a wrong leg as `rejected-pose` and generate it again with the guide.
  A long coat or robe can hide the legs; then say so in the notes.

## Tone

Frames made one at a time often come out a little lighter, darker, or warmer
than the first. Each looks fine alone, and the loop flickers.

- Look at each candidate beside the reference: same brightness, same colours.
- After alignment, read the tone lines `validate-sprites` prints: each frame's
  brightness and tint, in levels (0 to 255) from the first frame. Over 4
  levels of brightness can show as a flicker.
- Watch the preview play at its own speed (it starts at it). Stepping through
  frames, or the contact sheet, hides flicker.
- For a flagged frame: regenerate it, or offer to match its colours to the
  first frame ("Matching tone" in SKILL.md). Never match without being asked.
- Look at a matched frame beside its raw one: a face, coat, or light that
  changed colour means that frame shouldn't be matched. The tone lines can't
  tell: they read near 0 after any match.
- A frame meant to flash (a muzzle, a glow, an explosion): say so in the
  spec with a motion phase that ignores the tone warnings.
- Record what you did in that frame's notes.

Use alignment anchors or preview-only offsets only for playback polish. They do
not turn a wrong pose into an accepted source frame.
