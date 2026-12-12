# Writing prompts for H3 Studio

MiniMax H3 makes video and sound together from one prompt, and H3-Image / P-H3 make pictures. Both do much better
with a full, concrete description of what a camera and a microphone would capture than with a short request.
Write prompts in English (spoken lines stay in their original language), in plain sentences, with no hype words
("masterpiece", "8k", "best quality"), which make results worse.

## Video (`generate_video`)

Use this layout. The section headers are plain text on their own lines; the studio sends the prompt as written.

```
<Style line: kind of footage, look, lens, light. One or two sentences.>

Characters:
MARA (@Image1) — woman in her 30s, short black hair, green raincoat.
(Without a reference, describe the character the same way and leave out the tag.)

Scene:
<Place, time of day, weather, light direction. What is already happening at the first frame.>

CUT 1 — wide shot, slow push-in:
<Action in present tense: who moves where, what changes, what the camera does.> MARA says: "Bu tekne bizim son şansımız."

CUT 2 — close-up:
<…>

overall_soundscape: <Concrete sounds: ambience, room tone, materials, distance. e.g. steady rain on a tin roof,
diesel engine idling close by, gulls far off, water slapping the hull.>

non_diegetic_music: <A short description of score, or N/A.>
```

Rules that matter for H3:

- **Sound is half the result.** Always write `overall_soundscape` with specific sources, materials and distance.
  Vague sound gives a generic bed. `non_diegetic_music` is `N/A` unless the user wants music; then describe it
  (instruments, tempo, mood), e.g. "slow solo cello, sparse, melancholic".
- **Dialogue**: put each spoken line in double quotes after `NAME says:` and end it with a period inside the
  quotes. Keep it short: about 2.5 words per second of clip in total, spread over the cuts where the lines are
  spoken. Keep the user's language for the line. A monologue is fine: say whom the character talks to ("to
  himself", "to the camera"). If a character acts without speaking, say they do it silently; otherwise H3 may
  invent speech.
- **Cuts**: one to three `CUT` blocks for a 10 s clip, each with a shot size and camera move. One continuous shot
  needs no `CUT` header; write the action as one paragraph.
- **Motion from the first frame**: people and things are already moving when the clip starts; describe the motion,
  not a pose.
- **References**: mention each reference where it appears (`@Image1`, `@Video1`, `@Audio1`, numbered per kind in
  the order of the `references` array). Name what you take from it: "MARA (@Image1)", "the bottle from @Image2",
  "the voice of @Audio1". With `first_frame` there is no tag; describe how the picture starts to move.
- **Extending**: describe only what happens next and how it continues from the last frame.
- **Length**: 80–250 words is typical. Longer is fine for multi-cut clips; repetition is not.
- **On-screen text** rarely renders well in video; avoid it unless asked, then quote it exactly and keep it short.

Profiles: `quality` for normal finals, `max` when the user wants the best audio and ambience and can wait three
times longer, `fast` only for drafts (its audio has a constant low hum). `audio_quality: "high"` is worth it for
dialogue-heavy clips.

### Example

User: "sabah sisinde limandan çıkan bir balıkçı teknesi, martılar, motor sesi, 10 saniye"

```
Cinematic documentary footage, natural dawn light, light haze, 35mm lens with gentle handheld movement.

Scene:
A small wooden fishing boat with a blue hull leaves a stone harbour at dawn. Thin fog lies on calm grey water;
the sun is a pale disc low behind the fog. An old fisherman in a yellow oilskin stands at the tiller.

CUT 1 — wide shot from the pier, static:
The boat glides out between moored boats, leaving a soft V-shaped wake. Gulls circle above the mast.

CUT 2 — medium shot from the bow, slow push-in:
The fisherman narrows his eyes against the light and silently adjusts the tiller; spray beads on the rail.

overall_soundscape: Close, steady chug of a small diesel engine, water slapping against the wooden hull, gulls
calling overhead and far off, a rope creaking against a cleat, faint harbour bell in the distance.

non_diegetic_music: N/A
```

## Pictures (`generate_image`)

60–160 words, in this order:

1. The kind of picture (photo, film still, product shot, illustration …) and the framing.
2. The subject: who or what, appearance, outfit, pose, the exact facial expression as visible features.
3. The place and the light (direction, colour, time of day).
4. Style and lens details only where they matter (35mm grain, shallow depth of field …).

Text in the picture: only short strings, quoted exactly. Keep important hands large and visible.

Editing with references: inside the prompt the engine sees the references as `<Picture 1>`, `<Picture 2>` … in
the order of `references`; you can write `@Image1` … and the studio converts them. Picture 1 is the one edited.
Name what you take from each reference ("the red leather bag in @Image2"), say what changes, then what must stay
exactly the same (face, hair, body, pose, hands, background, light). Never add people or objects the user did not
ask for.

## Try-on (`tryon`)

The studio writes the edit prompt itself. Your part:

- `label`: a short English noun phrase per item, specific about colour, material and cut ("cropped cream wool
  cardigan", "black leather ankle boots").
- `note`: optional style note ("tucked in", "sleeves rolled to the elbow").
- `fit`: slim / regular / loose when the user says how it should sit.

## Film (`film_plan`)

The planner turns an idea into shots. Give it a good idea, not a prompt:

- Who (with references for characters, locations, products and their roles), where, what happens, how it ends.
- The tone and look in one sentence ("warm 70s film look, handheld").
- Dialogue in the language the user wants, or say there is none (`options.dialogue: false`).
- The length (`seconds`) and the format (`options.aspect`).

After planning, read the shots back to the user briefly before `film_start`: changing the idea is cheap, re-rendering
is not.
