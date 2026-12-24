# Changelog

## 5.2.4 (2026-12-24)

### Fixed

- Editing the lyrics no longer resets the line timing. Before this, any change to the text silently removed it, and the on-screen lyrics disappeared from the next stitch. Your manual timing fixes now stay with their lines, even if you add or remove lines around them.
- If the timing is lost anyway (for example, you paste completely different lyrics), Lily Cut now tells you to time them again.
- On-screen lyric lines no longer stay up long after they have been sung. The time on screen now depends on the length of the line.

## 5.2.3 (2026-12-22)

### Fixed

- Pressing the start button twice could launch two render queues at once. Every clip was then rendered twice, and both takes got the same number. Now only one queue can start. If you already have such takes, Lily Cut separates them at startup, makes a copy of the database first and downloads the overwritten files again from ComfyUI.
- Story clips where nobody sings no longer get the audio with boosted vocals, which could make the lips move. They now get the regular song mix.
- The plan now shows who sings in story moments marked with `[lips]`.

## 5.2.2 (2026-12-21)

First public update since 5.0. It also includes everything from the local versions 5.1, 5.2 and 5.2.1.

### New

- **Tagged lyrics.** Paste Suno-style lyrics with `[Verse 1]`, `[Female]`, `[Male]`, `[Both]` or a character name. Lines are timed with Whisper (optional) or roughly by the vocal stem, any line can be corrected by hand, and each singer gets their own seconds and words in the prompt. Two new duet shot templates.
- **Story mode.** A storyboard per song section: performance or story, who is in the frame, location, camera, action. Write it yourself, copy the brief to any AI chat and paste the JSON answer back, or generate it with a local OpenAI-compatible LLM (KoboldCpp, LM Studio, Ollama).
- **Draft → final.** With a two-pass workflow, render everything as fast drafts, pick the good takes and finish only those with the same seed. With the T8 nodes installed the draft motion is saved and reused, so only the upscale and details are computed.
- **Close-ups only.** A project mode with 11 new templates: eyes, lips, hands, profile, head-locked camera and more.
- **Project looks.** A separate outfit image and description per member for one project; the face still comes from the character card.
- **Voice without a microphone.** A new "instrument" for singers who should have their hands free.
- **Takes overview.** A grid of all takes with playback on hover; up to 6 takes per clip.
- **Finishing.** Color presets or your own `.cube` LUT, grain, sharpening, vignette, 2.39:1 letterbox, fade-in, with a before/after preview.
- **Glitches on the beat.** On bars, half bars, accents, section changes or your own timestamps.
- **Lyrics on screen.** Lines appear while they are sung (needs timed lyrics).
- **Head-locked camera.** Stabilizes a clip on the face while stitching (needs a Python with OpenCV).
- **New example workflow:** `workflows/H3_music_sync_2pass_draft_API.json`.

### Fixed

- Rendering no longer stops with "Required input is missing" after a custom node update. This happened with the Minimax H3 Latent Upscaler, which got `enable_temporal_chunking` and `force_unload`. Lily Cut now asks ComfyUI what each node expects and fills in new parameters with the node's own defaults.
- Several clips inside one story section no longer repeat the same action: separate the moments with ` | `, and start a moment with `[lips]` or another camera tag to choose its shot.
- Stitching right after a render can no longer collide with the automatic stitch.
- The plan header always said "4 bars per clip", whatever the real clip length was.

## 5.0 (2026-11-27)

First public version.
