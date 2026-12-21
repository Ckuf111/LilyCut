# Lily Cut

**Local music-video studio for ComfyUI + MiniMax H3.** Give it your characters, their instruments, a scene and a song — Lily Cut cuts the song into bar-aligned clips, picks a shot for every clip, writes the prompts, queues everything in ComfyUI, and stitches the final video back onto the original track, frame-accurately.

[English](README.md) · [Русский](README.ru.md)

Interface languages: English · Русский · Українська · Español · Deutsch · 日本語 · 中文 (picked from your browser, switchable in the header).

> **A small request.** Lily Cut is free (MIT). If you publish something made with it, please mention **Lily Cut** in the description or credits. It is not required — it just helps the project. Thank you 💜

## Made with Lily Cut

- 🎸 [A concert under the black sun — “You could be mine”](https://www.tiktok.com/@6th_gate_animation/video/7709631365553098006) — realistic live concert, full song
- ❄️ [6th_Gate_Mortificatio](https://www.tiktok.com/@6th_gate_animation/video/7699939908173057302) - psychological AMV

---

## What it does

- **Music analysis** — tempo, first downbeat, bars, loudness per bar; finds drops and breakdowns.
- **Band of up to 6 members** — every member has their own character reference and instrument (bass, guitars, keys, drums, or a vocalist with a handheld mic).
- **Shot planning** — 69 shot templates (single, group, event-driven, vocal, duets, close-ups). Each clip is 2–5 bars; cuts inside a clip land on beats, events land on bar lines. Every prompt is editable.
- **Soloists with lip-sync** — load a vocal stem (from Suno, UVR5 or the included ComfyUI workflow) and Lily Cut knows on which beats the voice is heard. The prompt tells H3 *who* sings and *when*; outside the vocals the mouth stays closed. Several soloists: lead / in turns / together, or per clip by hand. Optional auto-lyrics with Whisper.
- **Tagged lyrics** — paste Suno-style lyrics (`[Verse 1]`, `[Female]`, `[Male]`, a character name). Lines are timed with Whisper or roughly by the vocal stem, and every line goes to the right singer.
- **Story mode** — a storyboard per song section: who is in the frame, where, what happens. Write it yourself, copy the brief into any AI chat and paste the answer back, or use a local OpenAI-compatible LLM (KoboldCpp, LM Studio, Ollama).
- **Close-ups only** — a project mode with eyes, lips, hands and profile shots. Every member can also get a separate look (outfit, light) for one project.
- **Takes** — up to 6 takes per clip (all clips or only risky ones), a grid overview with playback on hover, double-exposure/insert of a second take.
- **Draft → final** — render the whole video as fast drafts, pick the takes you like, then finish only those with the same seed and motion (needs a two-pass workflow, an example is included).
- **Rendering queue** — survives power outages and restarts (resumes from the unfinished clip), optional Telegram/Discord notifications.
- **Stitching** — clips are placed on the song timeline by frames, with soft cuts, a fade-out and the original song in full (no lost audio between clips).
- **Finishing** — color presets or your own `.cube` LUT, grain, sharpening, vignette, letterbox, glitches on the beat, song lyrics on screen, head-locked camera.
- **Credits** — see [Video credits](#video-credits-and-the-invisible-watermark).

## Requirements

- **Python 3.8+** and **ffmpeg** in PATH (Windows, Linux, macOS).
- `pip install librosa soundfile` for the music analysis.
- **ComfyUI** with **MiniMax H3** (open weights) and a GPU that can run it. Lily Cut does not include any models.
- Custom nodes used by the example workflow:
  - **ComfyUI-H3-NativeAudioLock** — locks the song into the H3 audio latent, the core of the music sync. From [Shrek3OnVH5/MiniMax-H3-NativeAudio-MusicVideo-Workflow](https://github.com/Shrek3OnVH5/MiniMax-H3-NativeAudio-MusicVideo-Workflow) (copy `custom_nodes/ComfyUI-H3-NativeAudioLock` into `ComfyUI/custom_nodes`).
  - **Deno Custom Nodes** (by Deno2026, via ComfyUI Manager) — `(Deno) MiniMax H3 Multi Reference Image Loader` + `Reference to Video`. Optional: plain `LoadImage` nodes work too.
  - Only for the two-pass (draft → final) workflow: [Minimax H3 Latent Upscaler](https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler) and [MiniMax H3 Audio T8](https://github.com/T8mars/comfyui-minimax-h3-audio-T8) (VRAM savers and saving the draft latent).
  - For vocal stems inside ComfyUI: **audio-separation-nodes-comfyui** (christian-byrne).
- Optional: `pip install faster-whisper` (lyrics timing), a Python with OpenCV for the head-locked camera (found automatically if Lily Cut's or ComfyUI's Python has it; the YuNet face model in `models/` makes it more precise, see [models/README.md](models/README.md)).

## Quick start

1. Download this repository and run `run_lily_cut.bat` (Windows) or `./run_lily_cut.sh`. The UI opens at http://127.0.0.1:8765.
2. **ComfyUI:** open `workflows/H3_music_sync_API.json` (one pass), `workflows/H3_music_sync_2pass_draft_API.json` (two passes with a DRAFT switch) or your own H3 workflow, set your models, then **Workflow → Export (API)**. Disabled (bypassed) nodes are not exported.
3. **Settings:** path to the exported `workflow_api.json`, ComfyUI address. Click **Check ComfyUI and workflow** — it lists the nodes it found.
4. **Library:** characters (main reference image — ideally already holding the instrument), scenes, songs → **Analyze**.
5. **Project:** cast, scene, song → **Build plan** → tweak templates/prompts → **Save** → **▶ Start render**.

What Lily Cut fills in automatically: the prompt (node with “Prompt” in its title), images (Deno loader or LoadImage IDs), the song, trim start/duration, Duration, a fresh seed, the output file name. If a custom node was updated and got a new required parameter, Lily Cut fills in the node's own default value.

## Video credits and the invisible watermark

Settings → **Video credits**. Everything is transparent and can be switched off:

| | Default | What it is |
|---|---|---|
| Metadata | on | `Made with Lily Cut <version>. AI-generated video (MiniMax H3 via ComfyUI).` + optional author name, in the MP4 tags. Social networks strip it. |
| Credit card | off | Small text in the corner during the last seconds of the video. Survives re-uploads. Text is editable. |
| Invisible watermark | on, if installed | [Meta VideoSeal](https://github.com/facebookresearch/videoseal) (MIT) embeds 256 bits into the pixels: a fixed “Lily Cut” signature + the version. **No personal data, no user ID.** Designed to survive social-network re-compression. |

The watermark runs with the Python of your ComfyUI (it already has torch; nothing is installed into ComfyUI): download [`y_256b_img.jit`](https://dl.fbaipublicfiles.com/videoseal/y_256b_img.jit) into `models/`. Lily Cut finds the ComfyUI Python by itself or you can set the path. Anyone can check a video in Settings (🔍) or with `python lilycut_mark.py detect video.mp4`.

Why it exists: so AI-made videos stay recognizable as AI-made and the tool gets credited. The code is open — the watermark can be removed by anyone who wants to; it is a polite signature, not DRM.

## Data and privacy

- Everything runs locally. No telemetry, no accounts.
- Your library, projects, renders and **notification tokens** live in `studio_data/` (in plain text). Never share or commit this folder — it is in `.gitignore`.
- The server has no password: keep it on `127.0.0.1` (default). `--host 0.0.0.0` opens it to your network.

## Status

Used for real music videos (see [Made with Lily Cut](#made-with-lily-cut)); the code is also tested end-to-end on a mock ComfyUI. Templates are tested best with bass; other instruments (especially drums) are less reliable — use several takes. Lip-sync quality depends on the shot: close-ups work best.

## Translations

UI texts live in `locales/<lang>.json` (key = original Russian text, value = translation; `{0}` are placeholders). Fixes and new languages are welcome via pull requests.

## License

MIT — see [LICENSE](LICENSE). Third-party: Meta VideoSeal model (MIT, downloaded separately). MiniMax H3 weights and every custom node have their own licenses — follow them. Use only music, characters and likenesses you have the rights to, and label AI-generated content where platforms ask for it.
