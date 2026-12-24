#!/usr/bin/env python3
"""
Lily Cut — local browser UI for building music videos with ComfyUI + MiniMax H3.
Run:  python lily_cut.py   ->  opens http://127.0.0.1:8765
Standard library only; music analysis needs  pip install librosa soundfile  (and ffmpeg in PATH).
UI languages: locales/*.json (the source language of the keys is Russian).
"""
import argparse, base64, copy, datetime, difflib, json, math, os, random, re, shutil, subprocess, sys, tempfile, threading, time, traceback, urllib.error, urllib.request, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

LILYCUT_VERSION = "5.2.4"
LILYCUT_URL = "https://github.com/Ckuf111/LilyCut"   # попадает в метаданные роликов
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "studio_data")
FILES = os.path.join(DATA, "files")
DBPATH = os.path.join(DATA, "db.json")
LOCK = threading.RLock()

# ----------------------------------------------------------------------------- языки: ключ = русский текст, переводы в locales/<lang>.json
LOCALES = os.path.join(HERE, "locales"); _I18N = {}
LANGS = {"en": "English", "ru": "Русский", "uk": "Українська", "es": "Español", "de": "Deutsch", "ja": "日本語", "zh": "中文"}
def _loc(lang):
    if lang not in _I18N:
        try: _I18N[lang] = json.load(open(os.path.join(LOCALES, lang + ".json"), encoding="utf-8"))
        except Exception: _I18N[lang] = {}
    return _I18N[lang]
def ui_lang():
    try: return DB["settings"].get("ui_lang") or "en"
    except Exception: return "en"
def tx(key, *a):
    """Перевод сообщения на язык интерфейса. Русский — исходный язык (ключ), остальные из locales/*.json, запасной — английский."""
    lang = ui_lang(); s = key if lang == "ru" else (_loc(lang).get(key) or _loc("en").get(key) or key)
    try: return s.format(*a) if a else s
    except (IndexError, KeyError, ValueError): return key.format(*a) if a else key
class Fatal(RuntimeError):
    """Ошибка, после которой нет смысла повторять попытку (остановка, неверный workflow)."""

# ----------------------------------------------------------------------------- данные по умолчанию
INSTRUMENTS = [
 {"id":"bass","name":"Бас-гитара (проверено)","desc":"a worn four-string electric bass guitar (angular body, pearl pickguard, two black pickups)","plays":"plays the bass","hold":"the bass","lookdown":"the fretboard",
  "rh_close":"close-up of {P} right hand over the pickups: index and middle fingers alternately pluck the strings in time with <Audio 1>; the hand never leaves the body of the bass",
  "lh_close":"close-up of {P} left hand on the neck: fingertips press the strings on the frets and slide slowly to a new position when the bassline changes; the left hand never plucks",
  "technique":"Playing technique (always): {C} is right-handed. Right hand stays over the body of the bass above the pickups; the index and middle fingers alternately pluck the strings with small economical movements; the right hand never moves up to the neck. Left hand stays on the neck; fingertips press the strings on the frets and shift position slowly, only when the bassline changes; the left hand never plucks. Exactly one hand frets and one hand plucks.",
  "negatives":"no slapping, no tapping","tested":True},
 {"id":"acoustic","name":"Акустическая гитара (проверялась ранним промптом)","desc":"an acoustic guitar","plays":"plays the acoustic guitar","hold":"the guitar","lookdown":"the fretboard",
  "rh_close":"close-up of {P} right hand over the strings near the sound hole: the fingers pluck the strings one by one in time with <Audio 1>; the hand never moves up to the neck",
  "lh_close":"close-up of {P} left hand on the neck: fingertips press the strings on the frets and change chord shapes in time with the harmony; the left hand never plucks",
  "technique":"Playing technique (always): {C} is right-handed. The right hand stays over the strings near the sound hole and plucks them one by one in time with the music; it never moves up to the neck. The left hand stays on the neck, fingertips pressing the strings on the frets and changing chord shapes when the harmony changes; it never plucks. Exactly one hand frets and one hand plucks.",
  "negatives":"no tapping","tested":True},
 {"id":"electric","name":"Электрогитара (не проверено)","desc":"an electric guitar","plays":"plays the electric guitar","hold":"the guitar","lookdown":"the fretboard",
  "rh_close":"close-up of {P} right hand over the strings near the bridge: the fingers pluck and strum the strings in time with <Audio 1>; the hand never moves up to the neck",
  "lh_close":"close-up of {P} left hand on the neck: fingertips press the strings on the frets and change chord shapes in time with the harmony; the left hand never strums",
  "technique":"Playing technique (always): {C} is right-handed. The right hand stays over the strings near the bridge, plucking and strumming in time with the music; it never moves up to the neck. The left hand stays on the neck, fingertips pressing the strings on the frets; it never strums. Exactly one hand frets and one hand plucks.",
  "negatives":"no tapping, no two-handed tapping","tested":False},
 {"id":"keys","name":"Синтезатор / клавиши (не проверено)","desc":"a synthesizer keyboard on a stand","plays":"plays the synthesizer","hold":"the synthesizer","lookdown":"the keys",
  "rh_close":"close-up of {P} right hand on the keys: the fingers press the keys in time with <Audio 1> with small economical movements; the hand stays on the keyboard",
  "lh_close":"close-up of {P} left hand on the keys: the fingers press chords and low notes in time with <Audio 1>; the hand stays on the keyboard",
  "technique":"Playing technique (always): both of {C}'s hands stay on the keyboard; the right hand plays the melody with single fingers, the left hand plays chords, pressing the keys in time with the music. Exactly two hands with five fingers each.",
  "negatives":"no extra keys","tested":False},
 {"id":"drums","name":"Ударные (не проверено, сложно)","desc":"a drum kit","plays":"plays the drum kit","hold":"the drum kit","lookdown":"the snare drum",
  "rh_close":"close-up of {P} right hand with a drumstick hitting the hi-hat in time with <Audio 1>",
  "lh_close":"close-up of {P} left hand with a drumstick hitting the snare in time with <Audio 1>",
  "technique":"Playing technique (always): {C} sits behind the drum kit holding exactly two drumsticks, one in each hand; the right hand plays the hi-hat and cymbals, the left hand plays the snare, the right foot plays the bass drum pedal; every strike lands on the beats of the music.",
  "negatives":"no extra drumsticks, no extra arms","tested":False},
 {"id":"vocal","name":"Вокал: микрофон в руке (солист без инструмента)","desc":"a black handheld microphone","plays":"holds the handheld microphone and moves with the music","hold":"the microphone","lookdown":"the floor",
  "rh_close":"close-up of {P} right hand gripping the handheld microphone just below {P} chin, the fingers tightening on the strong beats of <Audio 1>",
  "lh_close":"close-up of {P} free left hand moving expressively through the air in time with <Audio 1>",
  "technique":"Microphone handling (always): {C} holds exactly one handheld microphone in the right hand, a few centimetres below the mouth, and never lets go of it; the left hand is free and gestures with the music.",
  "negatives":"no second microphone, no floating microphone","tested":False,"vocal":True},
 {"id":"voice","name":"Голос без микрофона (только пение, руки свободны)","desc":"no microphone and no instrument","plays":"moves with the music","hold":"nothing in {P} hands","lookdown":"the floor",
  "rh_close":"close-up of {P} right hand moving slowly through the air in time with <Audio 1>, the fingers spreading and closing",
  "lh_close":"close-up of {P} left hand moving slowly through the air in time with <Audio 1>, the fingers spreading and closing",
  "technique":"Hands (always): {C} holds nothing: no microphone and no instrument; both hands are free and move expressively with the music.",
  "negatives":"no microphone, no instrument","tested":False,"vocal":True,"nomic":True},
]
VOCAL_MIC_STAND = "a microphone on a stand in front of {O}"
CHARACTERS = [{"id":"nova","name":"Nova","pron":"she","footwear":"sneakers",
  "desc":"a 2D anime girl with short silver hair, bright violet eyes and a small star-shaped hair clip, wearing an oversized black hoodie with neon pink trim and black cargo pants",
  "feat_close":"the star-shaped hair clip and her short silver hair: loose strands lift lightly on the beats",
  "feat_flow":"the hood strings and the hem of her oversized hoodie swaying in time with the music","img_main":"","img_face":"","default_instr":"bass"}]
SCENES = [{"id":"street","name":"Ночная улица в тумане","noun":"the street",
  "desc":"an empty wet night city street with fog, brick buildings and pink and green neon signs",
  "ambient":"fog drifts slowly across the wet asphalt, the pink and green neon signs flicker softly","ground":"the wet asphalt","img":""}]
DEFAULT_SETTINGS = {"hosts":["http://127.0.0.1:8000","http://127.0.0.1:8188"],"workflow_api":"","image_node_ids":[],"prompt_title":"Prompt",
  "clip_seconds":10.125,"style":"2D cel-shaded anime, thick ink outlines, matte surfaces, no photorealism","comfy_input_dir":"","prefix":"studio/{project}/clip_{n:02d}",
  "max_attempts":3,"poll_seconds":5,"lost_polls":6,"auto_resume":True,"audio_node_id":"","trim_node_id":"","multi_image_node_id":"","auto_stitch":True,"fade_out":1.5,"crf":14,"preset":"medium","ffmpeg_path":"",
  "vocal_db":-24,"vocal_beat_fill":0.3,"demucs_model":"htdemucs","whisper_model":"medium","whisper_language":"","overlay_opacity":0.6,"overlay_fade":0.3,"transition_frames":4,
  "credit_meta":True,"credit_author":"","credit_card":False,"credit_text":"Made with Lily Cut · AI video: MiniMax H3","credit_seconds":4,
  "mark_enabled":True,"mark_python":"","mark_model":"","cv_python":"","headlock_rot":0.8,"headlock_zmax":1.5,"latent_tap_node_id":"","llm_url":"","llm_model":"","llm_key":"",
  "telegram_token":"","telegram_chat_id":"","telegram_api":"https://api.telegram.org","discord_webhook":"","notify_clip":False,"notify_photo":True,"notify_done":True,"notify_error":True,"notify_resume":True,"notify_stall":True}

# ----------------------------------------------------------------------------- шаблоны сцен
# id, title, energy, event, mode, risk, start, end, requires, body.  Токены: см. compose()
T = lambda **k: k
TEMPLATES = [
 T(id="push",title="Push-in groove (один план)",energy=["low","med"],event=None,mode="hands",risk="medium",start="medium",end="medium-close",requires=[],
   body="[Shot 1, 0-{end}s] One continuous medium shot, waist up, slightly low angle. {C} stands in the middle of {LOCN} and {PLAYS} in a steady groove. The camera pushes in very slowly. For most of the shot {P} head is lowered, brows slightly furrowed, jaw set, eyes looking down at {LOOKDOWN}, body swaying gently with the beat. In the final moments {P} eyes lift and lock onto the camera lens with a faint closed-lip smirk."),
 T(id="hero",title="Hero stance (широкий, снизу)",energy=["high","med"],event=None,mode="hands",risk="low",start="wide",end="wide",requires=[],
   body="[Shot 1, 0-{end}s] Static low-angle wide shot, full body from head to feet. {C} stands in the centre of {LOCN} with {HOLD}, the scene receding behind {O}. {Pc} right {FOOT} taps {GROUND} on the beats, {FLOW}, {P} hair moves in the wind. {Sc} {PLAYS} in a steady groove with small hand motions and looks straight at the camera with a confident closed-lip smirk, head nodding with the beat."),
 T(id="arc",title="Slow arc (дуга вокруг)",energy=["med","high"],event=None,mode="hands",risk="medium",start="medium",end="medium",requires=[],
   body="[Shot 1, 0-{end}s] One continuous medium shot, waist up. The camera makes a slow arc of about 25 degrees around {C}, from {P} side toward the front, while {S} {PLAYS} in a steady groove. {Pc} eyes follow the camera, a sly closed-lip smirk, head nodding with the beat. {LOCN} stays behind {O} with the same details."),
 T(id="pullback",title="Pull-back reveal (от руки к фулл-боди)",energy=["low"],event=None,mode="hands",risk="medium",start="close hand",end="wide",requires=[],
   body="[Shot 1, 0-{end}s] The shot opens in a {RH_CLOSE}. The camera slowly pulls back and up, revealing {HOLD}, then {C} at waist level, then {P} full figure in the wide scene. By the end {S} looks up and meets the camera with a faint closed-lip smirk."),
 T(id="face",title="Лицо крупно, взгляд меняется (руки вне кадра)",energy=["low","med"],event=None,mode="face",risk="safe",start="close face",end="close face",requires=[],
   body="[Shot 1, 0-{end}s] One continuous close-up on {C}'s face, framed from forehead to chin{FACEREF}. {Pc} head bobs slowly with the beat, hair strands move, the light of the scene glints in {P} eyes. At first {P} eyes look down and to the side as if at {LOOKDOWN}, brows slightly furrowed; then {P} eyes rise and lock onto the camera and one corner of {P} mouth lifts in a sly closed-lip smirk. {Pc} hands are out of frame."),
 T(id="ears",title="Детали персонажа (уши/хвост) -> общий",energy=["low"],event=None,mode="hands",risk="safe",start="close detail",end="wide",requires=["feat_close","feat_flow"],
   body="[Shot 1, 0-{end}s] The shot opens in a close-up on {C}'s {FEAT_CLOSE}. The camera slowly pulls back and down to reveal {FEAT_FLOW}, then {P} full body standing in {LOCN} with {HOLD}. The shot ends on a wide view of {O}."),
 T(id="street",title="Сцена без персонажа (вставка)",energy=["low"],event=None,mode="env",risk="safe",start="scene",end="scene",requires=[],
   body="[Shot 1, 0-{end}s] An empty shot of {LOCN} with no people. The camera glides slowly forward through it. {AMBIENT} in time with the beats of <Audio 1>. Nothing else moves."),
 T(id="m1",title="Лицо -> правая рука -> общий",energy=["med","high"],event=None,mode="hands",risk="medium",start="close face",end="wide",requires=[],
   body="[Shot 1, 0-{b1}s] Close-up of {C}'s face, head lowered, brows slightly furrowed, jaw set, eyes looking down at {LOOKDOWN}. [Shot 2, {b1}-{b2}s] Hard cut to a {RH_CLOSE}. [Shot 3, {b2}-{end}s] Hard cut to a wide full-body shot in {LOCN}: {S} looks straight at the camera with a sly closed-lip smirk and nods with the beat."),
 T(id="m2",title="Средний -> левая рука -> усмешка",energy=["low","med"],event=None,mode="hands",risk="medium",start="medium",end="medium-close",requires=[],
   body="[Shot 1, 0-{b2}s] Medium shot, {S} {PLAYS} in a steady groove, eyes down at {LOOKDOWN}. [Shot 2, {b2}-{b3}s] Hard cut to a {LH_CLOSE}. [Shot 3, {b3}-{end}s] Hard cut to a medium close-up: {S} lifts {P} head, {P} eyes lock onto the camera, a slow sly closed-lip smirk."),
 T(id="m3",title="Ноги -> подъём камеры -> средний",energy=["med","high"],event=None,mode="hands",risk="low",start="ground",end="medium-close",requires=[],
   body="[Shot 1, 0-{b1}s] Ground-level shot of {P} dark {FOOTS} on {GROUND}, the light of the scene reflected, the right {FOOT} taps on the beats. [Shot 2, {b1}-{b3}s] The camera tilts up along {P} legs and {HOLD} to a medium shot as {S} {PLAYS} in a steady groove, head nodding hard. [Shot 3, {b3}-{end}s] Slow push in to a medium close-up: eyes down at {LOOKDOWN}, then lifting to the camera in the last second with a smirk."),
 T(id="m4",title="Профиль -> лицо в камеру -> общий снизу",energy=["med","high"],event=None,mode="hands",risk="medium",start="profile",end="wide low",requires=[],
   body="[Shot 1, 0-{b2}s] Medium close-up in profile: {S} bends toward {LOOKDOWN}, hair falls forward, eyes down, focused. [Shot 2, {b2}-{b3}s] Hard cut to a front close-up: {S} raises {P} head, eyes lock onto the camera, a wide sly closed-lip smirk, eyes glinting. [Shot 3, {b3}-{end}s] Hard cut to a wide low-angle shot of {P} full figure in {LOCN}, {FLOW}, head nodding with the beat."),
 T(id="m5",title="Сцена -> играет -> лицо",energy=["low","med"],event=None,mode="hands",risk="low",start="scene",end="close face",requires=[],
   body="[Shot 1, 0-{b1}s] An empty shot of {LOCN}: {AMBIENT} in time with the beats of <Audio 1>, no people. [Shot 2, {b1}-{b3}s] Hard cut to a medium shot of {C} up on {LOCN}, {PLAYS} in a steady groove, eyes down. [Shot 3, {b3}-{end}s] Hard cut to a close-up of {P} face, eyes lifting to the camera with a sly closed-lip smirk."),
 T(id="m7",title="Игра взглядом (фокус -> глаза закрыты -> оскал)",energy=["med","high"],event=None,mode="hands",risk="medium",start="medium-close",end="close face",requires=[],
   body="[Shot 1, 0-{b1}s] Medium close-up, eyes down at {LOOKDOWN}, brows furrowed, focused. [Shot 2, {b1}-{b2}s] Close-up of {P} face: eyelids slowly close, {S} feels the groove, a slow head bob. [Shot 3, {b2}-{end}s] {Pc} eyes snap open and lock onto the camera, a wide predatory grin with teeth showing, lips not forming words; the camera pushes in slowly."),
 T(id="m8",title="Кульминация (4 быстрых плана)",energy=["high"],event=None,mode="hands",risk="medium",start="medium-close",end="close face",requires=[],
   body="[Shot 1, 0-{b1}s] Fast push in to a medium close-up: head and shoulders move hard with the beat, hair whipping, fierce eyes on the camera. [Shot 2, {b1}-{b2}s] Hard cut to a low-angle wide shot: hair whips with the beat, {FOOTS} planted on {GROUND}. [Shot 3, {b2}-{b3}s] Hard cut to a medium shot from the side: {S} bangs {P} head on every beat while playing. [Shot 4, {b3}-{end}s] Hard cut to a close-up of {P} face, a wide predatory grin, eyes locked on the camera, lips not forming words."),
 T(id="m9",title="Финал (затухание, отъезд)",energy=["low"],event=None,mode="hands",risk="medium",start="medium",end="wide",requires=[],
   body="[Shot 1, 0-{b2}s] Medium shot: {S} plays softer with slow swaying, the camera slowly pulls back. [Shot 2, {b2}-{end}s] Wide shot of {P} full figure in {LOCN}: {P} playing slows, {S} keeps {HOLD} in place and looks at the camera with a quiet smile, the light fades and the scene grows still."),
 T(id="i1",title="Сцена -> лицо (вступление)",energy=["low"],event=None,mode="face",risk="safe",start="scene",end="close face",requires=[],
   body="[Shot 1, 0-{b2}s] Static wide shot of {LOCN}: {AMBIENT} in time with the beats of <Audio 1>, nobody in frame. [Shot 2, {b2}-{end}s] On the downbeat, hard cut to a close-up of {C}'s face{FACEREF}: head slightly lowered, eyes first looking down, then lifting to the camera, a slow sly closed-lip smirk, eyes glinting, a subtle head nod to the beat. {Pc} hands are out of frame."),
 T(id="e_drop_face",title="[событие: дроп на такте 2] напряжение (лицо) -> удар",energy=["med","high"],event="drop@1",mode="hands",risk="medium",start="close face",end="wide",requires=[],
   body="[Shot 1, 0-{b1}s] Tension: close-up of {C}'s face, head lowered, eyes closed, jaw set, barely moving, the camera creeps in slowly; {S} plays very softly. [Shot 2, {b1}-{end}s] On the downbeat at {b1} seconds, hard cut to a wide low-angle shot: {P} eyes snap open and lock onto the camera, a wide grin, {S} plays hard, head and shoulders moving with the beat, hair whipping, {FOOTS} planted on {GROUND}; the camera makes a slow arc around {O}."),
 T(id="e_drop_hand",title="[событие: дроп на такте 2] напряжение (рука) -> удар",energy=["med","high"],event="drop@1",mode="hands",risk="medium",start="close hand",end="medium",requires=[],
   body="[Shot 1, 0-{b1}s] Tension: {RH_CLOSE}, playing slowly and softly. [Shot 2, {b1}-{end}s] On the downbeat at {b1} seconds, hard cut to a low-angle medium shot: {C} looks straight at the camera with a wide grin, {S} plays hard, head nodding hard with the beat, hair whipping."),
 T(id="e_out",title="[событие: спад на такте 2] энергия -> спокойно",energy=["low","med"],event="out@1",mode="hands",risk="medium",start="medium",end="medium-close",requires=[],
   body="[Shot 1, 0-{b1}s] Medium shot: {S} plays hard, head and shoulders moving with the beat. [Shot 2, {b1}-{end}s] As the music drops back at {b1} seconds, hard cut to a medium close-up: the movement calms, {S} plays in a relaxed groove with small hand motions, eyes down at {LOOKDOWN}, then lifting slowly to the camera with a faint closed-lip smirk; the camera pushes in slowly."),
 T(id="e_out_dark",title="[событие: спад на такте 2] обрыв в тёмный фрагмент",energy=["low","med"],event="out@1",mode="hands",risk="medium",start="medium",end="medium",requires=[],
   body="[Shot 1, 0-{b1}s] Medium shot: {S} plays hard, head nodding with the beat. [Shot 2, {b1}-{b3}s] As the sound drops into a dark, muffled passage, hard cut to a close-up of {C}'s hair and face in profile: hair drifts, the light dims, the scene grows still. [Shot 3, {b3}-{end}s] The camera slowly pulls back to a medium shot: {S} plays very quietly with small slow movements, eyes down at {LOOKDOWN}."),
 T(id="e_out_late",title="[событие: спад на такте 4] энергия -> обрыв",energy=["med","high"],event="out@3",mode="hands",risk="medium",start="medium",end="close face",requires=[],
   body="[Shot 1, 0-{b3}s] Medium shot with a slow arc around {O}: {S} plays hard, head banging with the beat, hair whipping, eyes on the camera. [Shot 2, {b3}-{end}s] As the music drops out at {b3} seconds, hard cut to a close-up of {P} face: the movement stops, {S} lowers {P} head, eyes half-closed, a slow breath, the light dims."),
 T(id="e_dip",title="[вручную] провал и возврат",energy=["med","high"],event="manual",mode="hands",risk="medium",start="wide",end="medium",requires=[],
   body="[Shot 1, 0-{b1}s] Wide low-angle shot, {S} plays hard, hair whipping. [Shot 2, {b1}-{b3}s] As the music dips, hard cut to a close-up of {P} face: movement slows, eyes down at {LOOKDOWN}, then eyes closed, a slow breath, the hands barely moving. [Shot 3, {b3}-{end}s] On the downbeat at {b3} seconds, hard cut to a medium shot: {P} eyes snap open and lock onto the camera, a wide grin, {S} plays hard again, head banging."),
 T(id="e_rise",title="[вручную] нарастание (ризер)",energy=["low","med"],event="manual",mode="hands",risk="medium",start="dark medium",end="medium-close",requires=[],
   body="[Shot 1, 0-{b1}s] Dark medium shot, {S} plays quietly, eyes down, almost still. [Shot 2, {b1}-{end}s] As the music rises, the camera pushes in slowly and keeps accelerating; {P} movement grows with every bar: head nods, shoulders sway, hair starts to move, the lights flicker faster, {P} eyes lift to the camera with a growing smirk; by {b3} seconds {S} plays at full energy in a medium close-up."),
]

# ---- групповые шаблоны (2+ участника). Токены: {ALL}, {ALL_PLAY}, {N}, {C1}..{C6}, {PLAYS1}.., {LOOKDOWN1}.., {F_C} (участник в фокусе), {OTHERS}
G = lambda **k: dict(members=(2, 6), group_ok=True, requires=[], **k)
GROUP_TEMPLATES = [
 G(id="g_band_wide",title="Группа: общий план, все играют",energy=["med","high"],event=None,mode="hands",risk="HIGH",start="wide",end="wide",
   body="[Shot 1, 0-{end}s] Wide low-angle shot of the whole band on {LOCN}, all {N} members in frame side by side, each playing only their own instrument: {ALL_PLAY}. Their heads nod together on the beats of <Audio 1>, hair and clothes move in the wind. The camera pushes in very slowly. Nobody leaves their place and nobody swaps instruments."),
 G(id="g_band_pan",title="Группа: панорама слева направо по всем",energy=["low","med"],event=None,mode="hands",risk="HIGH",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] One continuous medium shot: the camera slowly pans across the band from left to right, passing each member in turn: {ALL_PLAY}. Every member keeps their own identity and instrument and nods with the beat while playing in a steady groove."),
 G(id="g_sync_nod",title="Группа: средний план, кивают в унисон",energy=["low","med"],event=None,mode="hands",risk="medium",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] Medium group shot of {ALL} playing together, the camera pushes in slowly. Each plays only their own instrument ({ALL_PLAY}). All heads nod in sync on every beat of <Audio 1>; in the second half they glance at each other with faint smirks and look back at the camera."),
 G(id="g_spot",title="Группа: общий -> соло участника в фокусе",energy=["med","high"],event=None,mode="hands",risk="medium",start="wide",end="medium-close",
   body="[Shot 1, 0-{b2}s] Wide shot of the band playing together: {ALL_PLAY}. [Shot 2, {b2}-{end}s] The camera pushes in on {F_C} as {F_S} steps slightly forward for a solo: {F_S} {F_PLAYS} with bigger movements and looks at the camera with a confident closed-lip smirk, while {OTHERS} keep playing softly behind, slightly out of focus."),
 G(id="g_lookat",title="Группа: участник смотрит на остальных -> они кивают в ответ",energy=["low","med"],event=None,mode="hands",risk="medium",start="medium",end="medium",
   body="[Shot 1, 0-{b2}s] Medium shot of {F_C} playing, eyes down at {F_LOOKDOWN}. [Shot 2, {b2}-{b3}s] {F_C} lifts {F_P} head and glances to the side with a knowing smirk. [Shot 3, {b3}-{end}s] Hard cut to a medium shot of {OTHERS} playing their own instruments, looking back toward {F_C} and nodding with the beat."),
 dict(members=(2, 2),group_ok=True,requires=[],id="g_duo_eye",title="Дуэт: переглядываются на доле",energy=["low","med","high"],event=None,mode="hands",risk="medium",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] One continuous medium two-shot: {C1} and {C2} stand close together, {C1} {PLAYS1} and {C2} {PLAYS2}, in sync. Halfway through they turn their heads toward each other and share a sly closed-lip smirk on a downbeat, then turn back to the camera, both nodding with the beat. Their hands stay on their own instruments."),
 dict(members=(2, 2),group_ok=True,requires=[],id="g_duo_back",title="Дуэт: спина к спине",energy=["med","high"],event=None,mode="hands",risk="HIGH",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] Medium shot: {C1} and {C2} stand back to back, both turned slightly toward the camera, {C1} {PLAYS1} and {C2} {PLAYS2}. They lean lightly against each other's shoulders on the beats of <Audio 1> and look at the camera with confident smirks. Their hands stay on their own instruments."),
 dict(members=(2, 2),group_ok=True,requires=[],id="g_cycle2",title="Дуэт: крупные планы по тактам -> вместе",energy=["med","high"],event=None,mode="hands",risk="medium",start="medium-close",end="wide",
   body="[Shot 1, 0-{b1}s] Medium close-up of {C1}: {C1} {PLAYS1}, eyes down at {LOOKDOWN1}. [Shot 2, {b1}-{b2}s] Hard cut to a medium close-up of {C2}: {C2} {PLAYS2}, eyes down at {LOOKDOWN2}. [Shot 3, {b2}-{b3}s] Hard cut to a two-shot: {C1} and {C2} turn toward each other and exchange a sly smirk on the beat while still playing. [Shot 4, {b3}-{end}s] Hard cut to a wide shot of both, heads nodding with the beat."),
 dict(members=(3, 3),group_ok=True,requires=[],id="g_cycle3",title="Трио: крупные планы по тактам -> общий",energy=["med","high"],event=None,mode="hands",risk="medium",start="medium-close",end="wide",
   body="[Shot 1, 0-{b1}s] Medium close-up of {C1} playing, eyes down at {LOOKDOWN1}. [Shot 2, {b1}-{b2}s] Hard cut to a medium close-up of {C2} playing, eyes down at {LOOKDOWN2}. [Shot 3, {b2}-{b3}s] Hard cut to a medium close-up of {C3} playing, eyes down at {LOOKDOWN3}. [Shot 4, {b3}-{end}s] Hard cut to a wide shot of the whole trio: {ALL_PLAY}, heads nodding in sync."),
 dict(members=(4, 4),group_ok=True,requires=[],id="g_cycle4",title="Квартет: крупные планы по тактам -> общий",energy=["med","high"],event=None,mode="hands",risk="medium",start="medium-close",end="wide",
   body="[Shot 1, 0-{b1}s] Medium close-up of {C1} playing, eyes down at {LOOKDOWN1}. [Shot 2, {b1}-{b2}s] Hard cut to a medium close-up of {C2} playing, eyes down at {LOOKDOWN2}. [Shot 3, {b2}-{b3}s] Hard cut to a medium close-up of {C3} playing, eyes down at {LOOKDOWN3}. [Shot 4, {b3}-{end}s] Hard cut to a medium close-up of {C4} playing, then the camera pulls back to reveal the whole band: {ALL_PLAY}."),
 G(id="g_drop",title="[событие: дроп на такте 2] группа: напряжение -> удар",energy=["med","high"],event="drop@1",mode="hands",risk="HIGH",start="medium-close",end="wide",
   body="[Shot 1, 0-{b1}s] Tension: tight group shot of {ALL}, heads lowered, eyes closed, barely moving, the camera creeps in slowly; they play very softly. [Shot 2, {b1}-{end}s] On the downbeat at {b1} seconds, hard cut to a wide low-angle shot of the band: {ALL_PLAY}, everyone playing hard, heads banging in sync, hair and clothes whipping; the camera makes a slow arc around them."),
 G(id="g_out",title="[событие: спад на такте 2] группа: энергия -> спокойно",energy=["low","med"],event="out@1",mode="hands",risk="medium",start="wide",end="medium",
   body="[Shot 1, 0-{b1}s] Wide shot of the band playing hard: {ALL_PLAY}. [Shot 2, {b1}-{end}s] As the music drops back at {b1} seconds, hard cut to a medium shot: the movement calms, they play in a relaxed groove and glance at each other with faint smirks; the camera pushes in slowly."),
 G(id="g_out_late",title="[событие: спад на такте 4] группа: энергия -> обрыв",energy=["med","high"],event="out@3",mode="hands",risk="medium",start="medium",end="close face",
   body="[Shot 1, 0-{b3}s] Medium shot of the band with a slow arc around them: {ALL_PLAY}, everyone playing hard, heads banging with the beat. [Shot 2, {b3}-{end}s] As the music drops out at {b3} seconds, hard cut to a close-up of {F_C}'s face: the movement stops, {F_S} lowers {F_P} head, eyes half-closed, a slow breath, the light dims."),
 G(id="g_intro",title="Группа: пустая сцена -> группа на месте (вступление)",energy=["low"],event=None,mode="hands",risk="HIGH",start="scene",end="wide",
   body="[Shot 1, 0-{b2}s] Static wide shot of {LOCN}: {AMBIENT} in time with the beats of <Audio 1>, nobody in frame. [Shot 2, {b2}-{end}s] On the downbeat, hard cut to a wide shot of the band standing together: {ALL}, each with their own instrument, slowly raising their heads to the camera."),
 G(id="g_outro",title="Группа: финал (затухание, отъезд)",energy=["low"],event=None,mode="hands",risk="medium",start="medium",end="wide",
   body="[Shot 1, 0-{b2}s] Medium shot of the band playing softer: {ALL_PLAY}, the camera slowly pulls back. [Shot 2, {b2}-{end}s] Wide shot of the whole band in {LOCN}: the playing slows, they exchange quiet smiles, the light fades and the scene grows still."),
]
# ---- вокальные шаблоны (солист поёт, липсинк по <Audio 1>). Одиночные снимают поющего (фокус = солист), групповые: {V_C} = солист, {OTHERS_PLAY} = остальные.
V = lambda **k: dict(members=(1, 1), group_ok=True, requires=[], vocal=True, min_singers=1, event=None, **k)
GV = lambda **k: dict(members=(2, 6), group_ok=True, requires=[], vocal=True, event=None, **k)
VOCAL_TEMPLATES = [
 V(id="v_face",title="🎤 Солист: лицо крупно, поёт в камеру",energy=["low","med","high"],mode="face",risk="low",start="close face",end="close face",
   body="[Shot 1, 0-{end}s] One continuous close-up on {C}'s face, framed from forehead to chin{FACEREF}{MICFACE}. {Sc} sings with full emotion: the brows rise on the long notes, the eyes half-close on the soft phrases and open to look straight into the camera on the strong ones, the head moves gently with the rhythm, hair strands move. The camera drifts slowly closer."),
 V(id="v_medium",title="🎤 Солист: средний план, поёт, наезд",energy=["low","med","high"],mode="sing",risk="low",start="medium",end="medium-close",
   body="[Shot 1, 0-{end}s] One continuous medium shot, waist up, slightly low angle. {C} stands in the middle of {LOCN} and {SINGS}. The camera pushes in very slowly. {Sc} leans into the strong phrases, the eyes alternate between closed and looking straight into the camera, the body moves with the beat."),
 V(id="v_arc",title="🎤 Солист: дуга вокруг, поёт",energy=["med","high"],mode="sing",risk="medium",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] One continuous medium shot, waist up. The camera makes a slow arc of about 30 degrees around {C}, from {P} side toward the front, while {S} {SINGS}. {Pc} eyes follow the camera, the head moves with the rhythm. {LOCN} stays behind {O} with the same details."),
 V(id="v_hero",title="🎤 Солист: общий снизу, поёт в полный рост",energy=["med","high"],mode="sing",risk="medium",start="wide",end="wide",
   body="[Shot 1, 0-{end}s] Static low-angle wide shot, full body from head to feet. {C} stands in the centre of {LOCN} and {SINGS}, facing the camera; {P} right {FOOT} taps {GROUND} on the beats, {FLOW}. The camera pushes in very slowly so that {P} face and mouth stay clearly visible."),
 V(id="v_emotive",title="🎤 Солист: глаза закрыты -> взгляд в камеру",energy=["low","med"],mode="sing",risk="low",start="close face",end="medium-close",
   body="[Shot 1, 0-{b2}s] Close-up of {C}'s face{FACEREF}{MICFACE}: the eyes are closed, the head tilts slightly back, {S} sings softly and with feeling. [Shot 2, {b2}-{end}s] {Pc} eyes open and lock onto the camera as {S} sings with full power; the camera slowly pulls back to a medium close-up."),
 V(id="v_cut",title="🎤 Солист: лицо -> рука -> средний",energy=["med","high"],mode="sing",risk="medium",start="close face",end="medium-close",
   body="[Shot 1, 0-{b2}s] Close-up of {C}'s face{FACEREF}{MICFACE}: {S} sings straight into the camera. [Shot 2, {b2}-{b3}s] Hard cut to a {RH_CLOSE}. [Shot 3, {b3}-{end}s] Hard cut to a medium close-up: {S} {SINGS}, eyes on the camera."),
 GV(id="gv_front",title="🎤 Солист впереди, группа играет позади",energy=["low","med","high"],mode="sing",risk="medium",start="medium",end="medium-close",min_singers=1,
   body="[Shot 1, 0-{end}s] Medium-wide shot from the front: {V_C} stands in front of the band and {V_SINGS}, facing the camera. Behind {V_O}, {OTHERS_PLAY}, nodding with the beat, slightly out of focus. The camera pushes in slowly toward {V_C} until {V_P} face fills the upper half of the frame."),
 GV(id="gv_cut",title="🎤 Солист крупно -> вся группа -> солист",energy=["med","high"],mode="sing",risk="medium",start="close face",end="medium-close",min_singers=1,
   body="[Shot 1, 0-{b1}s] Close-up of {V_C}'s face{V_FACEREF}: {V_S} sings straight into the camera. [Shot 2, {b1}-{b2}s] Hard cut to a wide shot of the whole band: {ALL_PLAY}. [Shot 3, {b2}-{end}s] Hard cut back to a medium close-up of {V_C}: {V_S} {V_SINGS}, eyes on the camera."),
 GV(id="gv_glance",title="🎤 Солист поёт и оборачивается к группе",energy=["low","med"],mode="sing",risk="medium",start="medium",end="medium",min_singers=1,
   body="[Shot 1, 0-{b2}s] Medium shot of {V_C}: {V_S} {V_SINGS}, eyes on the camera. [Shot 2, {b2}-{end}s] Still singing, {V_C} turns {V_P} head toward the band with a knowing look; the camera pans slightly to include {OTHERS}, who keep playing their own instruments and nod back on the beat."),
 GV(id="gv_duet",title="🎤 Дуэт солистов: поют вместе, друг другу",energy=["low","med","high"],mode="sing",risk="HIGH",start="medium",end="medium",min_singers=2,
   body="[Shot 1, 0-{end}s] Medium two-shot of {V_ALL} standing close together and singing together: {V_ALL_SINGS}. On the strong phrases they turn toward each other and sing to each other, then look back at the camera.{REST_BEHIND}"),
]
# ---- концертные ракурсы (как на живых DVD): кулисы, яма, кран, из-за спины на зал, глазами зрителя
VOCAL_TEMPLATES += [
 V(id="v_pit",title="🎤 Из ямы: снизу, ручная камера",energy=["med","high"],mode="sing",risk="medium",start="medium-low",end="medium-close",
   body="[Shot 1, 0-{end}s] Handheld low-angle shot from the photo pit right below the front edge of {LOCN}, with a slight natural camera shake. {C} stands at the very edge above the camera and {SINGS}, leaning toward the lens on the strong phrases; the stage lights flare behind {O}, and the raised hands of the front row reach into the bottom of the frame."),
 V(id="v_side",title="🎤 Из-за кулис: солист в профиль",energy=["low","med","high"],mode="sing",risk="medium",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] Side-stage shot from the wings: {C} is seen in three-quarter profile at {P} microphone and {SINGS}. The edge of the stage, a stack of amplifiers and a spotlight flaring straight into the lens frame the foreground, and beyond {O} the audience fills the hall in the haze. The camera drifts slowly toward the front of the stage."),
 V(id="v_orbit",title="🎤 Полукруг 180° вокруг солиста",energy=["med","high"],mode="sing",risk="HIGH",start="medium",end="medium",
   body="[Shot 1, 0-{end}s] One continuous medium shot: the camera orbits a half-circle around {C}, starting behind {O} with the crowd and the lights seen over {P} shoulder, passing {P} side, and ending in front of {O}, while {S} {SINGS}. At the end {P} face and mouth are clearly visible, facing the camera."),
 V(id="v_reverse",title="🎤 Из-за спины солиста на зал (губ не видно)",energy=["med","high"],mode="sing",risk="medium",start="wide",end="wide",
   body="[Shot 1, 0-{end}s] Wide shot from behind {C} at the back of {LOCN}, looking out over {P} shoulders at the packed audience: thousands of raised hands and phone lights, the haze glowing in the backlight. {Sc} sings toward the crowd with one arm raised, {P} silhouette outlined by the stage lights. The camera slowly rises."),
]
GROUP_TEMPLATES += [
 G(id="g_crane",title="Группа: кран над залом к сцене",energy=["med","high"],event=None,mode="hands",risk="medium",start="wide-high",end="wide",
   body="[Shot 1, 0-{end}s] A sweeping crane shot from high above the audience: the camera glides forward over thousands of raised hands toward {LOCN}, where the whole band plays: {ALL_PLAY}. All {N} members stay small in the frame, lit by the stage lights, until the camera arrives above the front rows. Nobody else is on the stage."),
 G(id="g_reverse",title="Группа: из-за спины группы на зал",energy=["med","high"],event=None,mode="hands",risk="medium",start="wide",end="wide",
   body="[Shot 1, 0-{end}s] Wide shot from the back of {LOCN}, behind the band, looking out over their backs at the packed audience: {ALL_PLAY}, all {N} of them seen from behind and outlined by the stage lights, while thousands of raised hands and phone lights wave in the haze. The camera slowly rises. Nobody else is on the stage."),
 G(id="g_crowd",title="Группа: глазами зрителя из толпы",energy=["med","high"],event=None,mode="hands",risk="medium",start="wide",end="wide",
   body="[Shot 1, 0-{end}s] Point-of-view shot from inside the crowd: raised hands and heads in the soft-focus foreground, and beyond them on {LOCN} the band plays: {ALL_PLAY}. The camera sways gently with the crowd and the stage lights pulse on the beats of <Audio 1>. Exactly {N} people on the stage."),
]
# ---- дуэт по тексту песни (режим «по тексту»): реплики солистов по очереди. {LINE_SHOTS} собирается в compose() из времени строк
VOCAL_TEMPLATES += [
 GV(id="gv_lines",title="🎤 Дуэт по репликам: в кадре тот, кто поёт",energy=["low","med","high"],mode="sing",risk="medium",start="close face",end="medium-close",min_singers=2,
   body="{LINE_SHOTS}"),
 GV(id="gv_call",title="🎤 Дуэт: отвечают друг другу в одном кадре",energy=["low","med","high"],mode="sing",risk="HIGH",start="medium",end="medium",min_singers=2,
   body="[Shot 1, 0-{end}s] Medium two-shot of {V_ALL}, facing each other at an angle so that both faces stay clearly visible to the camera. They sing in turns, answering each other line by line: each sings only their own lines and listens with closed lips while the other sings; on the shared lines they sing together and then look back at the camera.{REST_BEHIND}"),
]
EVENT_TOKEN_IDS = {"e_drop_face", "e_drop_hand", "e_out", "e_out_dark", "e_out_late", "e_dip", "e_rise", "g_drop", "g_out", "g_out_late"}
for _t in TEMPLATES:
    if _t["id"] in EVENT_TOKEN_IDS:                   # события привязаны к границам ТАКТОВ, а не к долям клипа
        for _k in ("1", "2", "3"): _t["body"] = _t["body"].replace("{b" + _k + "}", "{bar" + _k + "}")
SOLO_GROUP_OK = {"push", "face", "arc", "street", "m2", "m3", "m5", "m7", "e_drop_hand", "e_out", "e_out_dark", "e_out_late", "e_rise", "i1"}
for _t in TEMPLATES: _t.setdefault("members", (1, 1)); _t["group_ok"] = _t["id"] in SOLO_GROUP_OK
TEMPLATES += GROUP_TEMPLATES + VOCAL_TEMPLATES
# ---- сюжетный кадр: действие из раскадровки (Проект → Сюжет). Тело собирает compose_story()
TEMPLATES.append(dict(id="story",title="🎬 Сюжет: действие из раскадровки",energy=["low","med","high"],event=None,mode="story",risk="medium",start="story",end="story",
                      requires=[],members=(1, 6),group_ok=True,body="{STORY_BODY}"))
# ---- крупные планы (5.2): только лицо, глаза, губы, руки, профиль — без общих планов (не мылятся). Режим проекта «только крупные планы».
# sing_ok: рот в кадре, липсинк возможен (в вокальном клипе фокус переходит на поющего). mouth: рта в кадре нет — вместо строки липсинка эта.
# headlock: при склейке клип по умолчанию стабилизируется по лицу («камера на голове», см. lilycut_headlock.py).
CU = lambda **k: {**dict(members=(1, 1), group_ok=True, requires=[], event=None, mode="close", closeup=True, vocal=False, sing_ok=False, mouth=""), **k}
TEMPLATES += [
 CU(id="cu_eyes",title="🔍 Глаза сверхкрупно (рта нет в кадре)",energy=["low","med","high"],risk="low",start="macro eyes",end="macro eyes",
    mouth="{Pc} mouth stays below the frame for the whole shot: only the eyes and brows are visible, so no lips and no lip-sync are shown.",
    body="[Shot 1, 0-{end}s] Extreme close-up of {C}'s eyes{FACEREF}, framed from the brows to the bridge of the nose; the mouth is below the frame. The lights of {LOCN} glint in {P} irises and {P} pupils react to the pulses of light on the beats; the eyelids blink slowly, the gaze drifts, then locks straight into the lens. The camera is almost still with a very slow push-in, extremely shallow depth of field."),
 CU(id="cu_lips",title="🔍 Губы сверхкрупно (липсинк)",energy=["low","med","high"],risk="medium",start="macro lips",end="macro lips",sing_ok=True,
    body="[Shot 1, 0-{end}s] Extreme close-up of {C}'s lips and chin{FACEREF}, framed from just below the nose to the chin; the eyes are above the frame. A faint gloss of light from {LOCN} slides across the lips with the beat and the breath is visible between phrases. Extremely shallow depth of field, the camera drifts very slightly."),
 CU(id="cu_headlock",title="🔍 Камера «на голове»: лицо неподвижно, мир качается",energy=["med","high"],risk="medium",start="close face",end="close face",sing_ok=True,headlock=True,
    body="[Shot 1, 0-{end}s] Head-mounted camera: a close-up of {C}'s face{FACEREF}, forehead to chin, that keeps exactly the same position and size in the frame for the whole shot, as if the camera were rigidly attached to {P} head. {Sc} moves {P} head with the rhythm, turning and tilting it, and the whole world behind {O}, {LOCN} with its lights, swings, tilts and rotates around the face. The face itself never moves within the frame."),
 CU(id="cu_profile",title="🔍 Профиль в контровом свете",energy=["low","med"],risk="low",start="close profile",end="close face",sing_ok=True,
    body="[Shot 1, 0-{end}s] Close-up of {C} in profile{FACEREF}, almost a silhouette against the dark: a cold rim light outlines the brow, the nose, the lips and the chin and catches single strands of {P} hair. {LOCN} is deep in shadow and softly out of focus behind {O}. The camera drifts slowly along the profile; near the end {S} turns {P} head slightly toward the lens."),
 CU(id="cu_hands",title="🔍 Руки сверхкрупно (лица нет в кадре)",energy=["low","med","high"],risk="medium",start="macro hands",end="macro hands",
    mouth="The face is out of frame for the whole shot: only {P} hands and wrists are visible, no lips and no lip-sync.",
    body="[Shot 1, 0-{end}s] Extreme close-up of {C}'s hands and wrists only: the fingers move slowly through beams of light from {LOCN}, the light sliding over the skin and the knuckles; on the strong beats the fingers spread and press, then slowly curl into a loose fist. Exactly two hands with five fingers each. Extremely shallow depth of field, the camera follows the hands closely."),
 CU(id="cu_pass",title="🔍 Проход камеры: плечо → шея → лицо",energy=["low","med"],risk="medium",start="macro shoulder",end="close face",sing_ok=True,
    body="[Shot 1, 0-{b2}s] An extreme close-up glides slowly along {C}'s shoulder and the side of {P} neck, the texture of {P} clothes and skin catching the light of {LOCN}; the face is not yet in frame. [Shot 2, {b2}-{end}s] The camera keeps rising and settles on a close-up of {P} face{FACEREF}, forehead to chin, {P} eyes turning to the lens."),
 CU(id="cu_eye_pull",title="🔍 От зрачка к лицу (отъезд)",energy=["low","med"],risk="medium",start="macro eye",end="close face",sing_ok=True,
    body="[Shot 1, 0-{end}s] The shot opens on an extreme close-up of one of {C}'s eyes, the pupil in the centre of the frame reflecting the lights of {LOCN}. The camera pulls back slowly and continuously to a close-up of {P} whole face{FACEREF}, forehead to chin; it never goes wider than the top of the shoulders."),
 CU(id="cu_cut3",title="🔍 Нарезка на долю: глаза → губы → рука → лицо",energy=["med","high"],risk="medium",start="macro eyes",end="close face",sing_ok=True,
    body="[Shot 1, 0-{b1}s] Extreme close-up of {C}'s eyes{FACEREF}, the gaze locked on the lens. [Shot 2, {b1}-{b2}s] Hard cut on the beat to an extreme close-up of {P} lips. [Shot 3, {b2}-{b3}s] Hard cut on the beat to an extreme close-up of {P} hand moving through the light of {LOCN}. [Shot 4, {b3}-{end}s] Hard cut on the beat to a close-up of {P} whole face, forehead to chin, looking straight into the lens."),
 CU(id="cu_breath",title="🔍 Тишина: глаза закрыты, вдох → взгляд",energy=["low"],risk="low",start="close face",end="close face",sing_ok=True,
    body="[Shot 1, 0-{end}s] Close-up of {C}'s face{FACEREF}, forehead to chin, completely still in the frame. {Pc} eyes are closed and {S} breathes slowly; a faint flicker of light from {LOCN} crosses the face on the beats. In the last moments {P} eyes open slowly and look straight into the lens."),
 CU(id="cu_turn",title="🔍 Затылок → поворот к камере",energy=["low","med"],risk="medium",start="close back",end="close face",sing_ok=True,
    body="[Shot 1, 0-{b2}s] Close-up from behind {C}: the back of {P} head and {P} hair, the lights of {LOCN} glowing through the strands; the face is not visible. [Shot 2, {b2}-{end}s] {Sc} turns {P} head over the shoulder and {P} face{FACEREF} comes into a close-up, forehead to chin, eyes on the lens."),
 CU(id="cu_low",title="🔍 Крупно снизу: взгляд сверху вниз",energy=["med","high"],risk="low",start="close low",end="close low",sing_ok=True,
    body="[Shot 1, 0-{end}s] Close-up from slightly below {C}'s face{FACEREF}, the chin and the lips in the foreground, {P} eyes looking down into the lens with a calm, cold expression. The lights of {LOCN} glow behind {P} head as a soft halo. The camera rises very slowly toward eye level."),
]
CLOSEUP_NEG = "no wide shots, no full-body shots, the camera never shows the whole figure, no mirrored or duplicated faces, "
for _t in TEMPLATES: _t.setdefault("vocal", False); _t.setdefault("min_singers", 0)
TPL ={t["id"]: t for t in TEMPLATES}

# ----------------------------------------------------------------------------- база
def now(): return datetime.datetime.now().isoformat(timespec="seconds")
def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"; print(line, flush=True)
    with LOCK:
        JOB["log"].append(line); JOB["log"][:] = JOB["log"][-300:]
    try:
        with open(os.path.join(DATA, "studio.log"), "a", encoding="utf-8") as f: f.write(line + "\n")
    except OSError: pass


# ----------------------------------------------------------------------------- уведомления (Telegram / Discord)
def post_json(url, obj):
    req = urllib.request.Request(url, data=json.dumps(obj).encode("utf-8"), method="POST"); req.add_header("Content-Type", "application/json")
    return urllib.request.urlopen(req, timeout=30).read()
def post_multipart(url, fields, file_field, filename, data, ctype="image/jpeg"):
    b = uuid.uuid4().hex; body = b""
    for k, v in fields.items(): body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
    body += f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(url, data=body, method="POST"); req.add_header("Content-Type", f"multipart/form-data; boundary={b}")
    return urllib.request.urlopen(req, timeout=30).read()
def deliver(text, photo=None):
    st = DB["settings"]; sent = 0; errs = []; tok = st.get("telegram_token") or ""
    mask = lambda e: str(e).replace(tok, "***") if tok else str(e)
    have_photo = bool(photo and os.path.exists(photo))
    if tok and st.get("telegram_chat_id"):
        base = f'{st.get("telegram_api") or "https://api.telegram.org"}/bot{tok}'
        try:
            if have_photo: post_multipart(base + "/sendPhoto", {"chat_id": st["telegram_chat_id"], "caption": text[:1000]}, "photo", os.path.basename(photo), open(photo, "rb").read())
            else: post_json(base + "/sendMessage", {"chat_id": st["telegram_chat_id"], "text": text})
            sent += 1
        except Exception as e: errs.append("Telegram: " + mask(e))
    if st.get("discord_webhook"):
        try:
            if have_photo: post_multipart(st["discord_webhook"], {"payload_json": json.dumps({"content": text[:1900]})}, "files[0]", os.path.basename(photo), open(photo, "rb").read())
            else: post_json(st["discord_webhook"], {"content": text[:1900]})
            sent += 1
        except Exception as e: errs.append("Discord: " + mask(e))
    return sent, errs
def notify(kind, text, photo=None):
    st = DB["settings"]
    if not st.get("notify_" + kind) or not (st.get("telegram_token") or st.get("discord_webhook")): return
    if not st.get("notify_photo"): photo = None
    def run():
        _, errs = deliver(text, photo)
        for e in errs: print(tx("Уведомление не отправлено:"), e, flush=True)
    threading.Thread(target=run, daemon=True).start()
def human(sec):
    sec = int(sec); h, m = sec // 3600, sec % 3600 // 60
    return (tx("{0} ч ", h) if h else "") + tx("{0} мин", m)

def migrate_project(p):
    """Старые проекты (один персонаж) -> состав группы."""
    if "cast" not in p: p["cast"] = [{"char_id": p.get("char_id"), "instr_id": p.get("instr_id")}] if p.get("char_id") else []
    for sl in p.get("slots", []):
        sl.setdefault("focus", 1)
        if "takes" not in sl:
            sl["takes"] = [{"id": 1, "files": sl.get("files", []), "clip_local": sl.get("clip_local"), "seed": None, "thumbs": []}] if sl.get("done") else []
            if sl["takes"]: sl["pick"] = 1
        sl["done"] = bool(sl["takes"])
    p.setdefault("bars", 4); p.setdefault("takes", 1); p.setdefault("takes_policy", "all")
    p.setdefault("vocal_mode", "lead"); p.setdefault("vocal_audio", "boost")
    for sl in p.get("slots", []): sl.setdefault("singer", ""); sl.setdefault("lyrics", ""); sl.setdefault("direction", "")
    return p

def new_db():
    return {"characters": copy.deepcopy(CHARACTERS), "instruments": copy.deepcopy(INSTRUMENTS), "scenes": copy.deepcopy(SCENES),
            "songs": [], "projects": [], "settings": copy.deepcopy(DEFAULT_SETTINGS)}
def load_db():
    os.makedirs(FILES, exist_ok=True)
    if os.path.exists(DBPATH):
        try:
            db = json.load(open(DBPATH, encoding="utf-8"))
            for k, v in new_db().items(): db.setdefault(k, v)
            for k, v in DEFAULT_SETTINGS.items(): db["settings"].setdefault(k, v)
            for c in db["characters"]: c.setdefault("default_instr", "")
            if not db["settings"].get("vocal_instr_added"):            # v4: добавить инструмент «Вокал» один раз (если удалите, не вернётся)
                if not any(i.get("id") == "vocal" for i in db["instruments"]): db["instruments"].append(copy.deepcopy(next(i for i in INSTRUMENTS if i["id"] == "vocal")))
                db["settings"]["vocal_instr_added"] = True
            if not db["settings"].get("voice_instr_added"):            # 5.2: «Голос без микрофона» один раз (если удалите, не вернётся)
                if not any(i.get("id") == "voice" for i in db["instruments"]): db["instruments"].append(copy.deepcopy(next(i for i in INSTRUMENTS if i["id"] == "voice")))
                db["settings"]["voice_instr_added"] = True
            for p in db["projects"]: migrate_project(p)
            return db
        except Exception:
            os.replace(DBPATH, DBPATH + ".bad"); print(tx("db.json повреждён, сохранён как db.json.bad"))
    return new_db()
def save_db():
    with LOCK:
        tmp = DBPATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(DB, f, ensure_ascii=False, indent=1); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, DBPATH)
def find(kind, id_):
    for x in DB[kind]:
        if x["id"] == id_: return x
    return None
JOB = {"project": None, "status": "idle", "current": None, "log": [], "stop": False, "take_times": []}
DB = {}

def safe_name(s): return re.sub(r"[^A-Za-z0-9._-]+", "_", s)[:80] or "file"
def save_file(kind, name, b64):
    d = os.path.join(FILES, kind); os.makedirs(d, exist_ok=True)
    fn = f"{uuid.uuid4().hex[:8]}_{safe_name(name)}"
    with open(os.path.join(d, fn), "wb") as f: f.write(base64.b64decode(b64))
    return fn
def file_path(kind, fn): return os.path.join(FILES, kind, fn)

# ----------------------------------------------------------------------------- анализ музыки
def to_wav(path):
    if shutil.which("ffmpeg"):
        tmp = os.path.join(tempfile.gettempdir(), f"h3s_{uuid.uuid4().hex[:6]}.wav")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "22050", tmp], capture_output=True)
        if r.returncode == 0: return tmp, True
    return path, False

def analyze(path, bpm=None, t_first=None):
    try:
        import numpy as np, librosa
    except ImportError:
        raise RuntimeError(tx("Для анализа нужен librosa: pip install librosa soundfile"))
    wav, tmp = to_wav(path)
    try: y, sr = librosa.load(wav, sr=22050, mono=True)
    finally:
        if tmp:
            try: os.remove(wav)
            except OSError: pass
    dur = len(y) / sr; hop = 256
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)); f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    oe = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, aggregate=np.median)
    t = librosa.frames_to_time(np.arange(len(oe)), sr=sr, hop_length=hop)
    scores = None
    if not bpm:
        tempo = float(np.atleast_1d(librosa.beat.beat_track(onset_envelope=oe, sr=sr, hop_length=hop)[0])[0])
        while tempo < 70: tempo *= 2
        while tempo > 180: tempo /= 2
        P0 = 60.0 / tempo; best = None
        for P in np.arange(P0 * 0.96, P0 * 1.04, 0.0004):
            for t0 in np.arange(0, P, 0.005):
                s = np.interp(np.arange(t0, dur - 0.1, P), t, oe).mean()
                if best is None or s > best[0]: best = (s, P, t0)
        _, P, t0 = best
    else:
        P = 60.0 / bpm; best = (-1, P, 0.0)
        for t0 in np.arange(0, P, 0.004):
            s = np.interp(np.arange(t0, dur - 0.1, P), t, oe).mean()
            if s > best[0]: best = (s, P, t0)
    _, P, t0 = best                              # уточнение: мелкий шаг по периоду, иначе сетка «уезжает» к концу трека
    if not bpm:
        fine = None
        for Pf in np.arange(P - 0.0006, P + 0.0006, 0.00003):
            for tf in np.arange(t0 - 0.01, t0 + 0.01, 0.002):
                s = np.interp(np.arange(tf, dur - 0.1, Pf), t, oe).mean()
                if fine is None or s > fine[0]: fine = (s, Pf, tf)
        _, P, t0 = fine
    t0 = t0 % P
    bar = 4 * P
    if t_first is None:
        low = S[(f > 30) & (f < 120)].sum(0); lowd = np.maximum(0, np.diff(low, prepend=low[0]))
        beats = np.arange(t0, dur - 0.1, P)
        v = np.array([lowd[(t >= b - 0.03) & (t <= b + 0.03)].max() if ((t >= b - 0.03) & (t <= b + 0.03)).any() else 0 for b in beats])
        scores = [float(v[k::4].mean()) for k in range(4)]
        k = int(np.argmax(scores)); first_down = t0 + k * P
        t_first = first_down % bar
    nb = int((dur - t_first) // bar)
    rms = librosa.feature.rms(y=y, hop_length=512)[0]; tt = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=512)
    R = np.array([rms[(tt >= t_first + i * bar) & (tt < t_first + (i + 1) * bar)].mean() for i in range(nb)])
    lo, hi = np.percentile(R, 5), np.percentile(R, 95)
    E = [int(round(float(x))) for x in np.clip((R - lo) / (hi - lo + 1e-9), 0, 1) * 9]
    return {"duration": round(dur, 3), "bpm": round(60.0 / P, 2), "period": round(P, 5), "bar": round(bar, 5), "t_first": round(float(t_first), 3),
            "nbars": nb, "energy": E, "phase_scores": scores, "when": now()}

# ----------------------------------------------------------------------------- вокал: дорожка, активность по долям, звук для H3
def vocal_activity(stem_path, a):
    """По отдельной вокальной дорожке: в каких долях (от первой доли песни) звучит голос."""
    try:
        import numpy as np, librosa
    except ImportError:
        raise RuntimeError(tx("Для анализа нужен librosa: pip install librosa soundfile"))
    st = DB["settings"]; wav, tmp = to_wav(stem_path)
    try: y, sr = librosa.load(wav, sr=22050, mono=True)
    finally:
        if tmp:
            try: os.remove(wav)
            except OSError: pass
    hop = 512; rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    tt = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)
    ref = float(np.percentile(rms, 95)) if len(rms) else 0.0
    if ref <= 1e-5: raise RuntimeError(tx("Вокальная дорожка почти беззвучная: проверьте файл"))
    thr = max(ref * 10 ** (float(st.get("vocal_db", -24)) / 20.0), 1e-4); on = rms > thr
    P, t0, nb = a["period"], a["t_first"], a["nbars"]; fill = float(st.get("vocal_beat_fill", 0.3)); beats = []
    for k in range(nb * 4 + 8):                                   # +2 такта запаса: клип бывает длиннее слота
        m = (tt >= t0 + k * P) & (tt < t0 + (k + 1) * P)
        beats.append(1 if m.any() and float(on[m].mean()) >= fill else 0)
    bars = [round(sum(beats[i * 4:i * 4 + 4]) / 4.0, 2) for i in range(nb)]
    return {"vocal_beats": beats, "vocal_bars": bars, "vocal_when": now()}

def separate_vocals(song):
    """Demucs (если установлен в тот же Python, что и студия): pip install demucs. Возвращает имя файла вокала в files/songs."""
    src = file_path("songs", song["file"]); out = tempfile.mkdtemp(prefix="h3s_demucs_"); model = DB["settings"].get("demucs_model") or "htdemucs"
    log(tx("Demucs: выделяю вокал из «{0}» (модель {1}), это может занять несколько минут...", song['name'], model))
    r = subprocess.run([sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", model, "-o", out, src], capture_output=True, text=True)
    if r.returncode:
        err = (r.stderr or r.stdout or "")[-600:]
        if "No module named demucs" in err: raise RuntimeError(tx("Demucs не установлен. Выполните: pip install demucs (или загрузите готовую вокальную дорожку из UVR5 / Suno / ComfyUI)"))
        raise RuntimeError(tx("Demucs не смог разделить трек: ") + err)
    found = [os.path.join(dp, f) for dp, _, fs in os.walk(out) for f in fs if f.startswith("vocals.")]
    if not found: raise RuntimeError(tx("Demucs отработал, но vocals.wav не найден"))
    fn = f"{uuid.uuid4().hex[:8]}_{safe_name(song['name'])}_vocals{os.path.splitext(found[0])[1]}"
    shutil.copy(found[0], file_path("songs", fn)); shutil.rmtree(out, ignore_errors=True)
    log(tx("Demucs: вокал готов: ") + fn); return fn

def vocal_audio_file(song, mode):
    """Звук, который получает H3 в вокальных клипах. mix = песня как есть; boost = песня тише + вокал громче; stem = только вокал."""
    if mode == "mix" or not song.get("vocal_file"): return file_path("songs", song["file"])
    stem = file_path("songs", song["vocal_file"])
    if mode == "stem": return stem
    if not tool("ffmpeg"): raise RuntimeError(tx("Для режима «усиленный вокал» нужен ffmpeg (или выберите режим «полный микс»)"))
    out = file_path("songs", f"{song['id']}_boost_{os.path.splitext(song['vocal_file'])[0][:8]}.wav")
    if not os.path.exists(out):
        r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-i", file_path("songs", song["file"]), "-i", stem, "-filter_complex",
                            "[0:a]aresample=44100,volume=0.45[m];[1:a]aresample=44100,volume=1.3[v];[m][v]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95",
                            "-ac", "2", "-ar", "44100", out], capture_output=True, text=True)
        if r.returncode: raise RuntimeError(tx("ffmpeg (усиленный вокал): ") + r.stderr[-400:])
    return out

def slot_vox(project, song, slot):
    """Вокал в клипе: известно ли, доля долей с голосом, интервалы (секунды от начала клипа)."""
    a = (song or {}).get("analysis") or {}; vb = a.get("vocal_beats")
    if vb is None: return {"known": False, "active": False, "frac": 0.0, "intervals": []}
    P = a["period"]; clip = clip_info(project, song)["seconds"]
    k0 = int(round((slot["start"] - a["t_first"]) / P)); n = int(clip / P + 0.999)
    beats = [vb[k] if 0 <= k < len(vb) else 0 for k in range(k0, k0 + n)]
    iv = []
    for j, b in enumerate(beats):
        if not b: continue
        s, e = j * P, min((j + 1) * P, clip)
        if iv and abs(iv[-1][1] - s) < 1e-6: iv[-1][1] = e
        elif s < clip: iv.append([s, e])
    iv = [x for x in iv if x[1] - x[0] >= 0.35]                   # обрывок на краю клипа (хвост длиннее слота) не считаем
    on = int(round(sum(e - s for s, e in iv) / P))
    return {"known": True, "active": on >= 2, "frac": round(on / max(len(beats), 1), 2), "intervals": [[round(s, 2), round(e, 2)] for s, e in iv]}

def slot_sings(project, song, slot):
    """Поёт ли кто-то в клипе: от этого зависит, какой звук получит H3 (усиленный вокал или песня как есть)."""
    ms = members(project); sing, _ = active_singers(project, slot, ms, slot_vox(project, song, slot), song)
    tpl = TPL.get(slot.get("template"))
    if tpl and tpl["mode"] == "story": return bool(story_singers(project, slot, song, ms, sing))   # 5.2.3: немой сюжетный кадр — без усиленного вокала
    return bool(sing or (tpl and tpl.get("vocal") and singer_idx(ms) and str(slot.get("singer") or "") != "none"))

def singer_idx(ms): return [i for i, m in enumerate(ms) if m.get("sings")]

def _active_singers_basic(project, slot, ms, vox, song=None):
    """Кто поёт в клипе. slot['singer']: '' авто, 'none', 'all' или номер участника (1..6). Возвращает (индексы, весь клип?)."""
    sing = singer_idx(ms); ov = str(slot.get("singer") or "")
    if not sing or ov == "none": return [], False
    if ov == "all": return sing, not vox["active"]
    if ov.isdigit():
        i = int(ov) - 1
        return ([i] if i in sing else sing[:1]), not vox["active"]
    if not vox["active"]: return [], False
    mode = project.get("vocal_mode") or "lead"
    if mode == "together": return sing, False
    if mode == "alternate":                                         # чередуем по вокальным клипам (только авто-клипы считаются)
        song = song or find("songs", project.get("song_id")); k = 0
        for s in project.get("slots", []):
            if s["n"] >= slot["n"]: break
            if not s.get("singer") and slot_vox(project, song, s)["active"]: k += 1
        return [sing[k % len(sing)]], False
    return sing[:1], False

def sing_plan(project, slot, ms, vox, song=None):
    """Как active_singers, плюс реплики (parts) в режиме «по тексту песни»: [{who, s, e, text, voice}] — кто поёт какую строку и когда
    (секунды от начала клипа). parts = None, если режим другой или у песни нет размеченного текста."""
    song = song or find("songs", project.get("song_id"))
    if (project.get("vocal_mode") or "lead") != "lyrics": return _active_singers_basic(project, slot, ms, vox, song) + (None,)
    sing = singer_idx(ms); ov = str(slot.get("singer") or "")
    if not sing or ov == "none": return [], False, None
    parts = slot_parts(project, song, slot, ms)
    if parts is None: return _active_singers_basic(project, slot, ms, vox, song) + (None,)
    parts = [p for p in parts if not p["backing"]]
    if ov == "all": parts = [dict(p, who=list(sing)) for p in parts]; return sing, not parts, parts or None
    if ov.isdigit():
        i = int(ov) - 1; i = i if i in sing else sing[0]
        parts = [dict(p, who=[i]) for p in parts]; return [i], not parts, parts or None
    return sorted({i for p in parts for i in p["who"]}), False, parts

def active_singers(project, slot, ms, vox, song=None):
    return sing_plan(project, slot, ms, vox, song)[:2]

# ----------------------------------------------------------------------------- текст песни с тегами (Suno): секции, голоса, время строк
SECTION_WORDS = [("pre-chorus", "prechorus"), ("pre chorus", "prechorus"), ("prechorus", "prechorus"), ("post-chorus", "chorus"), ("chorus", "chorus"), ("refrain", "chorus"),
                 ("hook", "chorus"), ("verse", "verse"), ("intro", "intro"), ("outro", "outro"), ("bridge", "bridge"), ("breakdown", "breakdown"), ("solo", "solo"),
                 ("instrumental", "solo"), ("interlude", "solo"), ("drop", "breakdown"), ("build", "prechorus"), ("build-up", "prechorus"), ("buildup", "prechorus"),
                 ("break", "breakdown"), ("end", "outro"), ("ending", "outro"), ("fade out", "outro"), ("fade", "outro"), ("spoken", "verse"), ("rap", "verse"),
                 ("куплет", "verse"), ("припев", "chorus"), ("предприпев", "prechorus"), ("бридж", "bridge"), ("вступление", "intro"), ("интро", "intro"),
                 ("аутро", "outro"), ("концовка", "outro"), ("проигрыш", "solo"), ("соло", "solo")]
VOICE_WORDS = {"female": "female", "f": "female", "woman": "female", "girl": "female", "she": "female", "soprano": "female", "alto": "female", "женский": "female", "жен": "female", "она": "female",
               "male": "male", "m": "male", "man": "male", "boy": "male", "he": "male", "tenor": "male", "baritone": "male", "мужской": "male", "муж": "male", "он": "male"}
VOICE_ALL = {"both", "all", "duet", "together", "everyone", "tutti", "unison", "оба", "вместе", "дуэт", "все"}

def section_kind(head):
    h = re.sub(r"[\d#.]+", " ", head.lower()).strip()
    for w, k in SECTION_WORDS:
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", h): return k
    return None

def norm_voice(s):
    """«Male and Female» -> 'female+male', «Both» -> 'both', «Nova» -> 'nova'. Пусто = голос не указан."""
    v = re.sub(r"\s+", " ", (s or "").strip().lower())
    v = re.sub(r"\b(lead|vocals?|voices?|singer|sings?)\b", " ", v).strip(" -:,.")
    if not v: return ""
    if v in VOICE_ALL: return "both"
    labs = []
    for x in re.split(r"\s*(?:\band\b|&|\+|/|,|\bwith\b|\bи\b)\s*", v):
        x = x.strip(" -:,.()")
        if not x: continue
        if x in VOICE_ALL: return "both"
        x = VOICE_WORDS.get(x, x)
        if x not in labs: labs.append(x)
    return "+".join(sorted(labs))

def parse_lyrics(text):
    """Текст из Suno: [Verse 1: Male], [Chorus], [Female], [Both] ... -> секции и строки с голосом. Строка целиком в скобках — бэк-вокал."""
    secs, lines, voice = [], [], ""
    for raw in (text or "").splitlines():
        ln = raw.strip()
        if not ln: continue
        for t in re.findall(r"\[([^\]]*)\]", ln):
            head, colon, rest = t.partition(":")
            kind = section_kind(re.split(r"\s+[-–—]\s+|\(", head)[0])
            if kind:
                voice = norm_voice(rest) if colon else ""
                secs.append({"name": re.split(r"\s+[-–—]\s+", head.strip())[0].strip() or head.strip(), "kind": kind, "voice": voice})
            else: voice = norm_voice(t)
        txt = re.sub(r"\[[^\]]*\]", "", ln).strip()
        if not txt: continue
        if not secs: secs.append({"name": "Verse", "kind": "verse", "voice": ""})
        lines.append({"sec": len(secs) - 1, "voice": voice, "text": txt, "backing": bool(re.fullmatch(r"\(.*\)", txt))})
    for j, sc in enumerate(secs): sc["lines"] = [i for i, l in enumerate(lines) if l["sec"] == j]
    voices = []
    for l in lines:
        for v in (l["voice"].split("+") if l["voice"] and l["voice"] != "both" else []):
            if v not in voices: voices.append(v)
    return {"sections": secs, "lines": lines, "voices": voices}

def _toks(s):
    return [t for t in re.sub(r"[^\w]+", " ", (s or "").lower().replace("’", "").replace("'", "")).split() if t and t != "_"]

def align_lines_words(lines, words):
    """Время строк по словам Whisper: совпадающие слова (по порядку, с повторами припевов) + похожие слова, остальное — интерполяция."""
    lt = [(i, t) for i, l in enumerate(lines) for t in _toks(l["text"])]
    wt = [(float(w[0]), float(w[1]), t) for w in words for t in _toks(w[2])]
    if not lt or not wt: return None
    A, B = [t for _, t in lt], [t for *_, t in wt]; hit = [None] * len(lt)
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if op == "equal":
            for k in range(a1 - a0): hit[a0 + k] = b0 + k
        elif op == "replace" and a1 - a0 == b1 - b0:              # Whisper ослышался: «Nova» -> «Noah»
            for k in range(a1 - a0):
                if difflib.SequenceMatcher(None, A[a0 + k], B[b0 + k]).ratio() >= 0.6: hit[a0 + k] = b0 + k
    for i in range(len(lines)):                                  # строка «совпала» только короткими словами (if, i, the) — это чужие слова
        ks = [k for k in range(len(lt)) if lt[k][0] == i]; hk = [k for k in ks if hit[k] is not None]
        if hk and len(hk) < 0.5 * len(ks) and not any(len(A[k]) >= 4 for k in hk):
            for k in hk: hit[k] = None
    known = [k for k in range(len(lt)) if hit[k] is not None]
    if not known: return None
    ts = [wt[hit[k]][0] if hit[k] is not None else None for k in range(len(lt))]
    te = [wt[hit[k]][1] if hit[k] is not None else None for k in range(len(lt))]
    RATE = 0.4; k = 0
    while k < len(lt):                                           # пропуски: между соседями или прилипая к соседу своей секции
        if ts[k] is not None: k += 1; continue
        j = k
        while j < len(lt) and ts[j] is None: j += 1
        n = j - k; L = k - 1 if k > 0 else None; R = j if j < len(lt) else None
        if L is not None and R is not None and ts[R] - te[L] <= n * RATE * 2.5:
            step = (ts[R] - te[L]) / (n + 1)
            for q in range(n): ts[k + q] = te[L] + step * (q + 0.5); te[k + q] = ts[k + q] + step * 0.9
        else:
            sec = lambda x: lines[lt[x][0]]["sec"]
            after = L is not None and (R is None or sec(L) == sec(k))
            for q in range(n):
                ts[k + q] = (te[L] + RATE * q + 0.05) if after else (ts[R] - RATE * (n - q))
                te[k + q] = ts[k + q] + RATE * 0.9
        k = j
    out = []
    for i, l in enumerate(lines):
        ks = [k for k in range(len(lt)) if lt[k][0] == i]
        if not ks: out.append(None); continue
        hk = [k for k in ks if hit[k] is not None]
        if hk:                                                    # совпавшие слова далеко от остальных слов строки — чужие (повтор слова рядом)
            med = sorted(ts[k] for k in hk)[len(hk) // 2]; tol = max(2.5, 0.6 * len(ks))
            hk = [k for k in hk if abs(ts[k] - med) <= tol] or hk
            k0, k1 = hk[0], hk[-1]; rate = min(max((ts[k1] - ts[k0]) / (k1 - k0), 0.15), 1.0) if k1 > k0 else RATE
            t0, t1 = ts[k0] - (k0 - ks[0]) * rate, te[k1] + (ks[-1] - k1) * rate   # пропущенные слова в начале/конце строки
        else: t0, t1 = min(ts[k] for k in ks), max(te[k] for k in ks)
        out.append({"t0": round(max(t0, 0.0), 2), "t1": round(max(t1, t0 + 0.3), 2), "src": "whisper" if hk else "interp", "match": round(len(hk) / len(ks), 2)})
    for i, o in enumerate(out):                                  # строки без слов (одни знаки): рядом с соседом
        if o is None:
            prev = next((out[x] for x in range(i - 1, -1, -1) if out[x]), None)
            t = prev["t1"] if prev else 0.0; out[i] = {"t0": t, "t1": t + 1.0, "src": "interp", "match": 0.0}
    return out, sum(1 for h in hit if h is not None) / len(hit)

def _syll(s): return max(1, len(re.findall(r"[aeiouyаеёиоуыэюяіїє]+", s.lower())))
def vocal_units(a, lo=0.0, hi=1e9):
    """Доли, в которых звучит вокал (по вокальной дорожке), в окне [lo, hi]: список времён начала доли."""
    vb = a.get("vocal_beats") or []; P, t0 = a["period"], a["t_first"]
    return [t0 + k * P for k, b in enumerate(vb) if b and t0 + k * P >= lo - 1e-6 and t0 + (k + 1) * P <= hi + 1e-6]

def fit_units(u, lines, P):
    """(вес границы: начало секции x2, после пустой секции — соло, проигрыш — x4)"""
    """Строки по порядку -> отрезки из долей с вокалом (динамическое программирование). Длина строки близка к ожидаемой
    (строки песни обычно равны по тактам, слоги — поправка); границы охотнее ставятся на паузы в голосе."""
    n, M = len(lines), len(u)
    if M < n: return [[u[min(i * M // n, M - 1)], u[min(i * M // n, M - 1)] + P] for i in range(n)] if M else None
    syl = [_syll(l["text"]) for l in lines]; tot = M * P; rate = tot / float(sum(syl))
    ex = [max(0.7 * tot / n + 0.3 * syl[i] * rate, P) for i in range(n)]
    gap = [0.0] + [max(u[k] - u[k - 1] - P, 0.0) for k in range(1, M)]
    br = [(-0.6 * min(g, 4.0) if g > 1e-6 else 0.2) for g in gap]; br[0] = 0.0     # награда за границу на паузе, штраф за разрез легато
    wl = [1.0] * n                                               # граница секции весит больше, после соло/проигрыша — ещё больше
    for i in range(1, n):
        d = lines[i].get("sec", 0) - lines[i - 1].get("sec", 0)
        wl[i] = 4.0 if d > 1 else (2.0 if d == 1 else 1.0)
    gs = [0.0]
    for g in gap: gs.append(gs[-1] + min(g, 4.0))
    INF = float("inf"); f = [[INF] * (M + 1) for _ in range(n + 1)]; back = [[0] * (M + 1) for _ in range(n + 1)]; f[0][0] = 0.0
    SKIP = 0.6 * P                                               # доля вокала вне строк (подпевки, ad-lib в проигрыше) — за плату
    skip = [[False] * (M + 1) for _ in range(n + 1)]
    for b in range(1, M + 1): f[0][b] = f[0][b - 1] + SKIP; skip[0][b] = True
    for i in range(1, n + 1):
        e = ex[i - 1]; lo_len = max(1, int(0.25 * e / P)); hi_len = max(lo_len + 1, int(3.0 * e / P) + 1)
        for b in range(i, M - (n - i) + 1):
            best, arg = INF, 0
            for a_ in range(max(i - 1, b - hi_len), b - lo_len + 1 if b - lo_len + 1 > i - 1 else i):
                if a_ < i - 1 or f[i - 1][a_] == INF: continue
                d = (b - a_) * P; inner = gs[b] - gs[a_ + 1]
                c = f[i - 1][a_] + 2.5 * ((d - e) / e) ** 2 + wl[i - 1] * br[a_] + 0.4 * inner
                if c < best: best, arg = c, a_
            if best == INF:                                      # окно длины не подошло: любая длина
                for a_ in range(i - 1, b):
                    if f[i - 1][a_] == INF: continue
                    d = (b - a_) * P; c = f[i - 1][a_] + 2.5 * ((d - e) / e) ** 2 + wl[i - 1] * br[a_] + 0.4 * (gs[b] - gs[a_ + 1])
                    if c < best: best, arg = c, a_
            f[i][b], back[i][b] = best, arg
            if b > i and f[i][b - 1] + SKIP < f[i][b]: f[i][b] = f[i][b - 1] + SKIP; skip[i][b] = True
    out = []; b = M; i = n
    while i > 0:
        if skip[i][b]: b -= 1; continue
        a_ = back[i][b]; out.append([u[a_], u[b - 1] + P]); b = a_; i -= 1
    return out[::-1]

def align_lines_vocal(lines, a):
    """Без Whisper: строки по порядку раскладываются по долям, где звучит вокал (по вокальной дорожке). Паузы (соло, проигрыши)
    сохраняются. Это примерная разметка: проверьте и поправьте начало строк вручную, если надо."""
    if not lines or not a.get("vocal_beats"): return None
    res = fit_units(vocal_units(a), lines, a["period"])
    if not res: return None
    return [{"t0": round(s, 2), "t1": round(e, 2), "src": "vocal", "match": 0.0} for s, e in res], 0.0

def refine_gaps_with_vocal(stc, a):
    """После Whisper: строки, где не совпало ни одного слова, ставим на фразы вокала в паузе между соседними строками."""
    L = stc["lines"]; i = 0
    while i < len(L):
        if L[i]["src"] != "interp": i += 1; continue
        j = i
        while j < len(L) and L[j]["src"] == "interp": j += 1
        lo = L[i - 1]["t1"] + 0.05 if i > 0 else 0.0; hi = L[j]["t0"] - 0.05 if j < len(L) else a.get("duration", 1e9)
        res = fit_units(vocal_units(a, lo, hi), L[i:j], a["period"])
        if res:
            for l, (s, e) in zip(L[i:j], res): l.update(t0=round(s, 2), t1=round(e, 2), src="vocal")
        i = j

def structure_timing(stc, a, duration):
    """Секции по времени: начало = первая строка (с привязкой к такту), секции без строк (соло, интро) — в паузах между ними."""
    secs, lines = stc["sections"], stc["lines"]; bar, tf = a["bar"], a["t_first"]
    snap = lambda t: max(0.0, tf + math.floor((t - tf + 0.15 * bar) / bar) * bar) if t > tf else 0.0      # к такту, в котором начинается строка
    snap_up = lambda t: max(0.0, tf + math.ceil((t - tf - 0.25 * bar) / bar) * bar)                       # к первому такту после конца строк
    starts = [None] * len(secs)
    for j, sc in enumerate(secs):
        tl = [lines[i]["t0"] for i in sc["lines"] if lines[i].get("t0") is not None]
        if tl: starts[j] = snap(min(tl))
    j = 0
    while j < len(secs):                                         # пустые секции делят паузу между соседями поровну
        if starts[j] is not None: j += 1; continue
        k = j
        while k < len(secs) and starts[k] is None: k += 1
        prev_end = max([lines[i]["t1"] for i in secs[j - 1]["lines"]] or [starts[j - 1] or 0.0]) if j > 0 else 0.0
        nxt = starts[k] if k < len(secs) else duration
        a0 = 0.0 if j == 0 else snap_up(prev_end); a0 = min(a0, nxt)
        for q in range(k - j): starts[j + q] = round(a0 + (nxt - a0) * q / (k - j), 3)
        j = k
    starts[0] = 0.0                                              # песня целиком покрыта секциями
    for j in range(1, len(starts)): starts[j] = max(starts[j], starts[j - 1])
    for j, sc in enumerate(secs):
        sc["t0"] = round(starts[j], 3); sc["t1"] = round(starts[j + 1] if j + 1 < len(secs) else duration, 3)

def build_structure(song, method="auto"):
    """Разбор текста + время строк. method: auto (Whisper-слова, если есть, иначе вокал), whisper, vocal."""
    stc = parse_lyrics(song.get("lyrics_text"))
    a = song.get("analysis") or {}; stc.update({"timed": False, "method": "none", "match": 0.0, "when": now()})
    if not stc["lines"] or not a: return stc
    res = None
    if method in ("auto", "whisper") and song.get("words"): res = align_lines_words(stc["lines"], song["words"]); stc["method"] = "whisper"
    if res is None and method in ("auto", "vocal"): res = align_lines_vocal(stc["lines"], a); stc["method"] = "vocal"
    if res is None: stc["method"] = "none"; return stc
    tm, stc["match"] = res[0], round(res[1], 2)
    for l, t in zip(stc["lines"], tm): l.update(t)
    if stc["method"] == "whisper" and a.get("vocal_beats"): refine_gaps_with_vocal(stc, a)
    for k, t0 in (song.get("lyrics_fix") or {}).items():          # ручные правки начала строк
        k = int(k)
        if 0 <= k < len(stc["lines"]):
            l = stc["lines"][k]; d = max(l["t1"] - l["t0"], 0.6); l["t0"] = round(float(t0), 2); l["t1"] = round(float(t0) + d, 2); l["src"] = "manual"
    for i in range(len(stc["lines"]) - 1):                        # строка не заходит на следующую
        l, n = stc["lines"][i], stc["lines"][i + 1]
        if l["t1"] > n["t0"] and n["t0"] > l["t0"]: l["t1"] = round(n["t0"] - 0.05, 2)
    structure_timing(stc, a, a.get("duration") or stc["lines"][-1]["t1"] + 5)
    stc["timed"] = True
    return stc

def song_structure(song):
    stc = (song or {}).get("structure")
    return stc if stc and stc.get("timed") else None

def default_voice_map(project, ms, voices):
    """Голос из текста -> участник (1..6). Имя персонажа = метка; female/male — по местоимению солиста (she/he) по порядку."""
    sing = singer_idx(ms); out = {}; used = set()
    for v in voices:
        i = next((i for i in sing if ms[i]["char"]["name"].strip().lower() == v), None)
        if i is not None: out[v] = str(i + 1); used.add(i)
    for v, pr in (("female", "she"), ("male", "he")):
        if v in voices and v not in out:
            i = next((i for i in sing if i not in used and ms[i]["char"].get("pron", "she") == pr), None)
            if i is not None: out[v] = str(i + 1); used.add(i)
    for v in voices:                                              # остальные метки — оставшимся солистам по порядку
        if v not in out:
            i = next((i for i in sing if i not in used), None)
            if i is not None: out[v] = str(i + 1); used.add(i)
    return out

def voice_map(project, ms, song):
    stc = song_structure(song); voices = stc["voices"] if stc else []
    vm = default_voice_map(project, ms, voices)
    for k, v in (project.get("voice_map") or {}).items():
        if k in voices and (v == "-" or (str(v).isdigit() and int(v) - 1 in singer_idx(ms))): vm[k] = str(v)
    return vm

def voice_members(voice, vm, sing):
    if not voice: return None
    mapped = [int(v) - 1 for v in vm.values() if str(v).isdigit()]
    if voice == "both": return sorted(set(mapped)) or list(sing)
    out = sorted({int(vm[v]) - 1 for v in voice.split("+") if str(vm.get(v, "")).isdigit()})
    if not out and all(vm.get(v) == "-" for v in voice.split("+")): return []
    return out or None

def slot_lines(project, song, slot):
    """Строки текста, звучащие в клипе (секунды от начала клипа). None — у песни нет размеченного текста."""
    stc = song_structure(song)
    if not stc: return None
    clip = clip_info(project, song)["seconds"]; s0 = slot["start"]; s1 = s0 + clip; out = []
    for i, l in enumerate(stc["lines"]):
        a, b = max(l["t0"], s0), min(l["t1"], s1)
        if b - a >= min(0.5, 0.4 * max(l["t1"] - l["t0"], 0.1)):
            out.append({"i": i, "voice": l["voice"], "text": l["text"], "backing": bool(l.get("backing")), "s": round(a - s0, 2), "e": round(b - s0, 2)})
    return out

def slot_parts(project, song, slot, ms):
    lines = slot_lines(project, song, slot)
    if lines is None: return None
    sing = singer_idx(ms); vm = voice_map(project, ms, song); out = []
    for l in lines:
        who = voice_members(l["voice"], vm, sing)
        out.append(dict(l, who=sing[:1] if who is None else who))
    return [p for p in out if p["who"] or p["backing"]]

def slot_section(project, song, slot):
    """(ключ, секция) с наибольшим перекрытием клипа. Секции — из текста песни или, без него, части по энергии."""
    secs = song_sections(project, song)
    if not secs: return None, None
    clip = clip_info(project, song)["seconds"]; s0, s1 = slot["start"], slot["start"] + clip
    best = max(secs, key=lambda x: (min(x["t1"], s1) - max(x["t0"], s0), -x["t0"]))
    return best["key"], best

def song_sections(project, song):
    stc = song_structure(song)
    if stc:
        return [{"key": str(j), "name": sc["name"], "kind": sc["kind"], "t0": sc["t0"], "t1": sc["t1"], "voice": sc.get("voice", ""),
                 "lines": [{"text": stc["lines"][i]["text"], "voice": stc["lines"][i]["voice"]} for i in sc["lines"]]} for j, sc in enumerate(stc["sections"])]
    a = (song or {}).get("analysis")
    if not a: return []
    bars = int(project.get("bars") or 4); E = a["energy"]; n = len(E) // bars; out = []
    lvl = lambda m: "low" if m < 4 else ("high" if m >= 6.5 else "med")
    for k in range(n):
        c = lvl(sum(E[k * bars:(k + 1) * bars]) / bars); t0 = a["t_first"] + k * bars * a["bar"]
        if out and out[-1]["_c"] == c: out[-1]["t1"] = round(t0 + bars * a["bar"], 3); continue
        out.append({"_c": c, "t0": round(t0 if out else 0.0, 3), "t1": round(t0 + bars * a["bar"], 3)})
    if out: out[-1]["t1"] = a["duration"]
    word = {"low": "quiet", "med": "medium", "high": "loud"}; kind = {"low": "verse", "med": "verse", "high": "chorus"}
    return [{"key": f"e{j}", "name": f"Part {j + 1} ({word[x['_c']]})", "kind": kind[x["_c"]], "t0": x["t0"], "t1": x["t1"], "voice": "", "lines": []} for j, x in enumerate(out)]

# ----------------------------------------------------------------------------- план
def build_slots(song, bars_per_clip=4):
    a = song["analysis"]; bar, t0, E = a["bar"], a["t_first"], a["energy"]
    out = []
    for k in range(len(E) // bars_per_clip):
        b0 = k * bars_per_clip; es = E[b0:b0 + bars_per_clip]
        prev = E[b0 - 1] if b0 > 0 else None
        cand = []
        for j in range(bars_per_clip):
            before = prev if j == 0 else es[j - 1]
            if before is not None: cand.append((abs(es[j] - before), j, es[j] - before))
        ev = None
        if cand:
            m = max(cand)
            if m[0] >= 3: ev = f"{'drop' if m[2] > 0 else 'out'}@{m[1]}"
        mean = sum(es) / len(es)
        out.append({"n": k + 1, "start": round(t0 + k * bars_per_clip * bar, 3), "bars": [b0 + 1, b0 + bars_per_clip], "energy": round(mean, 1),
                    "cls": "low" if mean < 4 else ("high" if mean >= 6.5 else "med"), "event": ev, "template": None, "override": "", "focus": 1, "done": False, "files": []})
    return out

def members(project):
    out = []
    for m in project.get("cast", []):
        ch = find("characters", m.get("char_id")); ins = find("instruments", m.get("instr_id"))
        if ch and ins: out.append({"char": cast_look(ch, m), "instr": ins, "sings": bool(m.get("sings") or ins.get("vocal"))})
    return out

def cast_look(ch, m):
    """5.2: образ участника для этого проекта — своя основная картинка (наряд, свет) и/или описание. Лицо (img_face) остаётся из карточки
    персонажа, поэтому он узнаваем во всех клипах. Карточка в библиотеке не меняется (возвращается копия)."""
    img, desc = (m.get("look_img") or "").strip(), (m.get("look_desc") or "").strip()
    if not (img or desc): return ch
    ch = dict(ch)
    if img: ch["img_main"] = img
    if desc: ch["desc"] = desc
    return ch

def build_refs(project, scene_id=None):
    """Порядок картинок = нумерация <Picture n>: основные картинки участников, затем лица/фулл-боди, затем сцена
    (сцена клипа: у сюжетных кадров — своя, из раскадровки)."""
    ms = members(project); refs = []
    for i, m in enumerate(ms): refs.append({"role": "main", "member": i, "kind": "chars", "file": m["char"].get("img_main", ""), "label": m["char"]["name"] + tx(" (основной)")})
    for i, m in enumerate(ms):
        if m["char"].get("img_face"): refs.append({"role": "face", "member": i, "kind": "chars", "file": m["char"]["img_face"], "label": m["char"]["name"] + tx(" (лицо/фулл-боди)")})
    sc = find("scenes", scene_id or project.get("scene_id"))
    if sc and sc.get("img"): refs.append({"role": "scene", "member": None, "kind": "scenes", "file": sc["img"], "label": tx("сцена: ") + sc["name"]})
    for n, r in enumerate(refs, 1): r["n"] = n
    return refs

def allowed_templates(project, focus_char):
    ms = members(project); N = len(ms); NS = len(singer_idx(ms)); out = []
    for t in TEMPLATES:
        lo, hi = t.get("members", (1, 1))
        ok = (t["group_ok"] and lo <= N <= hi) if hi > 1 else (lo <= N <= hi if N == 1 else t["group_ok"])
        if t.get("vocal") and NS < t.get("min_singers", 1): ok = False
        if ok and all(focus_char.get(r) for r in t["requires"]): out.append(t)
    return out

def auto_pick(slots, project, seed, avoid=6):
    rnd = random.Random(seed); used = []; prev_end = None; ms = members(project); N = len(ms)
    song = find("songs", project.get("song_id")); project = dict(project, slots=slots)
    for s in slots:
        s["focus"] = (s["n"] - 1) % N + 1 if N else 1
        vox = slot_vox(project, song, s); sing, _, parts = sing_plan(project, s, ms, vox, song)
        if project.get("closeup_only") and ms:                     # 5.2: только крупные планы (лицо, глаза, губы, руки)
            if sing: s["focus"] = sing[0] + 1
            fc = ms[s["focus"] - 1]["char"]
            cu = [t for t in TEMPLATES if t.get("closeup") and all(fc.get(r) for r in t["requires"])]
            if sing:                                               # поют: в основном планы с ртом в кадре, иногда глаза/руки (голос за кадром)
                pool = [t for t in cu if t["sing_ok"]] if rnd.random() < 0.8 else [t for t in cu if not t["sing_ok"]]
            else: pool = cu
            ev = s["event"] or ""
            if ev.startswith("drop"): pool = [t for t in cu if t["id"] in ("cu_cut3", "cu_headlock")] or pool
            pool = pool or cu
            c = [t for t in pool if s["cls"] in t["energy"]] or pool
            fresh = [t for t in c if t["id"] not in used[-3:]] or c
            nodup = [t for t in fresh if t["start"] != prev_end] or fresh
            pick = rnd.choice(nodup); s["template"] = pick["id"]; used.append(pick["id"]); prev_end = pick["end"]; continue
        if sing:                                                    # вокальный клип: фокус на солиста, шаблоны с пением
            s["focus"] = sing[0] + 1
            pool = [t for t in allowed_templates(project, ms[sing[0]]["char"]) if t.get("vocal")]
            turns = len({tuple(p["who"]) for p in (parts or []) if len(p["who"]) == 1}) >= 2      # солисты поют по очереди (по тексту песни)
            lines_pool = [t for t in pool if t["id"] in ("gv_lines", "gv_call")]
            pool = [t for t in pool if t["id"] not in ("gv_lines", "gv_call")]
            if turns and lines_pool:
                r = rnd.random()
                if r < 0.55: pool = [t for t in lines_pool if t["id"] == "gv_lines"] or lines_pool
                elif r < 0.8: pool = [t for t in lines_pool if t["id"] == "gv_call"] or lines_pool
            if len(sing) < 2: pool = [t for t in pool if t["id"] != "gv_duet"]
            elif any(t["id"] == "gv_duet" for t in pool) and not turns and rnd.random() < 0.5: pool = [t for t in pool if t["id"] == "gv_duet"]
            c = [t for t in pool if s["cls"] in t["energy"]] or pool
            fresh = [t for t in c if t["id"] not in used[-3:]] or c
            nodup = [t for t in fresh if t["start"] != prev_end] or fresh
            if nodup:
                pick = rnd.choice(nodup); s["template"] = pick["id"]; used.append(pick["id"]); prev_end = pick["end"]; continue
        pool = [t for t in allowed_templates(project, ms[s["focus"] - 1]["char"] if ms else {}) if not t.get("vocal") and t["mode"] != "story" and not t.get("closeup")]
        ev = s["event"]
        c = [t for t in pool if t["event"] == ev] if ev else []
        if not c: c = [t for t in pool if t["event"] is None and s["cls"] in t["energy"]]
        if not c: c = [t for t in pool if t["event"] is None]
        if not c: c = pool
        fresh = [t for t in c if t["id"] not in used[-avoid:]] or c
        nodup = [t for t in fresh if t["start"] != prev_end] or fresh
        pick = rnd.choice(nodup); s["template"] = pick["id"]; used.append(pick["id"]); prev_end = pick["end"]
    return slots

def fmt(x): return f"{x:.1f}"
def valid_frames(sec, fps=24):
    """Допустимая длина клипа H3: 17k+5 кадров. Берём ближайшую к длине слота."""
    return min((abs((17 * k + 5) / fps - sec), 17 * k + 5) for k in range(1, 40))[1]
def clip_info(project, song=None):
    song = song or find("songs", project.get("song_id")); bars = int(project.get("bars") or 4); bar = song["analysis"]["bar"]
    slot = bars * bar; fr = valid_frames(slot)
    return {"bars": bars, "slot": slot, "frames": fr, "seconds": fr / 24.0, "gap": slot - fr / 24.0}
PRON = {"she": ("she", "her", "her"), "he": ("he", "him", "his")}
NUMW = ["zero", "one", "two", "three", "four", "five", "six", "seven"]
def expand(s, tok):
    for _ in range(5):
        s2 = re.sub(r"\{(\w+)\}", lambda m: str(tok.get(m.group(1), m.group(0))), s)
        if s2 == s: break
        s = s2
    return s
def join_names(l): return l[0] if len(l) == 1 else (", ".join(l[:-1]) + " and " + l[-1] if l else "")

def member_tokens(m, face_n):
    ch, ins = m["char"], m["instr"]; pr = PRON[ch.get("pron", "she")]
    foots = ch.get("footwear") or "boots"
    t = {"C": ch["name"], "S": pr[0], "O": pr[1], "P": pr[2], "Sc": pr[0].capitalize(), "Oc": pr[1].capitalize(), "Pc": pr[2].capitalize(), "FOOT": foots[:-1] if foots.endswith("s") else foots, "FOOTS": foots}
    t.update({"PLAYS": ins["plays"], "HOLD": ins["hold"], "LOOKDOWN": ins["lookdown"], "RH_CLOSE": ins["rh_close"], "LH_CLOSE": ins["lh_close"],
              "FEAT_CLOSE": ch.get("feat_close", ""), "FEAT_FLOW": ch.get("feat_flow", ""), "FLOW": ch.get("feat_flow") or f"{pr[2]} clothes moving lightly",
              "FACEREF": f", using the face design from <Picture {face_n}>" if face_n else ""})
    for k in ("PLAYS", "HOLD", "LOOKDOWN", "RH_CLOSE", "LH_CLOSE", "FEAT_CLOSE", "FEAT_FLOW", "FLOW"): t[k] = expand(t[k], t)
    t["TECH"] = expand(ins["technique"], t); t["DESC"] = ch["desc"]; t["IDESC"] = ins["desc"]; t["NEG"] = ins.get("negatives", "")
    if m.get("sings"):                                              # солист: как он поёт (с микрофоном в руке или у стойки)
        if ins.get("nomic"):                                        # 5.2: голос без микрофона — просто поёт, руки свободны
            t["SINGS"] = "sings"; t["PLAYS_SING"] = "sings"; t["MICFACE"] = ""
        elif ins.get("vocal"):
            t["SINGS"] = expand("sings into the handheld microphone held in {P} right hand", t); t["PLAYS_SING"] = "sings into the handheld microphone"
            t["MICFACE"] = expand(", the handheld microphone just below {P} chin", t)
        else:
            t["SINGS"] = expand("sings into " + VOCAL_MIC_STAND + ", still playing {HOLD}", t); t["PLAYS_SING"] = expand("{PLAYS} and sings into " + VOCAL_MIC_STAND, t)
            t["MICFACE"] = expand(", the microphone on its stand just in front of {P} mouth", t); t["IDESC"] = ins["desc"] + " and " + expand(VOCAL_MIC_STAND, t)
    return t

def sing_ranges(iv):
    return ", ".join(f"{fmt(s)}-{fmt(e)} s" for s, e in iv)

PERSON_ONLY = ("From every character picture take only the person, their outfit and instrument: "
               "the plain grey studio backdrop or any other background in those pictures is never part of the scene. "
               "A character picture may be a reference sheet with a full-body view and a face close-up of the same person: "
               "use both views for that one person and never reproduce the panels, their layout or borders.")

def compose(project, slot):
    if slot.get("override"): return slot["override"]
    ms = members(project); song = find("songs", project.get("song_id")); scene = find("scenes", project.get("scene_id")); tpl = TPL.get(slot.get("template"))
    if not (ms and song and song.get("analysis") and scene and tpl): return ""
    if tpl["mode"] == "story": return compose_story(project, slot, ms, song, tpl)
    N = len(ms); st = DB["settings"]; refs = build_refs(project)
    main_n = {r["member"]: r["n"] for r in refs if r["role"] == "main"}; face_n = {r["member"]: r["n"] for r in refs if r["role"] == "face"}
    scene_n = next((r["n"] for r in refs if r["role"] == "scene"), None); ref = f"<Picture {scene_n}>" if scene_n else ""
    focus = min(max(int(slot.get("focus") or 1), 1), N) - 1
    vox = slot_vox(project, song, slot); sing, whole, lparts = sing_plan(project, slot, ms, vox, song)
    if tpl.get("vocal") and not sing and singer_idx(ms) and str(slot.get("singer") or "") != "none":          # вокальный шаблон выбран вручную, а вокал не найден: поёт весь клип
        si = singer_idx(ms); sing, whole, lparts = ([focus] if focus in si else si[:1]), True, None
    group_shot = tpl.get("members", (1, 1))[1] > 1
    if (tpl.get("vocal") or tpl.get("sing_ok")) and not group_shot and sing and focus not in sing: focus = sing[0]
    MT = [member_tokens(dict(m), face_n.get(i)) for i, m in enumerate(ms)]
    for i in sing: MT[i]["PLAYS"] = MT[i]["PLAYS_SING"]
    bar = song["analysis"]["bar"]; clip = clip_info(project, song)["seconds"]; beat = bar / 4
    snap = lambda x: round(x / beat) * beat
    tok = dict(MT[focus])
    for i, t in enumerate(MT, 1):
        for k, v in t.items(): tok[f"{k}{i}"] = v
    for k, v in MT[focus].items(): tok["F_" + k] = v
    vi = sing[0] if sing else focus
    for k, v in MT[vi].items(): tok["V_" + k] = v
    names = [t["C"] for t in MT]; others = [t["C"] for i, t in enumerate(MT) if i != focus]
    rest = [MT[i] for i in range(N) if i not in sing]
    tok.update({"LOCN": scene["noun"] + (f" from {ref}" if ref else ""), "AMBIENT": scene["ambient"], "GROUND": scene["ground"],
                "b1": fmt(snap(clip / 4)), "b2": fmt(snap(clip / 2)), "b3": fmt(snap(3 * clip / 4)), "bar1": fmt(bar), "bar2": fmt(2 * bar), "bar3": fmt(3 * bar), "end": fmt(clip - 0.025), "ALL": join_names(names),
                "ALL_PLAY": join_names([f'{t["C"]} {t["PLAYS"]}' for t in MT]), "OTHERS": join_names(others), "N": NUMW[min(N, 7)],
                "V_ALL": join_names([MT[i]["C"] for i in sing]), "V_ALL_SINGS": join_names([f'{MT[i]["C"]} {MT[i].get("SINGS", "sings")}' for i in sing]),
                "OTHERS_PLAY": join_names([f'{t["C"]} {t["PLAYS"]}' for i, t in enumerate(MT) if i != vi]),
                "REST_BEHIND": (" Behind them, " + join_names([f'{t["C"]} {t["PLAYS"]}' for t in rest]) + ".") if rest else ""})
    if tpl.get("vocal") and group_shot: tok["OTHERS"] = join_names([t["C"] for i, t in enumerate(MT) if i != vi])
    if "{LINE_SHOTS}" in tpl["body"]: tok["LINE_SHOTS"] = line_shots(MT, sing, lparts, clip, snap, tok)
    body = expand(tpl["body"], tok); style = project.get("style") or st["style"]
    loc_lock = f"Lock the location{' to ' + ref if ref else ''}: keep the same set, lights and layout of the place; the camera may move anywhere within it. Lock the style: {style}. "
    if tpl["mode"] != "env":   # крупные планы: фон за лицом — всегда сцена, а не серый фон с референсов
        loc_lock += f"Even in close-ups the background behind every face stays {tok['LOCN']}, softly out of focus with its lights, never a plain grey studio backdrop. "
    if tpl["mode"] == "env":
        head = (f"Use {ref} as the exact location anchor: {scene['desc']}. " if ref else f"The location: {scene['desc']}. ") + "Use <Audio 1> as the exact timeline for all motion and light."
        parts = [head, body, loc_lock + "No characters, no people, no vehicles, no text, no logos, no environmental morphing."]
    else:
        if N == 1:
            t0 = MT[0]; head = f"Use <Picture 1> as the exact identity, wardrobe and instrument anchor: {t0['C']}, {t0['DESC']}, with {t0['IDESC']}. {PERSON_ONLY}"
        else:
            head = " ".join(f"Use <Picture {main_n[i]}> as the exact identity, wardrobe and instrument anchor for {t['C']}: {t['DESC']}, with {t['IDESC']}." for i, t in enumerate(MT)) + " " + PERSON_ONLY
        for i, t in enumerate(MT):
            if face_n.get(i): head += f" Use <Picture {face_n[i]}> only as the face and full-body design reference for {t['C']} (it may be a multi-panel sheet: do not reproduce its layout or borders)."
        head += (f" Use {ref} as the exact location anchor: {scene['desc']}." if ref else f" The location: {scene['desc']}.")
        if N > 1: head += " Every member keeps their own identity and plays only their own instrument; instruments and faces are never swapped."
        head += " Use <Audio 1> as the exact performance timeline."
        by_lines = "{LINE_SHOTS}" in tpl["body"] and bool(sing)          # дуэт по репликам: в кадре только поющие, по очереди
        in_frame = sorted(sing) if by_lines else (list(range(N)) if group_shot else [focus])
        singing = [i for i in sing if i in in_frame]
        if singing:
            lips = vocal_lips(MT, singing, [i for i in in_frame if i not in singing], vox, whole, clip, slot.get("lyrics"), project, lparts)
            body = body.replace("closed-lip ", "").replace(", lips not forming words", "")
        else:
            lips = f"{MT[focus]['Pc']} lips stay closed for every frame, no singing." if N == 1 else "Everyone's lips stay closed for every frame, no singing."
        if tpl.get("mouth"): lips = expand(tpl["mouth"], MT[focus])       # 5.2: рта нет в кадре (глаза, руки) — липсинк не нужен
        parts = [head]
        if tpl["mode"] in ("hands", "sing"):
            if N == 1 or not group_shot: parts.append(MT[focus]["TECH"])
            elif by_lines: parts.append("Playing technique (always, per musician): " + " ".join((lambda x: x[:1].upper() + x[1:])(MT[i]["TECH"].replace("Playing technique (always): ", "")) for i in in_frame))
            else: parts.append("Playing technique (always, per musician): " + " ".join((lambda x: x[:1].upper() + x[1:])(t["TECH"].replace("Playing technique (always): ", "")) for t in MT))
        if N > 1 and not group_shot: parts.append(f"Only {MT[focus]['C']} is in frame; {join_names(others)} {'is' if len(others) == 1 else 'are'} off-screen.")
        if by_lines and len(in_frame) < N:
            off = [MT[i]["C"] for i in range(N) if i not in in_frame]
            parts.append(f"Only {join_names([MT[i]['C'] for i in in_frame])} appear in this clip, in the shots described below; {join_names(off)} {'is' if len(off) == 1 else 'are'} off-screen.")
        parts += [lips, body]
        negs = []
        for t in ([MT[i] for i in in_frame] if by_lines else (MT if group_shot else [MT[focus]])):
            for x in [n.strip() for n in t["NEG"].split(",") if n.strip()]:
                if x not in negs: negs.append(x)
        extra_neg = "no extra band members, no missing band members, no swapped instruments, " if group_shot and N > 1 and not by_lines else ("no swapped instruments, " if by_lines else "")
        if singing and N > 1: extra_neg += "no singing by the other members, "
        if tpl.get("closeup") or project.get("closeup_only"): extra_neg = CLOSEUP_NEG + extra_neg
        parts.append(loc_lock + f"No extra characters, no extra hands, no extra fingers, no instrument morphing, {extra_neg}{', '.join(negs) + ', ' if negs else ''}no text, no logos, no environmental morphing.")
    if (slot.get("direction") or "").strip():          # режиссёрская заметка клипа: перед строкой Lock
        parts.insert(len(parts) - 1, "Director's notes for this clip (follow them exactly): " + slot["direction"].strip())
    if project.get("extra"): parts.append(project["extra"])
    return expand("\n".join(parts), tok)

def merge_iv(iv, gap=0.3):
    out = []
    for a, b in sorted(iv):
        if out and a - out[-1][1] <= gap: out[-1][1] = max(out[-1][1], b)
        else: out.append([a, b])
    return out

def vocal_lips(MT, singing, silent, vox, whole, clip, lyrics, project, parts=None):
    """Липсинк солиста(ов): кто поёт, в какие секунды клипа, рот закрыт в паузах и у остальных.
    parts (режим «по тексту песни»): у каждого солиста свои секунды, чужой голос за кадром — рот закрыт."""
    if parts: return vocal_lips_parts(MT, singing, silent, clip, lyrics, parts)
    nm = join_names([MT[i]["C"] for i in singing]); one = len(singing) == 1
    pos = MT[singing[0]]["P"] if one else "their"; sub = MT[singing[0]]["S"] if one else "they"
    iv = vox["intervals"]; covered = sum(e - s for s, e in iv)
    full = whole or not iv or covered >= 0.9 * clip
    sync = (f"{nm} {'sings' if one else 'sing together in unison'} the exact supplied vocal of <Audio 1> with precise, natural lip synchronization: "
            f"the mouth opens and closes exactly with every sung syllable, the lips and jaw shape each vowel, a breath is taken in the short pauses, and the face shows the emotion of the singing.")
    voice = f"{nm}'s voice" if one else f"the voices of {nm}"
    if full: out = f"The vocal in <Audio 1> is {voice} for the whole clip. " + sync
    else:
        out = (f"The vocal in <Audio 1> is {voice} and is heard only at {sing_ranges(iv)}. During these moments {sync} "
               f"At every other moment {pos} lips stay completely closed and {sub} only {'moves' if one else 'move'} with the music.")
    if (lyrics or "").strip(): out += ' The sung words are: "' + lyrics.strip().replace('"', "'") + '".'
    if silent:
        sn = [MT[i]["C"] for i in silent]
        out += f" {join_names(sn)} {'does' if len(sn) == 1 else 'do'} not sing: {'their' if len(sn) > 1 else MT[silent[0]]['P']} lips stay closed for every frame."
    return out

def vocal_lips_parts(MT, singing, silent, clip, lyrics, parts):
    per = {i: merge_iv([[p["s"], p["e"]] for p in parts if i in p["who"]]) for i in singing}
    now = [i for i in singing if per[i]]
    off = merge_iv([[p["s"], p["e"]] for p in parts if not any(i in singing for i in p["who"])])
    names = lambda ix: join_names([MT[i]["C"] for i in ix])
    if not now:
        out = f"{names(singing)} {'does' if len(singing) == 1 else 'do'} not sing in this clip: {'their' if len(singing) > 1 else MT[singing[0]]['P']} lips stay closed for every frame."
        if off: out += f" The voice heard in <Audio 1> at {sing_ranges(off)} belongs to someone off-screen."
    else:
        one = len(now) == 1; m = MT[now[0]]
        sync = ("the mouth opens and closes exactly with every sung syllable, the lips and jaw shape each vowel, a breath is taken in the short pauses, "
                "and the face shows the emotion of the singing.")
        if one:
            iv = per[now[0]]; cov = sum(b - a for a, b in iv)
            if cov >= 0.9 * clip and not off: out = f"The vocal in <Audio 1> is {m['C']}'s voice for the whole clip. {m['C']} sings the exact supplied vocal of <Audio 1> with precise, natural lip synchronization: {sync}"
            else:
                out = (f"{m['C']}'s voice in <Audio 1> is heard only at {sing_ranges(iv)}. During these moments {m['C']} sings the exact supplied vocal with precise, "
                       f"natural lip synchronization: {sync} At every other moment {m['P']} lips stay completely closed and {m['S']} only moves with the music.")
        else:
            both = merge_iv([[max(a, c), min(b, d)] for x in now for y in now if x < y for a, b in per[x] for c, d in per[y] if min(b, d) - max(a, c) > 0.2])
            out = ("The vocals in <Audio 1> are sung in turns: " + "; ".join(f"{MT[i]['C']} sings at {sing_ranges(per[i])}" for i in now) + "."
                   + (f" They sing together at {sing_ranges(both)}." if both else "")
                   + f" Each singer sings only at their own moments, following the exact supplied vocal with precise, natural lip synchronization: {sync}"
                   " At every other moment each singer's lips stay completely closed and they only move with the music, listening to the other.")
        if off: whose = names(now) + ("'s" if one else ""); out += f" The voice heard at {sing_ranges(off)} belongs to someone off-screen: {whose} lips stay closed then."
    if (lyrics or "").strip(): out += ' The sung words are: "' + lyrics.strip().replace('"', "'") + '".'
    else:
        said = []
        for p in parts:
            w = [i for i in p["who"] if i in now]
            if not w or p["backing"]: continue
            if said and said[-1][0] == w: said[-1][1].append(p["text"].replace('"', "'"))
            else: said.append([w, [p["text"].replace('"', "'")]])
        if said: out += " The sung words, in order: " + "; ".join(f'{names(w)}{" together" if len(w) > 1 else ""}: "' + " / ".join(t) + '"' for w, t in said) + "."
    silent = [i for i in silent] + [i for i in singing if i not in now and now]
    if silent:
        sn = [MT[i]["C"] for i in silent]
        out += f" {join_names(sn)} {'does' if len(sn) == 1 else 'do'} not sing: {'their' if len(sn) > 1 else MT[silent[0]]['P']} lips stay closed for every frame."
    return out

def line_shots(MT, sing, parts, clip, snap, tok):
    """Шаблон «дуэт по репликам»: кадр меняется вместе с поющим (по времени строк), до 4 планов."""
    segs = []
    for p in sorted([p for p in (parts or []) if not p["backing"]], key=lambda p: p["s"]):
        w = tuple(sorted(p["who"]))
        if not w: continue
        if segs and segs[-1][0] == w: segs[-1][2] = max(segs[-1][2], p["e"])
        else: segs.append([w, p["s"], p["e"]])
    if len(segs) < 2:
        return expand(TPL["gv_call"]["body"], tok)
    def merge(k, into):
        a, b = segs[min(k, into)], segs[max(k, into)]
        a[0] = tuple(sorted(set(a[0]) | set(b[0]))) if a[0] != b[0] else a[0]; a[2] = max(a[2], b[2]); segs.pop(max(k, into))
    k = 0
    while k < len(segs) and len(segs) > 1:                       # слишком короткие реплики — к соседу
        if segs[k][2] - segs[k][1] < 1.2: merge(k, k - 1 if k > 0 else k + 1); k = max(k - 1, 0)
        else: k += 1
    while len(segs) > 4:
        k = min(range(len(segs)), key=lambda j: segs[j][2] - segs[j][1]); merge(k, k - 1 if k > 0 else k + 1)
    cuts = []
    for k in range(1, len(segs)):
        c = snap(segs[k][1] - 0.05)
        cuts.append(min(max(c, (cuts[-1] if cuts else 0) + 0.8), clip - 0.8))
    seen = {}; shots = []
    for k, (w, _, _) in enumerate(segs):
        t0 = 0.0 if k == 0 else cuts[k - 1]; t1 = clip - 0.025 if k == len(segs) - 1 else cuts[k]
        if len(w) == 1:
            m = MT[w[0]]; j = seen.get(w[0], 0); seen[w[0]] = j + 1
            txt = (f"close-up of {m['C']}'s face{m['FACEREF']}{m.get('MICFACE', '')}: {m['S']} sings {m['P']} line straight into the camera, eyes full of emotion" if j % 2 == 0 else
                   f"medium close-up of {m['C']}: {m['S']} {m.get('SINGS', 'sings')}, turning slightly toward the camera")
        else:
            txt = f"medium two-shot of {join_names([MT[i]['C'] for i in w])}: they sing this line together, turning toward each other, then look back at the camera"
        shots.append(f"[Shot {k + 1}, {fmt(t0)}-{fmt(t1)}s] " + (txt[:1].upper() + txt[1:] if k == 0 else "Hard cut to a " + txt) + ".")
    return " ".join(shots)

# ----------------------------------------------------------------------------- сюжетный режим: раскадровка по секциям песни
CAMERAS = {"wide": "Static wide establishing shot of the whole place; the camera slowly pushes in.",
           "push": "The camera pushes in slowly from a medium shot to a close-up.",
           "track": "A smooth tracking shot follows the characters as they move.",
           "arc": "The camera makes a slow arc of about 30 degrees around the characters.",
           "close": "Close-up on the faces with a shallow depth of field; the camera is almost still.",
           "crane": "A crane shot descends slowly from high above toward the characters.",
           "handheld": "Handheld camera with a slight natural shake, close to the action.",
           "pov": "Point-of-view shot through the eyes of one of the characters.",
           # 5.2: крупные планы для режима «только крупные» (и для любого сюжета)
           "eyes": "Extreme close-up of the eyes, framed from the brows to the bridge of the nose; the camera is almost still, extremely shallow depth of field.",
           "lips": "Extreme close-up of the lips and the chin, framed from just below the nose to the chin; extremely shallow depth of field.",
           "hands": "Extreme close-up of the hands and the wrists only; the face is out of frame; the camera follows the hands closely.",
           "profile": "Close-up of the face in profile against the dark, outlined by a cold rim light; the camera drifts slowly along the profile.",
           "headlock": "Head-mounted camera: the close-up face keeps exactly the same position and size in the frame while the world behind swings and rotates around it.",
           "macro": "Macro close-ups of details: skin, eyelashes, fingertips, fabric and light, with extremely shallow depth of field."}
CAMERA_AUTO = ["wide", "push", "track", "close", "arc"]
CAMERA_AUTO_CLOSE = ["close", "eyes", "headlock", "profile", "hands", "lips"]
CLOSE_CAMS = {"close", "eyes", "lips", "hands", "profile", "headlock", "macro"}
STORY_MIX_AUTO = {"intro": "story", "verse": "alternate", "prechorus": "performance", "chorus": "performance", "bridge": "story",
                  "breakdown": "performance", "solo": "performance", "outro": "story"}
PERSON_ONLY_STORY = ("From every character picture take only the person and their outfit: the background in those pictures is never part of the scene, "
                     "and nobody holds or plays a musical instrument in this shot unless the action below says so. A character picture may be a reference sheet "
                     "with a full-body view and a face close-up of the same person: use both views for that one person and never reproduce the panels, their layout or borders.")

def story_on(project): return bool((project.get("story") or {}).get("on"))
def story_beat(project, key): return ((project.get("story") or {}).get("beats") or {}).get(str(key)) or {}
def story_mix(beat, kind):
    m = beat.get("mix") or "auto"
    return STORY_MIX_AUTO.get(kind, "alternate") if m == "auto" else m

def apply_story(project, song, slots):
    """Сюжетный режим: клипы секции с действием в раскадровке становятся сюжетными кадрами (все, по очереди или ни одного)."""
    if not story_on(project): return
    q = dict(project, slots=slots); k_in = {}
    for s in slots:
        key, sec = slot_section(q, song, s)
        if key is None: continue
        s["section"] = key; b = story_beat(project, key)
        if not (b.get("action") or "").strip(): continue
        k = k_in.get(key, 0); k_in[key] = k + 1; mix = story_mix(b, sec["kind"])
        if mix == "story" or (mix == "alternate" and k % 2 == 0): s["template"] = "story"

def story_who(project, beat, ms, focus):
    out = []
    for w in beat.get("who") or []:
        try: i = int(w) - 1
        except (TypeError, ValueError): continue
        if 0 <= i < len(ms) and i not in out: out.append(i)
    if not out:                                                    # имена в тексте действия
        act = (beat.get("action") or "").lower()
        out = [i for i, m in enumerate(ms) if re.search(r"(?<!\w)" + re.escape(m["char"]["name"].lower()) + r"(?!\w)", act)]
    return sorted(out) or [focus]

def slot_scene_id(project, song, slot):
    if slot.get("template") != "story": return project.get("scene_id")
    key, _ = slot_section(project, song, slot)
    sid = story_beat(project, key).get("scene_id") if key is not None else None
    return sid if sid and find("scenes", sid) else project.get("scene_id")

def story_index(project, song, slot):
    """Номер сюжетного кадра внутри секции и сколько их всего (чтобы действие развивалось, а не повторялось)."""
    key, _ = slot_section(project, song, slot); same = []
    for s in project.get("slots", []):
        if s.get("template") == "story" and slot_section(project, song, s)[0] == key: same.append(s["n"])
    return (same.index(slot["n"]) if slot["n"] in same else 0), max(len(same), 1)

def story_moment(action, k, K):
    """5.2: действие секции делится между её клипами, чтобы клипы не повторяли одно и то же.
    «A | B | C» — явные моменты по клипам; иначе предложения раздаются по клипам по порядку."""
    if K <= 1 or not action or "[Shot" in action: return action, False
    if "|" in action:
        parts = [x.strip() for x in action.split("|") if x.strip()]
    else:
        parts = [x.strip() for x in re.split(r"(?<=[.!?])\s+", action) if x.strip()]
    n = len(parts)
    if n <= 1: return action, False
    if n >= K: return " ".join(parts[k * n // K:(k + 1) * n // K]), False
    i = k * n // K
    return parts[i], (k > 0 and (k - 1) * n // K == i)          # второй клип на то же предложение — пометка «повтор»

def story_singers(project, slot, song, ms, sing):
    """Кто из поющих реально поёт в сюжетном кадре: в кадре и (раскадровка разрешает петь или момент помечен «[lips]»). Те же правила, что в compose_story."""
    if not ms: return []
    key, _ = slot_section(project, song, slot); beat = story_beat(project, key) if key is not None else {}
    focus = min(max(int(slot.get("focus") or 1), 1), len(ms)) - 1; who = story_who(project, beat, ms, focus)
    if not beat.get("sing", True):
        k, K = story_index(project, song, slot); action, _ = story_moment((beat.get("action") or "").strip(), k, K)
        mc = re.match(r"\s*\[(\w+)\]\s*", action)
        if not (mc and mc.group(1).lower() == "lips" and "lips" in CAMERAS): return []
    return [i for i in sing if i in who]

def compose_story(project, slot, ms, song, tpl):
    st = DB["settings"]; N = len(ms); key, sec = slot_section(project, song, slot); beat = story_beat(project, key) if key is not None else {}
    scene = find("scenes", slot_scene_id(project, song, slot)) or find("scenes", project.get("scene_id"))
    refs = build_refs(project, scene["id"])
    main_n = {r["member"]: r["n"] for r in refs if r["role"] == "main"}; face_n = {r["member"]: r["n"] for r in refs if r["role"] == "face"}
    scene_n = next((r["n"] for r in refs if r["role"] == "scene"), None); ref = f"<Picture {scene_n}>" if scene_n else ""
    focus = min(max(int(slot.get("focus") or 1), 1), N) - 1
    who = story_who(project, beat, ms, focus)
    vox = slot_vox(project, song, slot); sing, whole, parts = sing_plan(project, slot, ms, vox, song)
    MT = [member_tokens(dict(m), face_n.get(i)) for i, m in enumerate(ms)]
    clip = clip_info(project, song)["seconds"]; k, K = story_index(project, song, slot)
    tok = dict(MT[who[0]]); tok.update({"LOCN": scene["noun"] + (f" from {ref}" if ref else ""), "AMBIENT": scene["ambient"], "GROUND": scene["ground"], "end": fmt(clip - 0.025)})
    action = (beat.get("action") or "").strip() or expand("{C} stands alone in {LOCN}, lost in thought; {AMBIENT}.", tok)
    action, rep = story_moment(action, k, K)
    cam = beat.get("camera") or "auto"
    mc = re.match(r"\s*\[(\w+)\]\s*", action)                 # 5.2.1: «[lips] ...» — свой ракурс для этого момента
    if mc and mc.group(1).lower() in CAMERAS: cam, action, rep = mc.group(1).lower(), action[mc.end():], False
    moment_lips = bool(mc and cam == "lips")                       # момент «[lips]» поёт, даже если секция без липсинка
    if project.get("closeup_only") and cam not in CLOSE_CAMS: cam = "auto"          # 5.2: общие планы в режиме «только крупные» не берём
    if cam == "auto":
        cu = bool(project.get("closeup_only")); lst = CAMERA_AUTO_CLOSE if cu else CAMERA_AUTO
        cam = lst[(k + (int(slot["n"]) if cu else 0)) % len(lst)]          # крупные: сдвиг по номеру клипа, чтобы соседние секции не начинались одинаково
    elif rep and project.get("closeup_only"):
        cam = CAMERA_AUTO_CLOSE[(CAMERA_AUTO_CLOSE.index(cam) + 1) % len(CAMERA_AUTO_CLOSE)] if cam in CAMERA_AUTO_CLOSE else cam   # тот же момент ещё раз — хотя бы другим ракурсом
    singing = [i for i in sing if i in who] if (beat.get("sing", True) or moment_lips) else []
    if "[Shot" in action: body = action
    else:
        body = f"[Shot 1, 0-{fmt(clip - 0.025)}s] {CAMERAS.get(cam, '')} {action}".replace("  ", " ")
        if K > 1: body += f" This is moment {k + 1} of {K} of the same scene: continue the action naturally from the previous moment without repeating it."
    head = " ".join(f"Use <Picture {main_n[i]}> as the exact identity and wardrobe anchor for {t['C']}: {t['DESC']}." for i, t in enumerate(MT)) + " " + PERSON_ONLY_STORY
    for i, t in enumerate(MT):
        if face_n.get(i): head += f" Use <Picture {face_n[i]}> only as the face and full-body design reference for {t['C']} (it may be a multi-panel sheet: do not reproduce its layout or borders)."
    head += (f" Use {ref} as the exact location anchor: {scene['desc']}." if ref else f" The location: {scene['desc']}.") + " Use <Audio 1> as the exact timeline for all motion."
    parts_out = [head]
    off = [i for i in range(N) if i not in who]
    if off: parts_out.append(f"Only {join_names([MT[i]['C'] for i in who])} {'is' if len(who) == 1 else 'are'} in frame; {join_names([MT[i]['C'] for i in off])} {'is' if len(off) == 1 else 'are'} off-screen.")
    if singing:
        for i in singing: MT[i].setdefault("SINGS", "sings")
        parts_out.append(vocal_lips(MT, singing, [i for i in who if i not in singing], vox, whole, clip, slot.get("lyrics"), project, parts))
    else: parts_out.append(f"{MT[who[0]]['Pc']} lips stay closed for every frame, no singing." if len(who) == 1 else "Everyone's lips stay closed for every frame, no singing.")
    parts_out.append(body)
    style = project.get("style") or st["style"]
    lock = (f"Lock the location{' to ' + ref if ref else ''}: keep the same place, light and layout; the camera may move anywhere within it. Lock the style: {style}. "
            f"Even in close-ups the background behind every face stays {tok['LOCN']}, never a plain grey studio backdrop. "
            "No extra characters, no extra hands, no extra fingers, no musical instruments unless the action names one, " + (CLOSEUP_NEG if project.get("closeup_only") else "")
            + "no text, no logos, no environmental morphing.")
    parts_out.append(lock)
    if (slot.get("direction") or "").strip(): parts_out.insert(len(parts_out) - 1, "Director's notes for this clip (follow them exactly): " + slot["direction"].strip())
    if project.get("extra"): parts_out.append(project["extra"])
    return expand("\n".join(parts_out), tok)

def story_brief(project, song):
    """Задание для режиссёра (ИИ в чате или локальная LLM): песня по секциям, состав, места -> раскадровка JSON."""
    ms = members(project); secs = song_sections(project, song); clip = clip_info(project, song)["seconds"] if song.get("analysis") else 0
    vm = voice_map(project, ms, song) if ms else {}
    def who_sings(v):
        if not v: return ""
        ix = voice_members(v, vm, singer_idx(ms)) or []
        return join_names([ms[i]["char"]["name"] for i in ix]) or v
    L = ["You are the director of a music video. Write a storyboard for it: what happens on screen in every section of the song.", "",
         f"SONG: {song['name']}, {song['analysis']['bpm']} BPM, {song['analysis']['duration']:.0f} s. The video is made of {clip:.1f}-second AI-generated clips (MiniMax H3), each clip is one shot or a few hard cuts."]
    if (project.get("story") or {}).get("logline"): L.append("STORY IDEA FROM THE AUTHOR: " + project["story"]["logline"])
    L += ["", "CAST (use these names exactly):"]
    for i, m in enumerate(ms):
        L.append(f"- {m['char']['name']} ({m['char'].get('pron', 'she')}): {m['char']['desc']}. Plays: {m['instr']['plays']}." + (" Sings." if m.get("sings") else ""))
    L += ["", "LOCATIONS (use the id):"]
    for sc in DB["scenes"]: L.append(f"- {sc['id']}: {sc['name']} — {sc['desc']}")
    L += ["", "SECTIONS (index, name, time, number of clips, lyrics with who sings):"]
    for j, sc in enumerate(secs):
        n = max(int(round((sc["t1"] - sc["t0"]) / clip)) if clip else 1, 1)
        L.append(f"{j}. {sc['name']} [{sc['kind']}] {sc['t0']:.0f}-{sc['t1']:.0f} s, about {n} clip(s)")
        for l in sc["lines"]:
            w = who_sings(l["voice"]); L.append(f"     {w + ': ' if w else ''}{l['text']}")
    L += ["", "RULES:",
          "- For every section give: mix (\"story\" = only story shots, \"performance\" = the band playing, \"alternate\" = story and performance in turns, \"auto\"), who is in frame, location id, camera, sing, action.",
          "- action: 1-3 concrete visual sentences in English, present tense, what the camera sees: actions, gestures, light, weather. Use the character names exactly. "
          "No dialogue, no text on screen, no abstract words the camera cannot film. Do not describe singing or lip movement: the program adds lip-sync itself.",
          "- Keep the story readable: a beginning, a turn and an ending across the sections; quiet sections suit story, loud choruses suit performance.",
          *(["- CLOSE-UPS ONLY: the video never shows a wide or full-body shot. Every action is filmed as a close-up of a face, eyes, lips, hands, a profile or a detail. "
              "Write actions that read in a close-up: a glance, a breath, light moving across the skin, fingers touching something, hair moving."] if project.get("closeup_only") else []),
          ("- camera: one of auto, close, eyes, lips, hands, profile, headlock, macro." if project.get("closeup_only") else "- camera: one of auto, wide, push, track, arc, close, crane, handheld, pov."),
          "- sing: true if the singers in frame should lip-sync their lines in this section's story shots.",
          "- A section with several clips: split its action into moments with \" | \" (one moment per story clip, in order), so the clips continue the story instead of repeating it. A moment may start with its own camera in brackets, e.g. \"[lips] ...\".",
          "- Leave action empty for sections that should stay pure performance.", "",
          "Answer with JSON only, in this form:",
          '{"logline": "one sentence", "beats": [{"section": 0, "mix": "story", "who": ["Name"], "scene": "location id", "camera": "wide", "sing": false, "action": "..."}]}']
    return "\n".join(L)

def parse_storyboard(text, project, song):
    """JSON раскадровки (из чата или LLM) -> project['story']. Терпит ```json```, лишний текст вокруг, имена вместо номеров."""
    t = text or ""; a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a: raise ValueError(tx("В ответе нет JSON раскадровки"))
    try: data = json.loads(t[a:b + 1])
    except json.JSONDecodeError as e: raise ValueError(tx("JSON раскадровки не читается: {0}", e))
    beats_in = data.get("beats") if isinstance(data, dict) else data
    if not isinstance(beats_in, list): raise ValueError(tx("В JSON нет списка beats"))
    ms = members(project); secs = song_sections(project, song); out = {}
    for b in beats_in:
        if not isinstance(b, dict): continue
        sx = b.get("section"); j = None
        if isinstance(sx, int) or (isinstance(sx, str) and sx.strip().isdigit()): j = int(sx)
        elif isinstance(sx, str): j = next((k for k, sc in enumerate(secs) if sc["name"].strip().lower() == sx.strip().lower()), None)
        if j is None or not 0 <= j < len(secs): continue
        who = []
        for w in b.get("who") or []:
            i = next((i for i, m in enumerate(ms) if m["char"]["name"].strip().lower() == str(w).strip().lower()), None)
            if i is None and str(w).strip().isdigit(): i = int(str(w).strip()) - 1
            if i is not None and 0 <= i < len(ms) and str(i + 1) not in who: who.append(str(i + 1))
        sc = b.get("scene") or ""; sc = next((x["id"] for x in DB["scenes"] if x["id"] == sc or x["name"].strip().lower() == str(sc).strip().lower()), "")
        cam = str(b.get("camera") or "auto").strip().lower(); mix = str(b.get("mix") or "auto").strip().lower()
        out[secs[j]["key"]] = {"name": secs[j]["name"], "mix": mix if mix in ("auto", "story", "performance", "alternate") else "auto", "who": who, "scene_id": sc,
                               "camera": cam if cam == "auto" or cam in CAMERAS else "auto", "sing": bool(b.get("sing", True)), "action": str(b.get("action") or "").strip()}
    if not out: raise ValueError(tx("В раскадровке не нашлось ни одной секции песни"))
    return {"logline": str(data.get("logline") or "") if isinstance(data, dict) else "", "beats": out}

def llm_storyboard(brief):
    """Локальная LLM с OpenAI-совместимым API (KoboldCpp, LM Studio, Ollama, llama.cpp server): адрес и модель в настройках."""
    st = DB["settings"]; url = (st.get("llm_url") or "").strip().rstrip("/")
    if not url: raise ValueError(tx("Укажите адрес локальной LLM в настройках (например http://127.0.0.1:5001/v1)"))
    if not url.endswith("/chat/completions"): url += "/chat/completions"
    body = {"model": st.get("llm_model") or "local", "temperature": 0.8, "max_tokens": 4000,
            "messages": [{"role": "system", "content": "You are a creative, precise music video director. You answer with valid JSON only."}, {"role": "user", "content": brief}]}
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST"); req.add_header("Content-Type", "application/json")
    if (st.get("llm_key") or "").strip(): req.add_header("Authorization", "Bearer " + st["llm_key"].strip())
    log(tx("Раскадровка: спрашиваю локальную LLM ({0})...", url))
    try:
        with urllib.request.urlopen(req, timeout=900) as r: res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e: raise RuntimeError(tx("LLM ответила ошибкой: ") + e.read().decode("utf-8", "replace")[:400])
    except Exception as e: raise RuntimeError(tx("LLM недоступна: {0}", e))
    try: return res["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError): raise RuntimeError(tx("Непонятный ответ LLM: ") + json.dumps(res)[:300])

# ----------------------------------------------------------------------------- ComfyUI
HOST = None
def http(method, path, data=None, timeout=30, raw=None, headers=None):
    req = urllib.request.Request(HOST + path, method=method)
    body = raw
    if data is not None: body = json.dumps(data).encode("utf-8"); req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items(): req.add_header(k, v)
    with urllib.request.urlopen(req, body, timeout=timeout) as r: return json.loads(r.read().decode("utf-8") or "null")

def find_host(wait=False):
    global HOST
    t_wait = time.time(); told = False
    while True:
        for h in DB["settings"]["hosts"]:
            try: urllib.request.urlopen(h + "/system_stats", timeout=5).read(); HOST = h; return h
            except Exception: pass
        if not wait or JOB["stop"]: return None
        if not told and time.time() - t_wait > 300:
            told = True; notify("stall", tx("ComfyUI не отвечает больше 5 минут (отключение света или сбой?). Lily Cut ждёт и продолжит сама."))
        time.sleep(10)

def upload_comfy(path, name):
    boundary = uuid.uuid4().hex; data = open(path, "rb").read()
    def part(n, v): return (f'--{boundary}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n{v}\r\n').encode()
    body = part("type", "input") + part("overwrite", "true") + (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + data + f"\r\n--{boundary}--\r\n".encode()
    r = http("POST", "/upload/image", raw=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, timeout=300)
    return r.get("name", name) if isinstance(r, dict) else name

def api_nodes(wf):
    title = lambda n: (n.get("_meta") or {}).get("title", "")
    return {"loadimage": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "LoadImage"],
            "multiimg (Deno MiniMax H3 Multi Reference Image Loader)": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "DenoMiniMaxH3ReferenceImageLoader"],
            "loadaudio": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "LoadAudio"],
            "trim": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "TrimAudioDuration"],
            "prompt": [(i, title(n)) for i, n in wf.items() if DB["settings"]["prompt_title"].lower() in title(n).lower() and "value" in n.get("inputs", {})],
            "save": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "SaveVideo"],
            "noise": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "RandomNoise"],
            "duration": [(i, title(n)) for i, n in wf.items() if n.get("class_type") == "PrimitiveFloat" and "duration" in title(n).lower()]}

def patch_workflow(wf0, project, slot, prompt, image_names, audio_name, take=1, seed=None, mode=None, latent=None, save_latent=False):
    st = DB["settings"]; wf = copy.deepcopy(wf0); nd = api_nodes(wf)
    pn = [i for i, _ in nd["prompt"]]
    if len(pn) != 1: raise Fatal(tx("Нужна ровно одна нода промпта (в названии '{0}', с полем value), найдено: {1}", st['prompt_title'], pn))
    wf[pn[0]]["inputs"]["value"] = prompt
    mi = [str(st["multi_image_node_id"])] if st.get("multi_image_node_id") else [i for i, n in wf.items() if n.get("class_type") == "DenoMiniMaxH3ReferenceImageLoader"]
    if len(mi) > 1: raise RuntimeError(tx("Найдено несколько нод Deno Multi Reference Image Loader: {0}. Укажите нужный ID в настройках.", mi))
    if mi:                                       # одна нода на все картинки: список путей (относительно папки input) через перевод строки
        if mi[0] not in wf: raise RuntimeError(tx("Нода загрузчика картинок id={0} не найдена в workflow_api.json", mi[0]))
        wf[mi[0]]["inputs"]["image_paths"] = "\n".join(image_names); wf[mi[0]]["inputs"]["disabled_image_paths"] = ""
    else:
        ids = [str(i) for i in st["image_node_ids"]]
        if len(ids) < len(image_names): raise Fatal(tx("В настройках указано {0} нод LoadImage, а картинок {1}", len(ids), len(image_names)))
        for nid, nm in zip(ids, image_names): wf[nid]["inputs"]["image"] = nm
    la = [str(st["audio_node_id"])] if st.get("audio_node_id") else [i for i, _ in nd["loadaudio"]]
    if len(la) != 1 or la[0] not in wf: raise Fatal(tx("Нужна одна нода LoadAudio, найдено {0}: {1}. Укажите ID в настройках (нода LoadAudio песни).", len(la), la))
    wf[la[0]]["inputs"]["audio"] = audio_name
    tr = [str(st["trim_node_id"])] if st.get("trim_node_id") else [i for i, _ in nd["trim"]]
    if len(tr) != 1 or tr[0] not in wf: raise Fatal(tx("Нужна одна нода TrimAudioDuration, найдено {0}: {1}. Укажите ID в настройках.", len(tr), tr))
    wf[tr[0]]["inputs"]["start_index"] = slot["start"]; wf[tr[0]]["inputs"]["duration"] = clip_info(project)["seconds"]
    for i, _ in nd["duration"]: wf[i]["inputs"]["value"] = clip_info(project)["seconds"]
    seed = random.randint(0, 2**53) if seed is None else seed
    for i, _ in nd["noise"]: wf[i]["inputs"]["noise_seed"] = seed
    prefix = st["prefix"].format(project=safe_name(project["name"]), n=slot["n"]) + f"_t{take}"
    for i, _ in nd["save"]:
        cur = wf[i]["inputs"].get("filename_prefix")
        if isinstance(cur, list) and str(cur[0]) in wf and "value" in wf[str(cur[0])]["inputs"]: wf[str(cur[0])]["inputs"]["value"] = prefix
        else: wf[i]["inputs"]["filename_prefix"] = prefix
    if mode or latent or save_latent: apply_quality(wf, mode, project, slot, take, latent, save_latent)
    return wf

# ----------------------------------------------------------------------------- черновик -> чистовик
# Черновик: в двухпроходном workflow включается переключатель «ЧЕРНОВИК» (только проход 1, движение), латент прохода 1
# сохраняется нодой T8 Native Latent Checkpoint Save. Чистовик из выбранного черновика: тот же seed, латент загружается
# вместо прохода 1, и считается только проход 2 (апскейл + детали). Без нод T8 чистовик считается целиком с тем же seed.
CKPT_SAVE, CKPT_LOAD = "MiniMaxH3NativeLatentCheckpointSaveT8Advanced", "MiniMaxH3NativeLatentCheckpointLoadT8Advanced"
LC_SAVE, LC_LOAD, LC_TEXT = "990001", "990002", "990003"
_NODE_OK = {}
def comfy_has(cls):
    if cls not in _NODE_OK:
        try: _NODE_OK[cls] = cls in (http("GET", "/object_info/" + cls, timeout=30) or {})
        except Exception: return False
    return _NODE_OK[cls]
def draft_flags(wf):
    t = lambda n: (n.get("_meta") or {}).get("title", "")
    return [i for i, n in wf.items() if n.get("class_type") == "PrimitiveBoolean" and re.search(r"черновик|чернетк|draft", t(n), re.I) and "value" in n.get("inputs", {})]
def latent_tap(wf):
    """Нода, куда входит латент прохода 1: Separate AV Latent сразу после SamplerCustomAdvanced (или ID из настроек)."""
    tid = str(DB["settings"].get("latent_tap_node_id") or "").strip()
    if tid: return tid if tid in wf and isinstance(wf[tid].get("inputs", {}).get("av_latent"), list) else None
    c = [i for i, n in wf.items() if n.get("class_type") == "LTXVSeparateAVLatent" and isinstance(n.get("inputs", {}).get("av_latent"), list)
         and (wf.get(str(n["inputs"]["av_latent"][0])) or {}).get("class_type") == "SamplerCustomAdvanced"]
    return c[0] if len(c) == 1 else None
def apply_quality(wf, mode, project, slot, take, latent=None, save_latent=False):
    fl = draft_flags(wf)
    if mode in ("draft", "final"):
        if not fl: raise Fatal(tx("В workflow нет переключателя черновика (нода Boolean со словом «ЧЕРНОВИК» или «draft» в названии): режим «черновик / чистовик» недоступен"))
        for i in fl: wf[i]["inputs"]["value"] = mode == "draft"
    tap = latent_tap(wf)
    if save_latent and tap:
        wf[LC_SAVE] = {"class_type": CKPT_SAVE, "_meta": {"title": "Lily Cut: latent draft"},
                       "inputs": {"av_latent": wf[tap]["inputs"]["av_latent"], "filename_prefix": f"lilycut/{safe_name(project['name'])}/clip_{slot['n']:02d}_t{take}",
                                  "checkpoint_id": f"lilycut_{project.get('plan_id') or 'plan'}_{slot['n']:02d}_t{take}", "confirm_save": True, "verify_after_write": True, "hash_chunk_megabytes": 8}}
        wf[tap]["inputs"]["av_latent"] = [LC_SAVE, 0]
        wf[LC_TEXT] = {"class_type": "PreviewAny", "_meta": {"title": "Lily Cut: latent path"}, "inputs": {"source": [LC_SAVE, 2]}}
    if latent and tap:
        wf[LC_LOAD] = {"class_type": CKPT_LOAD, "_meta": {"title": "Lily Cut: latent from draft"},
                       "inputs": {"checkpoint_path": latent, "expected_manifest_json": "", "expected_file_sha256": "", "hash_chunk_megabytes": 8}}
        wf[tap]["inputs"]["av_latent"] = [LC_LOAD, 0]
    return wf
def latent_from_texts(texts):
    v = texts.get(LC_TEXT)
    v = (v[0] if isinstance(v, list) and v else v) or ""
    v = str(v).strip().strip('"')
    return v if v.endswith(".safetensors") else None

def queue_ids():
    q = http("GET", "/queue"); ids = set()
    for k in ("queue_running", "queue_pending"):
        for it in q.get(k, []): ids.add(it[1])
    return ids

_FILLED = set()
def fill_new_inputs(wf):
    """Кастомная нода обновилась и получила новый обязательный параметр, которого нет в сохранённом workflow:
    подставляем значение по умолчанию из самой ноды. Входы без значения по умолчанию не угадываем — о них скажет ComfyUI."""
    info = {}
    for nid, n in wf.items():
        cls = n.get("class_type")
        if not cls: continue
        if cls not in info:
            try: info[cls] = (http("GET", "/object_info/" + urllib.parse.quote(cls, safe=""), timeout=30) or {}).get(cls) or {}
            except Exception: info[cls] = {}
        for name, spec in ((info[cls].get("input") or {}).get("required") or {}).items():
            opts = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) else {}
            if name in n.setdefault("inputs", {}) or opts.get("default") is None: continue
            n["inputs"][name] = opts["default"]
            if (cls, name) not in _FILLED:
                _FILLED.add((cls, name)); log(tx("Нода {0} обновилась: новый параметр {1} = {2} (по умолчанию)", cls, name, opts["default"]))
    return wf

def run_prompt(wf, texts=None):
    st = DB["settings"]; cid = str(uuid.uuid4())
    while True:
        if not find_host(wait=True): raise Fatal(tx("Остановлено"))
        fill_new_inputs(wf)
        try: r = http("POST", "/prompt", {"prompt": wf, "client_id": cid})
        except urllib.error.HTTPError as e: raise Fatal(tx("ComfyUI отклонил workflow: ") + e.read().decode("utf-8", "replace")[:1200])
        except Exception as e: log(tx("Не удалось отправить: {0}", e)); time.sleep(10); continue
        pid = r["prompt_id"]; lost = 0
        while True:
            time.sleep(float(st["poll_seconds"]))          # «Остановить» ждёт конца текущего клипа (проверка в render_worker)
            try:
                h = http("GET", f"/history/{pid}")
                if pid in h:
                    s = h[pid].get("status", {})
                    if s.get("status_str") == "error":
                        if JOB["stop"]: raise Fatal(tx("Остановлено"))    # клип отменён в ComfyUI вместе с остановкой
                        raise ValueError(tx("ComfyUI сообщил об ошибке выполнения"))
                    if s.get("completed", True):
                        files = []
                        for out in h[pid].get("outputs", {}).values():
                            for o in out.get("images", []): files.append((o.get("subfolder", "") + "/" + o.get("filename", "")).lstrip("/"))
                        if texts is not None:                # текстовые выходы (Preview as Text): путь к латенту черновика
                            for nid, out in h[pid].get("outputs", {}).items():
                                if out.get("text"): texts[nid] = out["text"]
                        return files
                if pid in queue_ids(): lost = 0
                else:
                    lost += 1
                    if lost >= int(st["lost_polls"]): log(tx("Задача пропала из очереди ComfyUI (перезапуск?), отправляю заново.")); break
            except ValueError: raise
            except Exception: log(tx("Нет связи с ComfyUI, жду...")); find_host(wait=True); lost += 1

# ----------------------------------------------------------------------------- скачивание клипов и склейка
def view_download(rel, dest):
    sub, _, fn = rel.rpartition("/")
    q = urllib.parse.urlencode({"filename": fn, "subfolder": sub, "type": "output"})
    with urllib.request.urlopen(HOST + "/view?" + q, timeout=600) as r, open(dest, "wb") as f: shutil.copyfileobj(r, f)

def split_twin_takes():
    """5.2.3: до этой версии двойной запуск рендера давал клипу два дубля с одним номером, и второй затирал локальный файл первого.
    Второй получает свой номер и свои файлы, первый скачивается заново из ComfyUI (оригинал остался там). Возвращает [(проект, клип, дубль)]."""
    todo = []
    for proj in DB["projects"]:
        for slot in proj.get("slots") or []:
            seen = set()
            for t in list(slot.get("takes") or []):
                if t["id"] not in seen: seen.add(t["id"]); continue
                if not todo: shutil.copy2(DBPATH, DBPATH + ".before_twins")
                old = t["id"]; new = max(x["id"] for x in slot["takes"]) + 1
                first = next(x for x in slot["takes"] if x["id"] == old); a, b = f"clip_{slot['n']:02d}_t{old}_", f"clip_{slot['n']:02d}_t{new}_"
                def mv(rel):
                    src = os.path.join(DATA, rel or ""); base = os.path.basename(src)
                    if not rel or not base.startswith(a) or not os.path.isfile(src): return rel
                    os.replace(src, os.path.join(os.path.dirname(src), b + base[len(a):]))
                    return os.path.join(os.path.dirname(rel), b + base[len(a):]).replace("\\", "/")
                shared = first.get("clip_local") == t.get("clip_local")
                t["clip_local"] = mv(t.get("clip_local")); t["thumbs"] = [mv(x) for x in t.get("thumbs") or []]; t["id"] = new; seen.add(new)
                if shared or not os.path.isfile(os.path.join(DATA, first.get("clip_local") or "-")): first["clip_local"] = None
                first["thumbs"] = []; todo.append((proj, slot, first))
    if todo: save_db(); log(tx("Разделила слипшиеся дубли: {0} шт. Первые скачаю заново из ComfyUI.", len(todo)))
    return todo

def refetch_takes(todo):
    while todo:
        if JOB["status"] in ("idle", "running", "paused", "done", "error") and find_host():
            for x in list(todo):
                proj, slot, take = x; todo.remove(x)
                try: download_clip(proj, slot, take); save_db(); log(tx("Клип {0}, дубль {1}: скачан заново", f"{slot['n']:02d}", take["id"]))
                except Exception as e: log(tx("Клип {0}: не удалось скачать копию ({1}); попробую при склейке", f"{slot['n']:02d}", e))
        else: time.sleep(15)

def pick_take(slot):
    ts = slot.get("takes") or []
    if not ts: return None
    return next((t for t in ts if t["id"] == slot.get("pick")), ts[0])
def target_takes(proj, slot):
    base = max(1, min(int(proj.get("takes") or 1), 6)); tpl = TPL.get(slot.get("template"))
    if proj.get("takes_policy") == "risky" and tpl and tpl["risk"] not in ("medium", "HIGH"): base = 1
    return max(base, int(slot.get("want") or 0))

def make_thumbs(path, base):
    if not (tool("ffmpeg") and tool("ffprobe")): return []
    try: dur = probe(path)["dur"] or 1.0
    except Exception: return []
    out = []
    for k, f in enumerate((0.2, 0.5, 0.8)):
        dest = f"{base}_{'abc'[k]}.jpg"
        r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{dur * f:.3f}", "-i", path, "-frames:v", "1", "-vf", "scale=320:-2", dest], capture_output=True)
        if r.returncode == 0 and os.path.exists(dest): out.append(os.path.relpath(dest, DATA).replace("\\", "/"))
    return out

def download_clip(proj, slot, take):
    vids = [f for f in take.get("files", []) if f.lower().endswith((".mp4", ".webm", ".mov", ".mkv"))] or list(take.get("files", []))
    d = os.path.join(DATA, "renders", safe_name(proj["name"])); os.makedirs(d, exist_ok=True)
    tag = f"clip_{slot['n']:02d}_t{take['id']}"; best = None
    for i, f in enumerate(vids):
        dest = os.path.join(d, f"{tag}_{i}_{safe_name(os.path.basename(f))}")
        view_download(f, dest); size = os.path.getsize(dest)
        if best is None or size > best[0]: best = (size, dest)
    for f in os.listdir(d):
        p = os.path.join(d, f)
        if f.startswith(tag + "_") and f.lower().endswith((".mp4", ".webm", ".mov", ".mkv")) and p != best[1]: os.remove(p)
    take["clip_local"] = os.path.relpath(best[1], DATA).replace("\\", "/")
    take["thumbs"] = make_thumbs(best[1], os.path.join(d, tag + "_th"))

def tool(name):
    p = DB["settings"].get("ffmpeg_path") or ""
    if p:
        cand = os.path.join(p, name + (".exe" if os.name == "nt" else "")) if os.path.isdir(p) else p
        if name == "ffmpeg" and os.path.isfile(cand): return cand
        if name == "ffprobe":
            d = os.path.dirname(cand) if os.path.isfile(cand) else p
            c2 = os.path.join(d, "ffprobe" + (".exe" if os.name == "nt" else ""))
            if os.path.isfile(c2): return c2
    return shutil.which(name)

def probe(path):
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate,nb_frames,width,height,duration", "-of", "json", path], capture_output=True, text=True)
    if r.returncode: raise RuntimeError("ffprobe: " + r.stderr[-300:])
    s = json.loads(r.stdout)["streams"][0]
    from fractions import Fraction
    fps = Fraction(s["r_frame_rate"]); dur = float(s.get("duration") or 0)
    nb = int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else int(round(dur * float(fps)))
    return {"fps": fps, "frames": nb, "w": int(s["width"]), "h": int(s["height"]), "dur": dur}

def overlay_spec(slot):
    """Наложение второго дубля поверх выбранного (двойная экспозиция). slot["overlay"] = {take, from, to, opacity?, fade?}."""
    o = slot.get("overlay") or {}
    try: tid = int(o.get("take") or 0); f0 = float(o.get("from")); f1 = float(o.get("to"))
    except (TypeError, ValueError): return None
    tk = next((t for t in slot.get("takes", []) if t["id"] == tid), None)
    if not tk or tid == (pick_take(slot) or {}).get("id") or f1 <= f0: return None
    if not tk.get("clip_local") or not os.path.exists(os.path.join(DATA, tk["clip_local"])): raise RuntimeError(tx("Клип {0}: нет файла дубля {1} для наложения", slot['n'], tid))
    st = DB["settings"]
    op = o.get("opacity"); fd = o.get("fade")
    return {"take": tk, "from": f0, "to": f1, "opacity": float(op if op not in (None, "") else (st.get("overlay_opacity") or 0.6)), "fade": float(fd if fd not in (None, "") else (st.get("overlay_fade") or 0.3))}

def soften_cuts(raw, meta, fpsF, tf, st, rep):
    """Мягкие склейки. Клип H3 чуть короче слота, поэтому в конце слота последний кадр стоит на месте (заметное «застывание»).
    Вместо этого на стоп-кадрах слот плавно перетекает в первый кадр следующего клипа (до 50%), а первые tf кадров следующего
    клипа остаток предыдущего кадра растворяется. Время клипов не сдвигается: липсинк и попадание в долю сохраняются."""
    fps = float(fpsF); out = []; n = 0
    def still(path, k, name):
        pth = os.path.join(os.path.dirname(path), name)
        r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-i", path, "-vf", f"select=eq(n\\,{k})", "-frames:v", "1", pth], capture_output=True, text=True)
        if r.returncode or not os.path.exists(pth): raise RuntimeError(tx("ffmpeg (кадр для склейки): ") + r.stderr[-300:])
        return pth
    for i, src in enumerate(raw):
        m = meta[i]; F = m["F"]; ins = ["-i", src]; fc = []; cur = "[0:v]"; k = 1
        nxt = i + 1 < len(raw) and m["gap"] > 0          # стоп-кадры в конце этого слота -> перетекаем в следующий клип
        prv = i > 0 and meta[i - 1]["gap"] > 0             # начало этого слота -> растворяем хвост предыдущего
        if nxt:
            g = m["gap"]; t0 = (F - g) / fps
            ins += ["-loop", "1", "-framerate", str(fpsF), "-i", still(raw[i + 1], 0, f"_first_{i + 1:02d}.png")]
            fc.append(f"[{k}:v]format=rgba,fade=t=in:st={t0:.4f}:d={g / fps:.4f}:alpha=1,colorchannelmixer=aa=0.5[nx];{cur}[nx]overlay=eof_action=pass:enable='gte(n,{F - g})'[a{k}]")
            cur = f"[a{k}]"; k += 1
        if prv:
            ins += ["-loop", "1", "-framerate", str(fpsF), "-i", still(raw[i - 1], meta[i - 1]["real"] - 1, f"_last_{i - 1:02d}.png")]
            fc.append(f"[{k}:v]format=rgba,colorchannelmixer=aa=0.5,fade=t=out:st=0:d={tf / fps:.4f}:alpha=1[pv];{cur}[pv]overlay=eof_action=pass:enable='lt(n,{tf})'[a{k}]")
            cur = f"[a{k}]"; k += 1
        dst = src[:-4] + "_s.mp4"
        cmd = [tool("ffmpeg"), "-y", "-v", "error"] + ins
        cmd += (["-filter_complex", ";".join(fc), "-map", cur] if fc else ["-map", "0:v"])
        cmd += ["-frames:v", str(F), "-c:v", "libx264", "-preset", str(st.get("preset") or "medium"), "-crf", str(st.get("crf") or 14), "-pix_fmt", "yuv420p", "-r", str(fpsF), dst]
        log(tx("Склейка: мягкий переход {0}/{1}", f"{i + 1:02d}", len(raw)))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode: raise RuntimeError(tx("ffmpeg (мягкая склейка): ") + r.stderr[-400:])
        out.append(dst); n += 1 if nxt else 0
        if i > 0:
            for f in (raw[i - 1], os.path.join(os.path.dirname(src), f"_last_{i - 1:02d}.png"), os.path.join(os.path.dirname(src), f"_first_{i:02d}.png")):
                try: os.remove(f)
                except OSError: pass
    for f in (raw[-1],):
        try: os.remove(f)
        except OSError: pass
    rep.append(tx("Мягкие склейки: {0} стыков вместо стоп-кадра, растворение {1} кадров в начале следующего клипа", n, tf))
    return out

# ----------------------------------------------------------------------------- подпись: метаданные и плашка в титрах
def credit_comment():
    return f"Made with Lily Cut {LILYCUT_VERSION}" + (f" ({LILYCUT_URL})" if LILYCUT_URL else "") + ". AI-generated video (MiniMax H3 via ComfyUI)."
def credit_meta_args(proj):
    """Метаданные MP4: видны в свойствах файла и в ffprobe. Соцсети при перезаливке их стирают."""
    st = DB["settings"]
    if st.get("credit_meta") is False: return []
    a = ["-metadata", f"title={proj.get('name') or ''}", "-metadata", f"comment={credit_comment()}", "-metadata", f"description={credit_comment()}",
         "-metadata", f"date={datetime.date.today().year}"]
    if (st.get("credit_author") or "").strip(): a += ["-metadata", f"artist={st['credit_author'].strip()}", "-metadata", f"copyright={st['credit_author'].strip()}"]
    return a
def credit_font():
    for p in ([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", f) for f in ("segoeui.ttf", "arial.ttf", "tahoma.ttf")] +
              ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf"]):
        if os.path.exists(p): return p
    return None
def credit_card_filter(d, H, dur):
    """drawtext с файлами в папке рендера (относительные имена: без двоеточий и экранирования путей Windows)."""
    st = DB["settings"]; text = (st.get("credit_text") or "").strip(); font = credit_font()
    if not st.get("credit_card") or not text: return None
    if not font: log(tx("Плашка в титрах: не найден шрифт (segoeui/arial), пропускаю")); return None
    shutil.copy(font, os.path.join(d, "credit_font.ttf"))
    with open(os.path.join(d, "credit_text.txt"), "w", encoding="utf-8") as f: f.write(text)
    sec = max(float(st.get("credit_seconds") or 4), 1.0); t0 = max(dur - sec, 0.0); fd = min(0.6, sec / 3)
    alpha = f"'0.85*if(lt(t,{t0:.3f}),0,if(lt(t,{t0 + fd:.3f}),(t-{t0:.3f})/{fd:.3f},1))'"
    fs = max(int(H * 0.032), 12); m = max(int(H * 0.03), 8)
    return (f"drawtext=fontfile=credit_font.ttf:textfile=credit_text.txt:expansion=none:fontsize={fs}:fontcolor=white:alpha={alpha}"
            f":shadowcolor=black@0.7:shadowx=2:shadowy=2:x=w-tw-{m}:y=h-th-{m}")

# ----------------------------------------------------------------------------- невидимый водяной знак (VideoSeal через Python с torch, обычно ComfyUI)
MARK_SCRIPT = os.path.join(HERE, "lilycut_mark.py")
_TORCH_PY = {}
def mark_model_path():
    return DB["settings"].get("mark_model") or os.path.join(HERE, "models", "y_256b_img.jit")
def torch_python_candidates():
    import glob
    c = []
    if os.name == "nt":
        for dr in "CDEFGH":
            for pat in (r"{}:\*\ComfyUI-Installs\*\ComfyUI\.venv\Scripts\python.exe", r"{}:\*\ComfyUI\.venv\Scripts\python.exe",
                        r"{}:\*\python_embeded\python.exe", r"{}:\*\*\python_embeded\python.exe"):
                c += glob.glob(pat.format(dr))
        c += glob.glob(os.path.join(os.path.expanduser("~"), "Documents", "ComfyUI", ".venv", "Scripts", "python.exe"))
    else:
        c += glob.glob(os.path.expanduser("~/ComfyUI/.venv/bin/python")) + glob.glob(os.path.expanduser("~/Documents/ComfyUI/.venv/bin/python"))
    return sorted(set(c), key=lambda p: -os.path.getmtime(os.path.dirname(p)))
def has_torch(py):
    if py not in _TORCH_PY:
        try:
            r = subprocess.run([py, "-c", "import torch;print(torch.__version__, torch.cuda.is_available())"], capture_output=True, text=True, timeout=120)
            _TORCH_PY[py] = r.stdout.strip() if r.returncode == 0 else None
        except Exception: _TORCH_PY[py] = None
    return _TORCH_PY[py]
def torch_python():
    p = (DB["settings"].get("mark_python") or "").strip().strip('"')
    if p: return (p, has_torch(p)) if os.path.isfile(p) else (None, None)
    for c in torch_python_candidates():
        t = has_torch(c)
        if t: return c, t
    return None, None
def mark_status():
    py, tv = torch_python(); mp = mark_model_path()
    return {"enabled": DB["settings"].get("mark_enabled") is not False, "python": py, "torch": tv, "model": mp, "model_ok": os.path.exists(mp), "script_ok": os.path.exists(MARK_SCRIPT)}
def run_mark(args, cpu=False, on_line=None):
    py, _ = torch_python()
    env = dict(os.environ, PYTHONIOENCODING="utf-8", LILYCUT_LANG=ui_lang())
    if cpu: env["CUDA_VISIBLE_DEVICES"] = ""
    ff = tool("ffmpeg"); cmd = [py, MARK_SCRIPT] + args + ["--model", mark_model_path()] + (["--ffmpeg-dir", os.path.dirname(ff)] if ff else [])
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env, cwd=HERE)
    res, tail = None, []
    for line in p.stdout:
        line = line.rstrip()
        if line.startswith("RESULT "): res = json.loads(line[7:])
        elif on_line and line.startswith("PROGRESS "): on_line(line[9:])
        elif line: tail = (tail + [line])[-8:]
    p.wait()
    if p.returncode or res is None: raise RuntimeError("\n".join(tail)[-600:] or tx("код {0}", p.returncode))
    return res
def mark_video(path, rep):
    """Встраивает метку в готовый ролик. Любая проблема -> ролик остаётся без метки, склейка не падает."""
    stt = mark_status(); st = DB["settings"]
    if not stt["enabled"]: return
    if not stt["model_ok"]: rep.append(tx("Невидимая метка: пропущена, нет модели {0} (см. README, раздел «Невидимая метка»)", stt['model'])); return
    if not stt["python"] or not stt["torch"]: rep.append(tx("Невидимая метка: пропущена, не найден Python с torch (Настройки → Подпись роликов)")); return
    tmp = path[:-4] + "_wm.mp4"; last = [0.0]
    def prog(x):
        if time.time() - last[0] > 20: last[0] = time.time(); log(tx("Невидимая метка: кадров {0}", x))
    args = ["embed", path, tmp, "--crf", str(st.get("crf") or 14), "--preset", str(st.get("preset") or "medium"), "--version", LILYCUT_VERSION, "--verify"]
    log(tx("Невидимая метка: встраиваю (VideoSeal)..."))
    for cpu in (False, True):
        try:
            r = run_mark(args, cpu=cpu, on_line=prog); os.replace(tmp, path)
            v = r.get("verify") or {}
            rep.append(tx("Невидимая метка: встроена за {0} с ({1}); проверка: совпало {2} из {3} бит", r['seconds'], r['device'], v.get('match', '?'), v.get('of', '?')) + ("" if v.get("found", True) else tx(" ⚠ слабо читается")))
            return
        except Exception as e:
            log(tx("Невидимая метка: ошибка{0}: {1}", tx(" на CPU") if cpu else tx(" на GPU (пробую на CPU: видеопамять может быть занята ComfyUI)"), e))
            try: os.remove(tmp)
            except OSError: pass
    rep.append(tx("Невидимая метка: не получилось (подробности в журнале), ролик сохранён без неё"))

# ----------------------------------------------------------------------------- 5.2: «камера на голове» — стабилизация клипа по лицу (lilycut_headlock.py, OpenCV)
HEADLOCK_SCRIPT = os.path.join(HERE, "lilycut_headlock.py")
_CV_PY = {}
def has_cv(py):
    if py not in _CV_PY:
        try:
            r = subprocess.run([py, "-c", "import cv2, numpy; print(cv2.__version__)"], capture_output=True, text=True, timeout=120)
            _CV_PY[py] = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else None
        except Exception: _CV_PY[py] = None
    return _CV_PY[py]
def cv_python():
    """Python с OpenCV: из настроек, иначе тот, что запустил Lily Cut, иначе Python ComfyUI (там OpenCV почти всегда есть)."""
    p = (DB["settings"].get("cv_python") or "").strip().strip('"')
    if p: return (p, has_cv(p)) if os.path.isfile(p) else (None, None)
    for c in [sys.executable] + [x for x in [(DB["settings"].get("mark_python") or "").strip().strip('"')] if x] + torch_python_candidates():
        v = has_cv(c)
        if v: return c, v
    return None, None
def yunet_path():
    pth = os.path.join(HERE, "models", "face_detection_yunet_2023mar.onnx")
    return pth if os.path.isfile(pth) else ""
def headlock_status():
    py, v = cv_python()
    return {"python": py, "opencv": v, "yunet": bool(yunet_path()), "script": os.path.isfile(HEADLOCK_SCRIPT)}
def slot_headlock(proj, song, slot):
    """Стабилизировать ли клип по лицу: вручную вкл/выкл, иначе по шаблону «на голове» или сюжетной камере «на голове»."""
    v = str(slot.get("headlock") or "")
    if v in ("on", "off"): return v == "on"
    t = TPL.get(slot.get("template")) or {}
    if t.get("headlock"): return True
    if slot.get("template") == "story" and song:
        key, _ = slot_section(proj, song, slot)
        return key is not None and story_beat(proj, key).get("camera") == "headlock"
    return False
HEADLOCK_ERRORS = ((r"лицо удалось отследить только в (\d+)% кадров — стабилизация была бы хуже исходника", lambda m: tx("лицо удалось отследить только в {0}% кадров — стабилизация была бы хуже исходника", m.group(1))),
                   (r"не открылся файл: (.+)", lambda m: tx("не открылся файл: {0}", m.group(1))),
                   (r"в файле нет кадров", lambda m: tx("в файле нет кадров")))
def headlock_error(msg):
    """Ошибки lilycut_headlock.py (отдельный процесс, пишет по-русски) на языке интерфейса."""
    msg = re.sub(r"^ОШИБКА:\s*", "", str(msg).strip())
    for pat, f in HEADLOCK_ERRORS:
        m = re.search(pat, msg)
        if m: return f(m)
    return msg
def headlock_clip(proj, slot, take, rep):
    """Стабилизированная копия выбранного дубля (кэш рядом с клипом). Ошибка -> исходный клип и строка в отчёте."""
    src = os.path.join(DATA, take["clip_local"]); st = DB["settings"]
    sig = f"{os.path.getmtime(src):.0f}|{st.get('headlock_rot', 0.8)}|{st.get('headlock_zmax', 1.5)}|{bool(yunet_path())}"
    if take.get("lock_sig") == sig and take.get("lock_local") and os.path.exists(os.path.join(DATA, take["lock_local"])):
        rep.append(tx("  клип {0}: камера на голове (готовая копия)", f"{slot['n']:02d}")); return os.path.join(DATA, take["lock_local"])
    py, v = cv_python()
    if not py:
        rep.append(tx("  клип {0}: камера на голове пропущена — не найден Python с OpenCV (Настройки → «Python с OpenCV»)", f"{slot['n']:02d}")); return src
    out = src[:-4] + "_lock.mp4"
    cmd = [py, HEADLOCK_SCRIPT, src, out, "--ffmpeg", tool("ffmpeg"), "--rot", str(st.get("headlock_rot", 0.8)), "--zmax", str(st.get("headlock_zmax", 1.5))]
    if yunet_path(): cmd += ["--yunet", yunet_path()]
    log(tx("Камера на голове: клип {0}...", f"{slot['n']:02d}"))
    try:
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=1800, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        res = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1]) if r.returncode == 0 else {}
    except Exception as e: r, res = None, {"err": str(e)}
    if not res.get("ok"):
        err = headlock_error((res.get("err") or (r.stderr if r else "") or "")[-300:])
        log(tx("Камера на голове: клип {0} не получился: {1}", f"{slot['n']:02d}", err)); rep.append(tx("  клип {0}: камера на голове не получилась (подробности в журнале), взят обычный клип", f"{slot['n']:02d}")); return src
    take["lock_local"] = os.path.relpath(out, DATA).replace("\\", "/"); take["lock_sig"] = sig
    face = {"yunet": tx("лицо найдено (YuNet)"), "haar": tx("лицо найдено"), "center": tx("лицо не найдено, держу центр кадра")}.get(res.get("face"), res.get("face"))
    rep.append(tx("  клип {0}: камера на голове — {1}, слежение {2}% кадров, зум {3}, голова гуляла на {4} px и {5}°", f"{slot['n']:02d}", face, int(res.get("tracked", 0) * 100), res.get("zoom"), res.get("move_px"), res.get("rot_deg")))
    return out

# ----------------------------------------------------------------------------- финальная полировка: цвет, зерно, виньетка, леттербокс, LUT
LOOKS = {"none": "",
         "teal_orange": "colorbalance=rs=-0.07:gs=-0.02:bs=0.09:rh=0.08:gh=0.02:bh=-0.08,eq=contrast=1.08:saturation=1.08",
         "gothic": "eq=contrast=1.14:brightness=-0.03:saturation=0.72,colorbalance=bs=0.07:bm=0.03:rh=-0.03",
         "warm_film": "colorbalance=rm=0.05:gm=0.02:bm=-0.06,curves=all='0/0.04 0.5/0.52 1/0.96',eq=saturation=1.05",
         "cold_night": "colorbalance=bs=0.10:bm=0.06:rh=-0.04,eq=saturation=0.88:contrast=1.06",
         "bleach": "eq=saturation=0.5:contrast=1.28:brightness=-0.02",
         "noir": "hue=s=0,eq=contrast=1.32:brightness=-0.02",
         "vivid": "eq=saturation=1.28:contrast=1.06"}
def look_summary(look):
    lk = look or {}; x = []
    if (lk.get("preset") or "none") != "none": x.append(f"{lk['preset']} {int(float(lk.get('strength') if lk.get('strength') not in (None, '') else 100))}%")
    if (lk.get("lut") or "").strip(): x.append("LUT " + os.path.basename(lk["lut"].strip().strip('"')))
    if int(lk.get("grain") or 0): x.append(tx("зерно {0}", int(lk["grain"])))
    for k, t in (("sharpen", tx("резкость")), ("vignette", tx("виньетка")), ("letterbox", tx("полосы 2.39:1"))):
        if lk.get(k): x.append(t)
    if float(lk.get("fade_in") or 0) > 0: x.append(tx("проявление {0} с", lk["fade_in"]))
    if (lk.get("glitch") or "off") != "off" or (lk.get("glitch_times") or "").strip():
        x.append(tx("глитчи: {0}, сила {1}", tx(GLITCH_NAMES.get(lk.get("glitch") or "off", "")) or tx("только ручные"), int(lk.get("glitch_power") or 2)))
    if (lk.get("lyrics") or "off") != "off": x.append(tx("живой текст ({0})", tx(LYR_NAMES.get(lk["lyrics"], lk["lyrics"]))))
    return ", ".join(x)
def look_active(look):
    lk = look or {}
    return bool((LOOKS.get(lk.get("preset") or "none")) or (lk.get("lut") or "").strip() or int(lk.get("grain") or 0) > 0 or lk.get("vignette")
                or lk.get("letterbox") or lk.get("sharpen") or float(lk.get("fade_in") or 0) > 0
                or (lk.get("glitch") or "off") != "off" or (lk.get("glitch_times") or "").strip() or (lk.get("lyrics") or "off") != "off")

# ---- 5.2: глитчи по музыке и живой текст песни (часть полировки; время = время песни, итоговое видео начинается с 0 песни)
GLITCH_NAMES = {"off": "", "bars": "каждый такт", "half": "каждые 2 доли", "accents": "акценты песни", "sections": "смена секций и дропы"}
LYR_NAMES = {"off": "", "float": "строки плавают вокруг", "bottom": "внизу по центру"}
GLITCH_D = {1: 0.08, 2: 0.14, 3: 0.22}                     # длительность сбоя, с
def parse_times(txt):
    """«12.5, 47, 1:23.4» -> секунды."""
    out = []
    for x in re.split(r"[,;\s]+", txt or ""):
        x = x.strip()
        if not x: continue
        try:
            if ":" in x: m_, s_ = x.rsplit(":", 1); out.append(int(m_) * 60 + float(s_))
            else: out.append(float(x))
        except ValueError: continue
    return sorted(t for t in out if t >= 0)
def accent_times(song):
    """Акценты: самые сильные удары песни (onset), не чаще одной доли. Кэш в song['accents']. Нужен librosa."""
    a = song["analysis"]
    if (song.get("accents") or {}).get("when") == a.get("when"): return song["accents"]["t"]
    import numpy as np, librosa
    wav, tmp = to_wav(file_path("songs", song["file"]))
    try: y, sr = librosa.load(wav, sr=22050, mono=True)
    finally:
        if tmp:
            try: os.remove(wav)
            except OSError: pass
    hop = 512; oe = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    pk = librosa.util.peak_pick(oe, pre_max=3, post_max=3, pre_avg=10, post_avg=10, delta=float(np.std(oe)) * 0.5, wait=max(int(a["period"] * sr / hop), 1))
    if len(pk) == 0: return []
    thr = np.percentile(oe[pk], 75); t = librosa.frames_to_time(pk[oe[pk] >= thr], sr=sr, hop_length=hop)
    t = [round(float(x), 3) for x in t][:120]
    song["accents"] = {"t": t, "when": a.get("when")}
    return t
def glitch_events(look, proj, song, rep=None):
    """-> (сетка (смещение, период) или None, список моментов)."""
    lk = look or {}; mode = lk.get("glitch") or "off"; a = song["analysis"]; grid = None; ts = []
    P = a["period"]; tf = a["t_first"]
    if mode in ("bars", "half"):
        per = a["bar"] if mode == "bars" else 2 * P; grid = ((per - tf % per) % per, per)
    elif mode == "accents":
        try: ts = accent_times(song)
        except Exception as e:
            per = a["bar"]; grid = ((per - tf % per) % per, per)
            if rep is not None: rep.append(tx("Глитчи: акценты не найдены ({0}), беру каждый такт", e))
    elif mode == "sections":
        stc = song_structure(song)
        ts = [sc["t0"] for sc in (stc or {}).get("sections", [])[1:]] if stc else [x["t0"] for x in song_sections(proj, song)[1:]]
        for sl in proj.get("slots", []):
            ev = sl.get("event") or ""
            if ev.startswith("drop@"): ts.append(sl["start"] + int(ev.split("@")[1]) * a["bar"])
    ts = sorted(set(round(t, 3) for t in ts + parse_times(lk.get("glitch_times"))))
    return grid, ts
def _en_grid(off, per, d, every=1, phase=0):
    return f"lt(mod(t+{off + phase * per:.4f},{per * every:.4f}),{d:.3f})"
def glitch_filters(look, W, H, cur, events, preview=False):
    """Сбой картинки: сдвиг RGB + вспышка на каждом событии, пиксельные блоки на каждом 3-м, «разрыв» полосы на каждом 2-м."""
    lk = look or {}; pw = min(max(int(lk.get("glitch_power") or 2), 1), 3); d = GLITCH_D[pw]; grid, ts = events
    if preview: E = Ep = Et = "1"
    else:
        lst = lambda sel: "+".join(f"between(t,{t:.3f},{t + d:.3f})" for k, t in enumerate(ts) if sel(k))
        def comb(g, l): return "+".join(x for x in (g, l) if x) or "0"
        E = comb(_en_grid(grid[0], grid[1], d) if grid else "", lst(lambda k: True))
        Ep = comb(_en_grid(grid[0], grid[1], d, 3) if grid else "", lst(lambda k: k % 3 == 0))
        Et = comb(_en_grid(grid[0], grid[1], d, 2, 1) if grid else "", lst(lambda k: k % 2 == 1))
    sh = max(int(W * {1: 0.006, 2: 0.012, 3: 0.02}[pw]), 2); px = {1: 12, 2: 20, 3: 32}[pw]; tear = int(W * {1: 0.02, 2: 0.045, 3: 0.08}[pw])
    yexp = "(0.18+0.55*abs(sin(t*7.31)))"
    g = [f"{cur}split=3[gx0][gx1][gx2]",
         f"[gx1]scale=trunc(iw/{px}/2)*2:trunc(ih/{px}/2)*2:flags=neighbor,scale={W}:{H}:flags=neighbor[gxp]",
         f"[gx2]crop=iw:ih/8:0:ih*{yexp}[gxt]",
         f"[gx0][gxp]overlay=0:0:enable='{Ep}'[gxa]",
         f"[gxa][gxt]overlay=x={tear}:y=main_h*{yexp}:enable='{Et}'[gxb]",
         f"[gxb]rgbashift=rh=-{sh}:bh={sh}:gv={max(sh // 2, 1)}:edge=wrap:enable='{E}',eq=brightness={0.03 * pw:.2f}:contrast={1 + 0.08 * pw:.2f}:enable='{E}'[gxc]"]
    return g, "[gxc]"
def lyric_font(kind):
    if kind == "mono":
        for pth in ([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", f) for f in ("consola.ttf", "lucon.ttf", "cour.ttf")] +
                    ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/System/Library/Fonts/Menlo.ttc"]):
            if os.path.exists(pth): return pth
    return credit_font()
LYR_COLORS = {"cyan": ("0xE8FBFF", "0x35C8FF@0.55"), "white": ("white", "black@0.6"), "pink": ("0xFFE6F2", "0xFF5FA8@0.55")}
LYR_POS = [(0.07, 0.12), (0.58, 0.78), (0.09, 0.72), (0.55, 0.15), (0.30, 0.86), (0.06, 0.42), (0.60, 0.45)]
def lyric_lines(proj, song):
    stc = song_structure(song)
    if not stc: return []
    L = stc["lines"]; out = []
    for i, l in enumerate(L):
        if l.get("backing") or l.get("t1", 0) <= l.get("t0", 0): continue
        n = len(l["text"]); t0, t1 = l["t0"], l["t1"]            # 5.2.4: строка не висит на экране дольше, чем её поют и читают
        if l.get("src") == "manual" and not l.get("match"):      # начало поправлено руками, а длина была угадана: не гасим раньше времени
            t1 = max(t1, t0 + 0.11 * n)
            nx = next((x["t0"] for x in L[i + 1:] if x.get("t0", 0) > t0), None)
            if nx is not None: t1 = min(t1, nx - 0.05)
        out.append({"t0": t0, "t1": round(min(t1, t0 + max(4.0, 1.5 + 0.13 * n)), 2), "text": l["text"]})
    return out
def lyric_filters(look, W, H, cur, lines, workdir):
    """drawtext на каждую строку: появление 0.25 с, держится до конца строки, гаснет 0.6 с. Текст из файлов (без экранирования)."""
    lk = look or {}; font = lyric_font(lk.get("lyrics_font") or "sans")
    if not font: raise RuntimeError(tx("Живой текст: не найден шрифт"))
    shutil.copy(font, os.path.join(workdir, "lyr_font" + os.path.splitext(font)[1])); ff = "lyr_font" + os.path.splitext(font)[1]
    mode = lk.get("lyrics") or "float"; fc, bc = LYR_COLORS.get(lk.get("lyrics_color") or "cyan", LYR_COLORS["cyan"])
    fs = int((W if W < H else H) * (0.055 if mode == "bottom" else 0.048) * (1.25 if W < H else 1)); bw = max(2, fs // 14); fi, fo = 0.25, 0.6
    flt = []
    for k, l in enumerate(lines):
        txt = l["text"].strip()
        if len(txt) * 0.56 * fs > 0.78 * W and " " in txt:            # длинная строка -> в две
            mid = len(txt) // 2; cut = min((i for i, c in enumerate(txt) if c == " "), key=lambda i: abs(i - mid)); txt = txt[:cut] + "\n" + txt[cut + 1:]
        fn = f"lyr_{k:03d}.txt"
        with open(os.path.join(workdir, fn), "w", encoding="utf-8") as f: f.write(txt)
        a, b = l["t0"] - 0.1, l["t1"]
        alpha = f"'if(lt(t,{a:.3f}),0,if(lt(t,{a + fi:.3f}),(t-{a:.3f})/{fi},if(lt(t,{b:.3f}),1,if(lt(t,{b + fo:.3f}),1-(t-{b:.3f})/{fo},0))))'"
        if mode == "bottom": x, y = "(w-text_w)/2", "h*0.80-text_h/2"
        else:
            xf, yf = LYR_POS[k % len(LYR_POS)]
            x = f"'min(max({xf}*w+0.012*w*sin(t*0.6+{k}),0.03*w),w-text_w-0.03*w)'"; y = f"'min({yf}*h+0.01*h*cos(t*0.5+{k}),h-text_h-0.04*h)'"
        flt.append(f"drawtext=fontfile={ff}:textfile={fn}:expansion=none:fontsize={fs}:fontcolor={fc}:borderw={bw}:bordercolor={bc}:line_spacing={fs // 4}"
                   f":x={x}:y={y}:alpha={alpha}:enable='between(t,{a:.3f},{b + fo:.3f})'")
    if not flt: return [], cur
    return [f"{cur}{','.join(flt)}[lyx]"], "[lyx]"
def look_fx(look, proj, song, rep=None):
    """Что нужно графу полировки из песни: события глитчей и строки текста."""
    lk = look or {}; fx = {}
    if (lk.get("glitch") or "off") != "off" or (lk.get("glitch_times") or "").strip():
        fx["glitch"] = glitch_events(lk, proj, song, rep)
        if rep is not None:
            g, ts = fx["glitch"]; n = (len(ts) + (int(song["analysis"]["duration"] / g[1]) if g else 0))
            rep.append(tx("Глитчи: примерно {0} сбоев", n))
    if (lk.get("lyrics") or "off") != "off":
        fx["lines"] = lyric_lines(proj, song)
        if rep is not None: rep.append(tx("Живой текст: строк {0}", len(fx["lines"])) if fx["lines"] else tx("Живой текст: у песни нет размеченного текста (Библиотека → Музыка → Разметить по времени), пропускаю"))
    return fx
def look_graph(look, W, H, workdir, card=None, fx=None, preview=False):
    """Граф фильтров ffmpeg [0:v] -> [v]: цвет (пресет и/или LUT, с силой) -> резкость -> зерно -> виньетка -> полосы -> проявление -> плашка.
    LUT копируется в рабочую папку (имя без пути: Windows-пути в фильтрах ffmpeg капризные)."""
    lk = look or {}; g = []; cur = "[0:v]"
    lut = (lk.get("lut") or "").strip().strip('"')
    if lut:
        if not os.path.isfile(lut): raise RuntimeError(tx("Файл LUT не найден: ") + lut)
        shutil.copy(lut, os.path.join(workdir, "look.cube"))
    color = ",".join(x for x in [LOOKS.get(lk.get("preset") or "none", ""), "lut3d=file=look.cube" if lut else ""] if x)
    k = min(max(float(lk.get("strength") if lk.get("strength") not in (None, "") else 100), 0), 100) / 100.0
    if color and k > 0:
        if k < 0.995: g += [f"{cur}split[lo][lc]", f"[lc]{color}[lg]", f"[lg][lo]blend=all_mode=normal:all_opacity={k:.3f}[c1]"]
        else: g.append(f"{cur}{color}[c1]")
        cur = "[c1]"
    rest = []
    if lk.get("sharpen"): rest.append("unsharp=5:5:0.6:5:5:0")
    fx = fx or {}
    if fx.get("lines") or fx.get("glitch"):                    # 5.2: живой текст, затем глитч (сбой задевает и текст)
        if rest: g.append(f"{cur}{','.join(rest)}[sh]"); cur = "[sh]"; rest = []
        if fx.get("lines"): gg, cur = lyric_filters(lk, W, H, cur, fx["lines"], workdir); g += gg
        if fx.get("glitch"): gg, cur = glitch_filters(lk, W, H, cur, fx["glitch"], preview); g += gg
    gr = int(lk.get("grain") or 0)
    if gr > 0: rest.append(f"noise=c0s={min(gr, 40)}:c0f=t+u")
    if lk.get("vignette"): rest.append("vignette=angle=PI/5")
    if lk.get("letterbox") and W > H:
        bar = int((H - W / 2.39) / 2)
        if bar >= 2: rest.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    fi = float(lk.get("fade_in") or 0)
    if fi > 0: rest.append(f"fade=t=in:st=0:d={fi:.2f}")
    if card: rest.append(card)
    if not g and not rest: return None
    g.append(f"{cur}{','.join(rest) or 'null'}[v]")
    return ";".join(g)

_FFV = {}
def ffmpeg_major():
    if "v" not in _FFV:
        try:
            out = subprocess.run([tool("ffmpeg"), "-hide_banner", "-version"], capture_output=True, text=True).stdout
            m_ = re.search(r"ffmpeg version n?(\d+)\.", out); _FFV["v"] = int(m_.group(1)) if m_ else 99   # git-сборки без номера — новые
        except Exception: _FFV["v"] = 99
    return _FFV["v"]
def fc_args(gph, workdir, alt=False):
    """Граф фильтров: короткий — в командной строке, длинный (живой текст, много глитчей) — из файла: у Windows лимит длины команды.
    ffmpeg 7+: -/filter_complex файл; старее: -filter_complex_script файл (alt — попробовать другой вариант)."""
    if len(gph) < 6000: return ["-filter_complex", gph]
    with open(os.path.join(workdir, "look_graph.txt"), "w", encoding="utf-8") as f: f.write(gph)
    new = ffmpeg_major() >= 7
    return ["-/filter_complex" if new != alt else "-filter_complex_script", "look_graph.txt"]
def look_still(src_img, look, out_dir, sample_line=None):
    """Кадр до/после для предпросмотра полировки: два jpg в out_dir."""
    W = H = None
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", src_img], capture_output=True, text=True)
    try: st0 = json.loads(r.stdout)["streams"][0]; W, H = int(st0["width"]), int(st0["height"])
    except Exception: raise RuntimeError(tx("Не удалось прочитать кадр: ") + (r.stderr or "")[-300:])
    before, after = os.path.join(out_dir, "before.jpg"), os.path.join(out_dir, "after.jpg")
    sc = "scale='min(720,iw)':-2"
    r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-i", src_img, "-vf", sc, "-frames:v", "1", "-q:v", "3", before], capture_output=True, text=True, cwd=out_dir)
    if r.returncode: raise RuntimeError("ffmpeg: " + r.stderr[-300:])
    lk = look or {}; fx = {}
    if (lk.get("glitch") or "off") != "off" or (lk.get("glitch_times") or "").strip(): fx["glitch"] = (None, [])          # в предпросмотре сбой включён на весь кадр
    if (lk.get("lyrics") or "off") != "off": fx["lines"] = [{"t0": 0.0, "t1": 30.0, "text": sample_line or "This is how the lyrics will look"}]
    gph = look_graph(dict(lk, fade_in=0), W, H, out_dir, fx=fx, preview=True) or "[0:v]null[v]"
    r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-loop", "1", "-i", src_img, "-filter_complex", gph + ";[v]" + sc + "[o]", "-map", "[o]", "-frames:v", "1", "-q:v", "3", after],
                       capture_output=True, text=True, cwd=out_dir)
    if r.returncode: raise RuntimeError(tx("Полировка: ffmpeg не принял фильтры: ") + r.stderr[-400:])
    return before, after

def r_look_preview(d):
    p = migrate_project(d["project"])
    if not tool("ffmpeg"): raise ValueError(tx("Не найден ffmpeg/ffprobe: добавьте в PATH или укажите путь в настройках"))
    tmp = tempfile.mkdtemp(prefix="lily_look_"); src = None; where = ""
    try:
        order = sorted(p.get("slots", []), key=lambda s: (s["n"] != int(d.get("n") or 0), s["n"]))
        for sl in order:
            tk = pick_take(sl)
            if tk and tk.get("clip_local") and os.path.exists(os.path.join(DATA, tk["clip_local"])):
                vid = os.path.join(DATA, tk["clip_local"]); dur = probe(vid)["dur"] or 1.0; src = os.path.join(tmp, "src.png")
                subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{dur * 0.5:.3f}", "-i", vid, "-frames:v", "1", src], capture_output=True)
                where = tx("клип {0}, дубль {1}", sl["n"], tk["id"]); break
        if not src or not os.path.exists(src):                     # клипов ещё нет: картинка сцены или персонажа
            sc = find("scenes", p.get("scene_id")); ch = next((m["char"] for m in members(p) if m["char"].get("img_main")), None)
            if sc and sc.get("img"): src = file_path("scenes", sc["img"]); where = tx("картинка сцены (клипов ещё нет)")
            elif ch: src = file_path("chars", ch["img_main"]); where = tx("картинка персонажа (клипов ещё нет)")
            else: raise ValueError(tx("Нет кадра для предпросмотра: ни готовых клипов, ни картинок"))
        song = find("songs", p.get("song_id")); ll = lyric_lines(p, song) if song else []
        b, a = look_still(src, p.get("look"), tmp, ll[len(ll) // 2]["text"] if ll else None)
        enc = lambda f: "data:image/jpeg;base64," + base64.b64encode(open(f, "rb").read()).decode()
        return {"before": enc(b), "after": enc(a), "where": where}
    finally: shutil.rmtree(tmp, ignore_errors=True)

def stitch_project(pid):
    proj = find("projects", pid); st = DB["settings"]
    if not proj: raise RuntimeError(tx("Нет такого проекта"))
    if not tool("ffmpeg") or not tool("ffprobe"): raise RuntimeError(tx("Не найден ffmpeg/ffprobe: добавьте в PATH или укажите путь в настройках"))
    slots = proj["slots"]; song = find("songs", proj["song_id"]); a = song["analysis"]
    if not slots or [s["n"] for s in slots] != list(range(1, len(slots) + 1)): raise RuntimeError(tx("Склейка ждёт клипы 1..N подряд"))
    miss = [s["n"] for s in slots if not s.get("takes")]
    if miss: raise RuntimeError(tx("Не готовы клипы: {0}", miss))
    d = os.path.join(DATA, "renders", safe_name(proj["name"])); os.makedirs(d, exist_ok=True)
    for s in slots:
        tk = pick_take(s)
        if not tk.get("clip_local") or not os.path.exists(os.path.join(DATA, tk["clip_local"])):
            log(tx("Скачиваю клип {0} (дубль {1}) из ComfyUI...", f"{s['n']:02d}", tk['id'])); find_host(wait=True); download_clip(proj, s, tk); save_db()
    srcs = []; lock_rep = []
    for s in slots:                                                   # 5.2: «камера на голове» — стабилизированная копия вместо клипа
        p0 = os.path.join(DATA, pick_take(s)["clip_local"])
        if slot_headlock(proj, song, s):
            try: p0 = headlock_clip(proj, s, pick_take(s), lock_rep)
            except Exception as e: lock_rep.append(tx("  клип {0}: камера на голове не получилась: {1}", f"{s['n']:02d}", e))
        srcs.append(p0)
    if lock_rep: save_db()
    info = [probe(x) for x in srcs]
    fpsF = info[0]["fps"]; fps = float(fpsF); W, Hh = info[0]["w"], info[0]["h"]
    ci = clip_info(proj, song); slot_len = ci["slot"]; total_slots = len(a["energy"]) // ci["bars"]
    full = len(slots) == total_slots
    t_end = a["duration"] if full else slots[-1]["start"] + slot_len
    B = [0] + [int(round(s["start"] * fps)) for s in slots[1:]] + [int(round(t_end * fps))]
    lead = int(round(slots[0]["start"] * fps)); fade = float(st.get("fade_out") or 0)
    rep = [tx("Таймлайн: {0} клипов, fps {1}, итог {2} с ({3} кадров); песня {4} с", len(slots), f"{fps:g}", f"{t_end:.2f}", B[-1], f"{a['duration']:.2f}")]
    if lock_rep: rep += [tx("Камера на голове:")] + lock_rep
    segs = []; meta = []
    tf = int(st.get("transition_frames") if st.get("transition_frames") is not None else 4)   # 0 = жёсткие склейки
    for i, s in enumerate(slots):
        F = B[i + 1] - B[i]; clip_frames = info[i]["frames"]; need = F - (lead if i == 0 else 0)
        hold = need - clip_frames
        flag = "" if abs(clip_frames - ci["frames"]) <= 1 and info[i]["fps"] == fpsF else tx("  ← длина/частота кадров отличается от ожидаемой ({0} кадра)!", ci['frames'])
        if pick_take(s).get("quality") == "draft": flag += tx("  (черновик)")
        rep.append(tx("  клип {0} (дубль {1}): {2} кадров, слот {3} кадров, {4} кадров{5}", f"{s['n']:02d}", pick_take(s)['id'], clip_frames, F, tx("удержание последнего кадра ") + str(hold) if hold > 0 else tx("обрезка ") + str(-hold), flag))
        pre = [f"fps={fpsF}"]
        if st.get("clean_first_frame") is not False:   # null из интерфейса = включено   # H3 иногда кладёт в нулевой кадр склейку референсов — заменяем его первым кадром
            pre = ["trim=start_frame=1", "setpts=PTS-STARTPTS", "tpad=start=1:start_mode=clone"] + pre
        scale = f"scale={W}:{Hh}:flags=lanczos"
        if (info[i]["w"], info[i]["h"]) != (W, Hh): pre.append(scale)
        post = [f"tpad=start={lead if i == 0 else 0}:start_mode=clone:stop={max(F, 1)}:stop_mode=clone", "setsar=1"]
        if i == len(slots) - 1 and fade > 0: post.append(f"fade=t=out:st={max(F / fps - fade, 0):.3f}:d={fade}")
        seg = os.path.join(d, f"seg_{s['n']:02d}.mp4"); src = srcs[i]
        ov = overlay_spec(s)
        if ov:   # двойная экспозиция: второй дубль проявляется поверх выбранного на отрезке [from, to]
            otk = ov["take"]; osrc = os.path.join(DATA, otk["clip_local"]); op = ov["opacity"]; fd = ov["fade"]; a0 = max(ov["from"] - fd, 0); a1 = ov["to"]
            opre = [x for x in pre if not x.startswith("scale=")] + [scale]
            fades = f",fade=t=in:st={a0:.3f}:d={fd:.3f}:alpha=1,fade=t=out:st={a1:.3f}:d={fd:.3f}:alpha=1" if fd > 0 else ""   # 0 = жёсткая склейка камеры
            fc = (f"[0:v]{','.join(pre)}[b];[1:v]{','.join(opre)},format=rgba,colorchannelmixer=aa={op:.3f}{fades}[o];"
                  f"[b][o]overlay=eof_action=pass:enable='between(t,{a0:.3f},{a1 + fd:.3f})',{','.join(post)}[v]")
            cmd = [tool("ffmpeg"), "-y", "-v", "error", "-i", src, "-i", osrc, "-filter_complex", fc, "-map", "[v]", "-an"]
            rep.append(tx("      + {0} дубля {1} с {2} по {3} с (прозрачность {4}, переход {5} с)", tx("вставка") if op >= 0.99 and fd == 0 else tx("наложение"), otk['id'], f"{ov['from']:.2f}", f"{ov['to']:.2f}", f"{op:.2f}", f"{fd:.2f}"))
        else:
            cmd = [tool("ffmpeg"), "-y", "-v", "error", "-i", src, "-an", "-vf", ",".join(pre + post)]
        real = min(F, (lead if i == 0 else 0) + clip_frames); meta.append({"F": F, "real": real, "gap": F - real})
        enc = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0"] if tf > 0 else ["-c:v", "libx264", "-preset", str(st.get("preset") or "medium"), "-crf", str(st.get("crf") or 14)]
        cmd += ["-frames:v", str(F)] + enc + ["-pix_fmt", "yuv420p", "-r", str(fpsF), seg]
        log(tx("Склейка: кодирую сегмент {0}/{1}", f"{s['n']:02d}", len(slots)))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode: raise RuntimeError(tx("ffmpeg (сегмент): ") + r.stderr[-400:])
        segs.append(seg)
    if tf > 0: segs = soften_cuts(segs, meta, fpsF, tf, st, rep)
    lst = os.path.join(d, "list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for p in segs: f.write("file '" + p.replace("\\", "/").replace("'", "'\\''") + "'\n")
    joined = os.path.join(d, "joined_video.mp4")
    r = subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(tx("ffmpeg (склейка): ") + r.stderr[-400:])
    out = os.path.join(d, safe_name(proj["name"]) + "_final.mp4"); dur = B[-1] / fps
    card = credit_card_filter(d, Hh, dur); look = proj.get("look") if look_active(proj.get("look")) else None
    fin = float((look or {}).get("fade_in") or 0); fx = look_fx(look, proj, song, rep) if look else {}
    def final_cmd(card, look, alt=False):
        gph = look_graph(look, W, Hh, d, card, fx) if (card or look) else None
        vc = (fc_args(gph, d, alt) + ["-map", "[v]", "-c:v", "libx264", "-preset", str(st.get("preset") or "medium"), "-crf", str(st.get("crf") or 14), "-pix_fmt", "yuv420p"]
              if gph else ["-map", "0:v:0", "-c:v", "copy"])
        c = [tool("ffmpeg"), "-y", "-v", "error", "-i", joined, "-i", file_path("songs", song["file"])] + vc + ["-map", "1:a:0", "-c:a", "aac", "-b:a", "256k", "-t", f"{dur:.4f}", "-movflags", "+faststart"]
        af = ([f"afade=t=in:st=0:d={fin:.2f}"] if look and fin > 0 else []) + ([f"afade=t=out:st={max(dur - fade, 0):.3f}:d={fade}"] if fade > 0 else [])
        if af: c += ["-af", ",".join(af)]
        return c + credit_meta_args(proj) + [out]
    if card or look: log(tx("Склейка: {0} (перекодирую видео один раз)", " + ".join(([tx("полировка")] if look else []) + ([tx("плашка в титрах")] if card else []))))
    r = subprocess.run(final_cmd(card, look), capture_output=True, text=True, cwd=d)
    if r.returncode and re.search(r"Unrecognized option|Option not found|filter_complex_script", r.stderr or ""):    # другой ffmpeg: граф из файла другой опцией
        r = subprocess.run(final_cmd(card, look, alt=True), capture_output=True, text=True, cwd=d)
    if r.returncode and card:
        log(tx("Плашка в титрах не получилась (ffmpeg без drawtext/шрифта?), собираю без неё: ") + r.stderr[-200:]); card = None
        r = subprocess.run(final_cmd(None, look), capture_output=True, text=True, cwd=d)
    if r.returncode and look:
        log(tx("Полировка не получилась, собираю без неё: ") + r.stderr[-300:]); rep.append(tx("Полировка: не применилась (подробности в журнале)")); look = None
        r = subprocess.run(final_cmd(card, None), capture_output=True, text=True, cwd=d)
    if r.returncode: raise RuntimeError(tx("ffmpeg (звук): ") + r.stderr[-400:])
    if look: rep.append(tx("Полировка: {0}", look_summary(look)))
    if st.get("credit_meta") is not False: rep.append(tx("Подпись: метаданные Lily Cut записаны") + (tx(" + плашка в титрах") if card else ""))
    for p in segs + [lst, joined, os.path.join(d, "credit_font.ttf"), os.path.join(d, "credit_text.txt"), os.path.join(d, "look.cube"), os.path.join(d, "look_graph.txt")] + \
             [os.path.join(d, f) for f in os.listdir(d) if re.match(r"lyr_(\d{3}\.txt|font\.\w+)$", f)]:
        try: os.remove(p)
        except OSError: pass
    mark_video(out, rep)
    pr = probe(out)
    rep.append(tx("Готово: {0}: {1} кадров, {2} с. Звук: оригинальная песня целиком, без пропусков.", os.path.basename(out), pr['frames'], f"{pr['dur']:.2f}"))
    proj["final"] = os.path.relpath(out, DATA).replace("\\", "/"); proj["stitch_report"] = "\n".join(rep); save_db()
    for line in rep: log(line)
    return proj["final"]

def stitch_async(pid):
    def run():
        with LOCK: JOB["status"] = "stitching"
        try: stitch_project(pid); status = "done"
        except Exception as e: log(tx("ОШИБКА склейки: ") + str(e)); status = "error"
        with LOCK: JOB["status"] = status
    threading.Thread(target=run, daemon=True).start()

def render_worker(pid):                                              # статус «running» уже поставил start_render
    try:
        proj = find("projects", pid); st = DB["settings"]
        wf0 = json.load(open(st["workflow_api"], encoding="utf-8"))
        migrate_project(proj); song = find("songs", proj["song_id"]); refs = build_refs(proj)
        if not refs: raise RuntimeError(tx("В проекте нет участников"))
        slot_refs = {sl["n"]: build_refs(proj, slot_scene_id(proj, song, sl)) for sl in proj["slots"]}   # у сюжетных кадров своя сцена
        for rr in [refs] + list(slot_refs.values()):
            if len(rr) > 9: raise RuntimeError(tx("Слишком много референсов ({0}): H3 принимает до 9. Уберите картинки лиц или участников.", len(rr)))
            for r in rr:
                if not r["file"]: raise RuntimeError(tx("Нет картинки: {0}", r['label']))
        if not find_host(wait=True): raise Fatal(tx("Остановлено"))
        up = {}
        for r in [r for rr in [refs] + list(slot_refs.values()) for r in rr]:
            if (r["kind"], r["file"]) not in up: up[(r["kind"], r["file"])] = upload_comfy(file_path(r["kind"], r["file"]), "studio_" + r["file"])
        names = [up[(r["kind"], r["file"])] for r in refs]
        slot_names = {n: [up[(r["kind"], r["file"])] for r in rr] for n, rr in slot_refs.items()}
        audio = upload_comfy(file_path("songs", song["file"]), "studio_" + song["file"])
        log(tx("Файлы загружены в ComfyUI: {0}", list(up.values()) + [audio]))
        vmode = proj.get("vocal_audio") or "boost"; vaudio = audio
        if vmode != "mix" and song.get("vocal_file") and any(slot_sings(proj, song, sl) for sl in proj["slots"]):
            vp = vocal_audio_file(song, vmode); vaudio = upload_comfy(vp, "studio_" + os.path.basename(vp))
            log(tx("Звук для вокальных клипов ({0}): {1}", tx("усиленный вокал") if vmode == 'boost' else tx("только вокал"), vaudio))
        mode = proj.get("render_mode") or ""; fin_todo = lambda: [sl for sl in proj["slots"] if sl.get("finalize")]
        if mode in ("draft", "final") and not draft_flags(wf0): raise Fatal(tx("В workflow нет переключателя черновика (нода Boolean со словом «ЧЕРНОВИК» или «draft» в названии): режим «черновик / чистовик» недоступен"))
        save_lat = mode == "draft" and bool(latent_tap(wf0)) and comfy_has(CKPT_SAVE)
        if mode == "draft": log(tx("Черновик: только проход 1 (движение). ") + (tx("Латент сохраняется: чистовик досчитает только детали.") if save_lat else tx("Ноды T8 для сохранения латента не найдены: чистовик пересчитает клип целиком с тем же seed.")))
        left_all = lambda: sum(max(target_takes(proj, sl) - len(sl.get("takes", [])), 0) for sl in proj["slots"]) + len(fin_todo())
        total_todo = left_all(); done_now = 0; JOB["take_times"] = []
        if total_todo: log(tx("К рендеру: {0} дублей ({1} клипов)", total_todo, len(proj['slots'])))
        while not JOB["stop"]:
            need = [(len(sl.get("takes", [])), sl["n"], sl) for sl in proj["slots"] if len(sl.get("takes", [])) < target_takes(proj, sl)]
            src = None
            if need: slot = min(need, key=lambda x: (x[0], x[1]))[2]   # сначала у всех по первому дублю, потом по второму и т.д.
            else:                                                    # затем чистовики из выбранных черновиков
                fl = fin_todo()
                if not fl: break
                slot = fl[0]; src = next((t for t in slot.get("takes", []) if t["id"] == slot["finalize"]), None)
                if not src: slot.pop("finalize", None); save_db(); continue
            with LOCK: JOB["current"] = slot["n"]
            prompt = compose(proj, slot); tid = max([t["id"] for t in slot.get("takes", [])] + [0]) + 1; t_start = time.time()
            for attempt in range(1, int(st["max_attempts"]) + 1):
                try:
                    sings = slot_sings(proj, song, slot)
                    if src:                                          # чистовик: seed черновика; латент черновика (если есть), при повторе — без него
                        seed = src["seed"] if src.get("seed") is not None else random.randint(0, 2**53); q = "final"
                        lat = src.get("latent") if attempt == 1 and src.get("latent") and latent_tap(wf0) and comfy_has(CKPT_LOAD) else None
                    else: seed, q, lat = random.randint(0, 2**53), (mode or None), None
                    wf = patch_workflow(wf0, proj, slot, prompt, slot_names.get(slot["n"], names), vaudio if sings else audio, take=tid, seed=seed,
                                        mode=q, latent=lat, save_latent=save_lat and not src)
                    log(tx("Клип {0}, дубль {1}: отправка (старт трека {2} с){3}", f"{slot['n']:02d}", tid, slot['start'], tx(" 🎤 поёт") if sings else '')
                        + ((tx(" · чистовик из черновика {0}", src["id"]) + (tx(" (латент черновика)") if lat else tx(" (тот же seed, целиком)"))) if src else (tx(" · черновик") if q == "draft" else "")))
                    texts = {}; files = run_prompt(wf, texts); take = {"id": tid, "files": files, "seed": seed, "clip_local": None, "thumbs": [], "time": now()}
                    if q: take["quality"] = q
                    if src: take["from_draft"] = src["id"]
                    if save_lat and not src:
                        lp = latent_from_texts(texts)
                        if lp: take["latent"] = lp
                        else: log(tx("Клип {0}: латент черновика не сохранился (чистовик пересчитает клип целиком)", f"{slot['n']:02d}"))
                    slot.setdefault("takes", []).append(take); slot["done"] = True
                    if not slot.get("pick") or src: slot["pick"] = tid
                    if src: slot.pop("finalize", None)
                    save_db(); log(tx("Клип {0}, дубль {1} готов: {2}", f"{slot['n']:02d}", tid, files))
                    try: download_clip(proj, slot, take); save_db()
                    except Exception as e: log(tx("Клип {0}: не удалось скачать копию ({1}); попробую при склейке", f"{slot['n']:02d}", e))
                    JOB["take_times"].append(time.time() - t_start); done_now += 1
                    left = max(left_all(), 0)
                    eta = (sum(JOB["take_times"]) / len(JOB["take_times"])) * left
                    th = [os.path.join(DATA, x) for x in take.get("thumbs", [])]
                    notify("clip", tx("Клип {0}, дубль {1} готов ({2}/{3}). Осталось {4}, примерно {5}.", f"{slot['n']:02d}", tid, done_now, total_todo, left, human(eta)) if left else tx("Клип {0}, дубль {1} готов — это был последний.", f"{slot['n']:02d}", tid), th[1] if len(th) > 1 else None)
                    break
                except RuntimeError as e:
                    if isinstance(e, Fatal): raise
                    log(tx("Клип {0}, попытка {1}: {2}", f"{slot['n']:02d}", attempt, e))
                except Exception as e:
                    log(tx("Клип {0}, попытка {1}: {2}", f"{slot['n']:02d}", attempt, e))
                    if attempt == int(st["max_attempts"]): raise RuntimeError(tx("Клип {0} не удалось сделать", slot['n']))
        proj["status"] = "done" if all(s.get("takes") for s in proj["slots"]) else "paused"; save_db()
        with LOCK: JOB["status"] = proj["status"]
        log(tx("Все клипы готовы.") if proj["status"] == "done" else tx("Пауза."))
        multi = any(target_takes(proj, sl) > 1 for sl in proj["slots"])
        if proj["status"] == "done" and multi:
            log(tx("Дубли готовы: выберите лучшие и нажмите «Склеить видео».")); notify("done", tx("Проект «{0}»: все дубли готовы ({1} за этот запуск). Откройте Lily Cut, выберите лучшие дубли и склейте видео.", proj['name'], done_now))
        elif proj["status"] == "done" and st.get("auto_stitch"):
            log(tx("Автосклейка..."))
            with LOCK: JOB["status"] = "stitching"                   # иначе ручная склейка или новый рендер запустятся поверх
            try: stitch_project(pid); notify("done", tx("Проект «{0}»: все клипы готовы и склеены: {1}", proj['name'], proj.get('final')))
            except Exception as e: log(tx("ОШИБКА склейки: ") + str(e)); notify("error", tx("Ошибка склейки: ") + str(e))
            with LOCK: JOB["status"] = proj["status"]
        elif proj["status"] == "done": notify("done", tx("Проект «{0}»: все клипы готовы.", proj['name']))
    except Exception as e:
        log(tx("ОШИБКА: ") + str(e)); notify("error", tx("Ошибка рендера: {0}", e)); proj = find("projects", pid)
        if proj: proj["status"] = "error"; save_db()
        with LOCK: JOB["status"] = "error"

def start_render(pid):
    if JOB["status"] == "running": raise RuntimeError(tx("Рендер уже идёт"))
    if JOB["status"] == "stitching": raise RuntimeError(tx("Подождите: сейчас идёт рендер или склейка"))
    proj = find("projects", pid)
    if not proj: raise RuntimeError(tx("Нет такого проекта"))
    if not DB["settings"]["workflow_api"] or not os.path.exists(DB["settings"]["workflow_api"]): raise RuntimeError(tx("Укажите workflow_api.json в настройках"))
    with LOCK:                                                       # проверка и захват одним шагом: двойной клик не запустит вторую очередь
        if JOB["status"] == "running": raise RuntimeError(tx("Рендер уже идёт"))
        if JOB["status"] == "stitching": raise RuntimeError(tx("Подождите: сейчас идёт рендер или склейка"))
        JOB.update(project=pid, status="running", stop=False, current=None)
    try:
        proj["status"] = "running"; save_db()
        threading.Thread(target=render_worker, args=(pid,), daemon=True).start()
    except Exception:
        with LOCK: JOB["status"] = "error"
        raise

# ----------------------------------------------------------------------------- HTTP
def job_eta():
    tt = JOB.get("take_times") or []; proj = find("projects", JOB.get("project")) if JOB.get("project") else None
    if not tt or not proj or JOB.get("status") != "running": return None
    left = sum(max(target_takes(proj, sl) - len(sl.get("takes", [])), 0) for sl in proj["slots"])
    return int(sum(tt) / len(tt) * left)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, o, code=200):
        b = json.dumps(o, ensure_ascii=False).encode("utf-8"); self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path); p = unquote(u.path)
        if p in ("/", "/index.html"):
            lg = (DB["settings"].get("ui_lang") or "") if DB["settings"].get("ui_lang") in LANGS else ""
            inj = "window.I18N=" + json.dumps(_loc(lg) if lg and lg != "ru" else {}, ensure_ascii=False).replace("</", "<\\/") + ";window.UI_LANG=" + json.dumps(lg) + ";window.LANGS=" + json.dumps(LANGS, ensure_ascii=False) + ";"
            b = open(os.path.join(HERE, "studio_ui.html"), "r", encoding="utf-8").read().replace("/*__I18N__*/", inj, 1).encode("utf-8"); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p == "/api/state":
            with LOCK:
                return self.send_json({"characters": DB["characters"], "instruments": DB["instruments"], "scenes": DB["scenes"], "songs": DB["songs"], "projects": DB["projects"],
                    "settings": DB["settings"], "langs": LANGS, "version": LILYCUT_VERSION, "templates": [{k: t[k] for k in ("id", "title", "energy", "event", "mode", "risk", "start", "end", "requires", "members", "group_ok", "vocal", "min_singers") } | {"closeup": bool(t.get("closeup")), "sing_ok": bool(t.get("sing_ok")), "headlock": bool(t.get("headlock"))} for t in TEMPLATES],
                    "job": {**{k: JOB[k] for k in ("project", "status", "current")}, "eta_s": job_eta()}, "log": JOB["log"][-60:]})
        mr = re.match(r"^/files/renders/([^/]+)/([^/]+)$", p)
        if mr and os.path.exists(os.path.join(DATA, "renders", os.path.basename(mr.group(1)), os.path.basename(mr.group(2)))):
            fp = os.path.join(DATA, "renders", os.path.basename(mr.group(1)), os.path.basename(mr.group(2)))
            self.send_response(200); self.send_header("Content-Type", "image/jpeg" if fp.lower().endswith(".jpg") else "video/mp4"); self.send_header("Content-Length", str(os.path.getsize(fp))); self.end_headers()
            with open(fp, "rb") as f: shutil.copyfileobj(f, self.wfile)
            return
        ml = re.match(r"^/locales/([a-z]{2})\.json$", p)
        if ml:
            return self.send_json(_loc(ml.group(1)) if ml.group(1) in LANGS else {})
        m = re.match(r"^/files/(chars|scenes|songs)/([^/]+)$", p)
        if m and os.path.exists(file_path(m.group(1), os.path.basename(m.group(2)))):
            b = open(file_path(m.group(1), os.path.basename(m.group(2))), "rb").read(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"); r = ROUTES[urlparse(self.path).path](d); self.send_json(r if r is not None else {"ok": True})
        except KeyError: self.send_json({"error": "unknown route"}, 404)
        except Exception as e:
            traceback.print_exc(); self.send_json({"error": str(e)}, 400)

def r_entity(d):
    kind = d["kind"]; item = d["item"]
    if kind not in ("characters", "instruments", "scenes"): raise ValueError("kind")
    with LOCK:
        if not item.get("id"): item["id"] = uuid.uuid4().hex[:8]; DB[kind].append(item)
        else:
            cur = find(kind, item["id"])
            if cur is None: DB[kind].append(item)
            else: cur.update(item)
        save_db()
    return find(kind, item["id"])
def r_entity_delete(d):
    with LOCK: DB[d["kind"]][:] = [x for x in DB[d["kind"]] if x["id"] != d["id"]]; save_db()
def r_upload(d):
    kind, id_, field = d["kind"], d["id"], d["field"]; folder = {"characters": "chars", "scenes": "scenes"}[kind]
    fn = save_file(folder, d["filename"], d["data"])
    with LOCK: find(kind, id_)[field] = fn; save_db()
    return {"file": fn}
def r_cast_upload(d):
    """5.2: картинка образа участника для проекта (папка chars). Проект сохраняет имя файла в cast[i].look_img."""
    if not str(d.get("filename") or "").lower().endswith((".png", ".jpg", ".jpeg", ".webp")): raise ValueError(tx("Нужна картинка png, jpg или webp"))
    return {"file": save_file("chars", d["filename"], d["data"])}
def r_song_add(d):
    fn = save_file("songs", d["filename"], d["data"]); s = {"id": uuid.uuid4().hex[:8], "name": d.get("name") or d["filename"], "file": fn, "analysis": None}
    with LOCK: DB["songs"].append(s); save_db()
    return s
def r_song_analyze(d):
    s = find("songs", d["id"]); a = analyze(file_path("songs", s["file"]), bpm=d.get("bpm") or None, t_first=d.get("t_first") if d.get("t_first") not in (None, "") else None)
    if s.get("vocal_file") and os.path.exists(file_path("songs", s["vocal_file"])): a.update(vocal_activity(file_path("songs", s["vocal_file"]), a))
    with LOCK: s["analysis"] = a; restructure(s); save_db()
    return s
def r_song_vocals(d):
    """Вокальная дорожка песни: загрузить файл (data), выделить Demucs (demucs=true) или убрать (remove=true). Затем активность по долям."""
    s = find("songs", d["id"])
    if not s: raise ValueError(tx("Нет такого трека"))
    if d.get("remove"):
        with LOCK:
            s.pop("vocal_file", None)
            if s.get("analysis"):
                for k in ("vocal_beats", "vocal_bars", "vocal_when"): s["analysis"].pop(k, None)
            save_db()
        return s
    if d.get("data"): fn = save_file("songs", d["filename"], d["data"])
    elif d.get("demucs"): fn = separate_vocals(s)
    else: fn = s.get("vocal_file")
    if not fn: raise ValueError(tx("Загрузите вокальную дорожку или нажмите «Выделить вокал (Demucs)»"))
    with LOCK: s["vocal_file"] = fn; save_db()
    if not s.get("analysis"): return dict(s, note=tx("Вокал сохранён. Теперь нажмите «Анализировать» у песни: активность вокала посчитается вместе с тактами."))
    va = vocal_activity(file_path("songs", fn), s["analysis"])
    with LOCK: s["analysis"].update(va); restructure(s); save_db()
    return s
def restructure(song):
    """Текст песни уже размечен: после нового анализа/вокала пересчитать время секций тем же способом."""
    stc = song.get("structure")
    if stc and stc.get("timed") and song.get("lyrics_text"): song["structure"] = build_structure(song, stc.get("method") or "auto")
def lyric_key(t):
    """Слова строки без пометок в скобках: «(whisper) Hello» и «Hello» — одна и та же строка."""
    return " ".join(_toks(re.sub(r"\([^)]*\)", " ", t)) or _toks(t))
def remap_lyrics_fix(old_lines, new_lines, fix):
    """5.2.4: правка текста не сбрасывает ручные правки времени. -> (правки по новым номерам строк, сколько потеряно, сколько строк узнано)."""
    A, B = [lyric_key(l["text"]) for l in old_lines], [lyric_key(l["text"]) for l in new_lines]; mp = {}
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if op == "equal": mp.update({a0 + k: b0 + k for k in range(a1 - a0)})
        elif op == "replace" and a1 - a0 == b1 - b0:             # строку чуть переписали
            for k in range(a1 - a0):
                if difflib.SequenceMatcher(None, A[a0 + k], B[b0 + k]).ratio() >= 0.6: mp[a0 + k] = b0 + k
    out = {str(mp[int(k)]): v for k, v in (fix or {}).items() if int(k) in mp}
    return out, len(fix or {}) - len(out), len(mp)
def r_song_lyrics(d):
    """Текст песни с тегами: сохранить (text) и/или разметить по времени (align: auto | whisper | vocal)."""
    s = find("songs", d["id"])
    if not s: raise ValueError(tx("Нет такого трека"))
    if "text" in d and (d.get("text") or "") != (s.get("lyrics_text") or ""):
        old = song_structure(s); txt = d.get("text") or ""; fx, lost, same = {}, 0, 0
        if old: fx, lost, same = remap_lyrics_fix(old["lines"], parse_lyrics(txt)["lines"], s.get("lyrics_fix"))
        with LOCK:
            s["lyrics_text"] = txt; s.pop("lyrics_fix", None)
            if fx: s["lyrics_fix"] = fx
            s["structure"] = build_structure(s, (old.get("method") or "auto") if same else "none"); save_db()
        if old and not s["structure"].get("timed"): log(tx("Текст песни «{0}» изменён: время строк сброшено, разметьте его заново", s["name"]))
        elif lost: log(tx("Текст песни «{0}» изменён: ручных правок времени потеряно: {1}", s["name"], lost))
    al = d.get("align")
    if al:
        if not (s.get("lyrics_text") or "").strip(): raise ValueError(tx("Сначала вставьте текст песни"))
        if not s.get("analysis"): raise ValueError(tx("Сначала проанализируйте песню"))
        if al == "whisper" and (d.get("refresh") or not s.get("words")):
            src = file_path("songs", s["vocal_file"]) if s.get("vocal_file") else file_path("songs", s["file"])
            words = transcribe_words(src)
            with LOCK: s["words"] = words; save_db()
        if al == "vocal" and not (s["analysis"] or {}).get("vocal_beats"): raise ValueError(tx("Для разметки по вокалу нужна вокальная дорожка (блок «🎤 Вокальная дорожка» выше)"))
        stc = build_structure(s, al)
        if not stc["timed"]: raise ValueError(tx("Не получилось разметить: нет слов Whisper и нет вокальной дорожки"))
        with LOCK: s["structure"] = stc; save_db()
        log(tx("Текст песни «{0}»: строк {1}, секций {2}, разметка: {3}{4}", s["name"], len(stc["lines"]), len(stc["sections"]), stc["method"], tx(", совпало слов {0}%", int(stc["match"] * 100)) if stc["method"] == "whisper" else ""))
    elif "text" in d and not s.get("structure"):
        with LOCK: s["structure"] = build_structure(s, "none"); save_db()
    return s
def r_song_lyrics_fix(d):
    """Ручная правка начала строки (t0 в секундах песни; пусто — убрать правку)."""
    s = find("songs", d["id"]); stc = (s or {}).get("structure")
    if not stc or not stc.get("timed"): raise ValueError(tx("Сначала разметьте текст по времени"))
    k = str(int(d["line"])); fx = dict(s.get("lyrics_fix") or {})
    if d.get("t0") in (None, ""): fx.pop(k, None)
    else: fx[k] = round(float(d["t0"]), 2)
    with LOCK: s["lyrics_fix"] = fx; s["structure"] = build_structure(s, stc.get("method") or "auto"); save_db()
    return s
def r_song_delete(d):
    with LOCK: DB["songs"][:] = [x for x in DB["songs"] if x["id"] != d["id"]]; save_db()
def r_plan(d):
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    if not members(p): raise ValueError(tx("Добавьте хотя бы одного участника (персонаж + инструмент)"))
    if not song or not song.get("analysis"): raise ValueError(tx("Сначала проанализируйте песню"))
    p["bars"] = int(p.get("bars") or 4); p["plan_id"] = uuid.uuid4().hex[:8]
    slots = build_slots(song, p["bars"]); auto_pick(slots, p, int(p.get("seed") or 1)); apply_story(p, song, slots); p["slots"] = slots
    for s in slots: s["prompt"] = compose(p, s)
    annotate_vocals(p, slots)
    return {"slots": slots, "refs": build_refs(p), "plan_id": p["plan_id"], "bars": p["bars"]}
def annotate_vocals(p, slots):
    """Для интерфейса: вокал в клипе и кто поёт (с учётом авто-режима)."""
    ms = members(p); song = find("songs", p.get("song_id")); q = dict(p, slots=slots); show_sec = bool(song_structure(song) or story_on(p))
    for s in slots:
        v = slot_vox(q, song, s); sing, whole, parts = sing_plan(q, s, ms, v, song); tpl = TPL.get(s.get("template"))
        if not sing and tpl and tpl.get("vocal") and singer_idx(ms) and str(s.get("singer") or "") != "none": sing, whole, parts = singer_idx(ms)[:1], True, None
        if tpl and tpl["mode"] == "story":                        # в сюжетном кадре поют только те, кто в кадре (и если в раскадровке sing)
            sing = story_singers(q, s, song, ms, sing)
        s["vox"] = dict(v, whole=whole); s["singing"] = [ms[i]["char"]["name"] for i in sing]
        key, sec = slot_section(q, song, s) if show_sec else (None, None)
        s["sec_name"] = sec["name"] if sec else ""
        s["parts_view"] = [{"who": join_names([ms[i]["char"]["name"] for i in pp["who"]]), "s": pp["s"], "e": pp["e"], "text": pp["text"], "backing": pp["backing"]} for pp in parts] if parts else []
def r_compose(d):
    p = migrate_project(d["project"]); N = max(len(members(p)), 1)
    for s in p["slots"]: s["focus"] = min(max(int(s.get("focus") or 1), 1), N); s["prompt"] = compose(p, s)
    annotate_vocals(p, p["slots"])
    return {"slots": p["slots"], "refs": build_refs(p)}
def r_project_save(d):
    p = migrate_project(d["project"])
    with LOCK:
        if not p.get("id"): p["id"] = uuid.uuid4().hex[:8]; DB["projects"].append(p)
        else:
            cur = find("projects", p["id"])
            if cur is None: DB["projects"].append(p)
            else:
                if cur.get("plan_id") == p.get("plan_id"):      # тот же план: не затираем дубли и выбор
                    old = {x["n"]: x for x in cur.get("slots", [])}; keep = []
                    for sl in p["slots"]:
                        o = old.get(sl["n"])
                        if o:
                            for k in ("takes", "pick", "done", "files", "clip_local", "want", "finalize"):
                                if k in o: sl[k] = o[k]
                            o.clear(); o.update(sl); keep.append(o)   # тот же объект: рендер, идущий прямо сейчас, не потеряет свой дубль
                        else: keep.append(sl)
                    p["slots"] = keep
                for k in ("final", "stitch_report", "status"):
                    if k in cur: p[k] = cur[k]
                cur.clear(); cur.update(p)
            migrate_project(find("projects", p["id"]))
        for s in p["slots"]:
            for k in ("prompt", "vox", "singing", "sec_name", "parts_view"): s.pop(k, None)
        p.setdefault("status", "draft"); save_db()
    return p
def r_project_delete(d):
    with LOCK: DB["projects"][:] = [x for x in DB["projects"] if x["id"] != d["id"]]; save_db()
def r_settings(d):
    with LOCK: DB["settings"].update(d); save_db()
def r_start(d): start_render(d["id"])
def r_stitch(d):
    if JOB["status"] in ("running", "stitching"): raise RuntimeError(tx("Подождите: сейчас идёт рендер или склейка"))
    stitch_async(d["id"])
def _slot(d):
    proj = find("projects", d["id"])
    if not proj: raise ValueError(tx("Нет такого проекта"))
    sl = next((x for x in proj["slots"] if x["n"] == int(d["n"])), None)
    if not sl: raise ValueError(tx("Нет такого клипа"))
    return proj, sl
def r_take_pick(d):
    proj, sl = _slot(d)
    with LOCK:
        if not any(t["id"] == int(d["take"]) for t in sl.get("takes", [])): raise ValueError(tx("Нет такого дубля"))
        sl["pick"] = int(d["take"]); save_db()
def r_take_delete(d):
    proj, sl = _slot(d); tid = int(d["take"])
    with LOCK:
        t = next((x for x in sl.get("takes", []) if x["id"] == tid), None)
        if t:
            for rel in [t.get("clip_local"), t.get("lock_local")] + list(t.get("thumbs", [])):
                if rel:
                    try: os.remove(os.path.join(DATA, rel))
                    except OSError: pass
            sl["takes"].remove(t)
        if sl.get("pick") == tid: sl["pick"] = sl["takes"][0]["id"] if sl["takes"] else None
        sl["done"] = bool(sl["takes"]); save_db()
def r_take_add(d):
    proj, sl = _slot(d)
    with LOCK: sl["want"] = max(int(sl.get("want") or 0), len(sl.get("takes", [])) + 1); save_db()
    if JOB["status"] != "running": start_render(proj["id"])
def r_finalize(d):
    """Чистовики из выбранных черновиков: у каждого клипа, где выбран черновик без готового чистовика."""
    proj = find("projects", d["id"])
    if not proj: raise ValueError(tx("Нет такого проекта"))
    if JOB["status"] == "stitching": raise RuntimeError(tx("Подождите: сейчас идёт рендер или склейка"))
    q = []
    with LOCK:
        for sl in proj["slots"]:
            tk = pick_take(sl)
            if tk and tk.get("quality") == "draft" and not any(t.get("from_draft") == tk["id"] for t in sl.get("takes", [])): sl["finalize"] = tk["id"]; q.append(sl["n"])
        save_db()
    if not q: raise ValueError(tx("Нет выбранных черновиков без чистовика"))
    if JOB["status"] != "running": start_render(proj["id"])
    return {"queued": q}
def r_notify_test(d):
    st = DB["settings"]
    if not (st.get("telegram_token") and st.get("telegram_chat_id")) and not st.get("discord_webhook"): raise ValueError(tx("Заполните Telegram (токен и chat id) и/или Discord webhook и сохраните настройки"))
    sent, errs = deliver(tx("Проверка связи: Lily Cut может присылать уведомления сюда."))
    if errs: raise ValueError("; ".join(errs))
    return {"sent": sent}
def r_mark_status(d):
    _TORCH_PY.clear(); return mark_status()
def r_headlock_status(d):
    _CV_PY.clear(); return headlock_status()
def r_mark_detect(d):
    path = (d.get("path") or "").strip().strip('"')
    if not os.path.isfile(path): raise ValueError(tx("Файл не найден: ") + path)
    stt = mark_status()
    if not stt["model_ok"]: raise ValueError(tx("Нет модели VideoSeal: ") + stt["model"])
    if not stt["torch"]: raise ValueError(tx("Не найден Python с torch (укажите путь в Настройках → Подпись роликов)"))
    try: return run_mark(["detect", path])
    except RuntimeError: return run_mark(["detect", path], cpu=True)
def r_stop(d):
    JOB["stop"] = True; log(tx("Останавливаю после текущего клипа..."))
def r_test(d):
    h = find_host()
    if not h: raise ValueError(tx("ComfyUI не найден на: ") + ", ".join(DB["settings"]["hosts"]))
    out = {"host": h}; wp = DB["settings"]["workflow_api"]
    if wp:
        if not os.path.exists(wp): raise ValueError(tx("Файл workflow_api.json не найден: ") + wp)
        wf = json.load(open(wp, encoding="utf-8")); out["nodes"] = api_nodes(wf)
        out["quality"] = {"draft_switch": draft_flags(wf), "latent_tap": latent_tap(wf), "t8_save": comfy_has(CKPT_SAVE), "t8_load": comfy_has(CKPT_LOAD)}
    return out
# ----------------------------------------------------------------------------- автослова: Whisper по вокальной дорожке
def transcribe_words(path):
    """Слова песни с таймкодами через faster-whisper (ставится отдельно: pip install faster-whisper)."""
    try: from faster_whisper import WhisperModel
    except ImportError: raise RuntimeError(tx("Для автослов нужен пакет faster-whisper. Установите его в тот же Python, которым запускаете студию: pip install faster-whisper"))
    st = DB["settings"]; name = st.get("whisper_model") or "medium"
    busy = JOB.get("status") == "running"                       # во время рендера видеокарту не трогаем
    dev = "cpu" if busy else (st.get("whisper_device") or "auto")
    log(tx("Whisper: загружаю модель {0} ({1}). Первый раз она скачается из интернета.", name, tx("процессор") if dev == 'cpu' else dev))
    try: model = WhisperModel(name, device=dev, compute_type="int8" if dev == "cpu" else "default")
    except Exception as e:
        log(tx("Whisper: {0}; пробую на процессоре", e)); model = WhisperModel(name, device="cpu", compute_type="int8")
    log(tx("Whisper: распознаю вокал (на процессоре это несколько минут)..."))
    def run(m):
        segs, info = m.transcribe(path, word_timestamps=True, beam_size=5, condition_on_previous_text=False, language=st.get("whisper_language") or None)
        return [[round(w.start, 3), round(w.end, 3), w.word] for sg in segs for w in (sg.words or [])], info
    try: words, info = run(model)
    except Exception as e:                                       # например, нет библиотек CUDA для видеокарты
        if dev == "cpu": raise
        log(tx("Whisper на видеокарте не пошёл ({0}); считаю на процессоре", e)); words, info = run(WhisperModel(name, device="cpu", compute_type="int8"))
    log(tx("Whisper: язык {0}, слов {1}", info.language, len(words)))
    return words

def r_lyrics_auto(d):
    proj = find("projects", d["id"])
    if not proj: raise RuntimeError(tx("Сначала сохраните проект"))
    song = find("songs", proj["song_id"])
    if not (song and song.get("analysis")): raise RuntimeError(tx("Сначала проанализируйте песню"))
    if d.get("refresh") or not song.get("words"):
        src = file_path("songs", song["vocal_file"]) if song.get("vocal_file") else file_path("songs", song["file"])
        words = transcribe_words(src)
        with LOCK: song["words"] = words; save_db()
    words = song["words"]; L = clip_info(proj, song)["seconds"]; filled = []; kept = []
    with LOCK:
        for sl in proj["slots"]:
            if not slot_sings(proj, song, sl): continue
            t0 = sl["start"]; t1 = t0 + L
            txt = "".join(w[2] for w in words if t0 <= (w[0] + w[1]) / 2 < t1).strip()
            if not txt: continue
            if (sl.get("lyrics") or "").strip() and not d.get("overwrite"): kept.append(sl["n"]); continue
            sl["lyrics"] = txt; sl["override"] = ""; filled.append(sl["n"])
        save_db()
    return {"filled": filled, "kept": kept, "words": len(words)}

def r_export(d):
    p = d["project"]; song = find("songs", p["song_id"]); a = song["analysis"]
    cast = ", ".join(f"{m['char']['name']} ({m['instr']['plays']})" for m in members(migrate_project(p)))
    L = [tx("ПЛАН: {0} | состав: {1}", p['name'], cast), tx("Песня: {0} | {1} BPM | первая доля {2} с | тактов {3} | клипов {4}", song['name'], a['bpm'], a['t_first'], a['nbars'], len(p['slots'])), ""]
    L.append(tx("Клип | Trim start | Такты | Энергия | Событие | Шаблон | Поёт") + tx(" | Секция"))
    annotate_vocals(p, p["slots"])
    for s in p["slots"]: L.append(f"{s['n']:>3} | {s['start']:>9.3f} | {s['bars'][0]}-{s['bars'][1]} | {s['energy']} | {s['event'] or '-'} | {s['template']} | {', '.join(s['singing']) or '-'} | {s.get('sec_name') or '-'}")
    if story_on(p) and (p.get("story") or {}).get("logline"): L += ["", tx("Сюжет: ") + p["story"]["logline"]]
    for s in p["slots"]: L += ["", tx("### КЛИП {0} | trim start {1} с", f"{s['n']:02d}", s['start']), tx("--- НАЧАЛО ---"), compose(p, s), tx("--- КОНЕЦ ---")]
    os.makedirs(os.path.join(DATA, "exports"), exist_ok=True); fn = os.path.join(DATA, "exports", safe_name(p["name"]) + ".txt")
    open(fn, "w", encoding="utf-8").write("\n".join(L) + "\n"); return {"file": fn}
def r_preview(d):
    p = d["project"]; slot = p["slots"][int(d["index"])]; wp = DB["settings"]["workflow_api"]
    if not wp or not os.path.exists(wp): raise ValueError(tx("Укажите workflow_api.json в настройках"))
    song = find("songs", p.get("song_id")); names = [f"<{r['label']}>" for r in build_refs(migrate_project(p), slot_scene_id(p, song, slot))]
    sings = slot_sings(migrate_project(p), song, slot)
    wf = patch_workflow(json.load(open(wp, encoding="utf-8")), p, slot, compose(p, slot), names, "<song: vocal mix>" if sings and (p.get("vocal_audio") or "boost") != "mix" and song.get("vocal_file") else "<song file>")
    return {"workflow": wf}
def r_story_sections(d):
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    if not song or not song.get("analysis"): return {"sections": [], "voices": [], "voice_map": {}, "cameras": list(CAMERAS)}
    ms = members(p); secs = song_sections(p, song); clip = clip_info(p, song)["seconds"]; stc = song_structure(song)
    for sc in secs: sc["clips"] = max(int(round((sc["t1"] - sc["t0"]) / clip)), 1)
    return {"sections": secs, "voices": stc["voices"] if stc else [], "voice_map": voice_map(p, ms, song) if ms else {}, "auto_map": default_voice_map(p, ms, stc["voices"]) if (ms and stc) else {},
            "cameras": list(CAMERAS), "from_lyrics": bool(stc)}
def r_story_brief(d):
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    if not song or not song.get("analysis"): raise ValueError(tx("Сначала проанализируйте песню"))
    if not members(p): raise ValueError(tx("Добавьте хотя бы одного участника (персонаж + инструмент)"))
    return {"brief": story_brief(p, song)}
def r_story_import(d):
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    return {"story": parse_storyboard(d.get("text") or "", p, song)}
def r_story_llm(d):
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    if not song or not song.get("analysis"): raise ValueError(tx("Сначала проанализируйте песню"))
    return {"story": parse_storyboard(llm_storyboard(story_brief(p, song)), p, song)}
def r_story_apply(d):
    """Сюжет поменялся, а план уже есть: заново выбрать шаблоны только у клипов без дублей (готовые не трогаем)."""
    p = migrate_project(d["project"]); song = find("songs", p.get("song_id"))
    if not p.get("slots"): raise ValueError(tx("Сначала соберите план"))
    base = build_slots(song, int(p.get("bars") or 4))
    if len(base) != len(p["slots"]): raise ValueError(tx("План не совпадает с песней: соберите план заново"))
    auto_pick(base, p, int(p.get("seed") or 1)); apply_story(p, song, base); changed = []
    for sl, b in zip(p["slots"], base):
        sl["section"] = b.get("section")
        if sl.get("takes") or sl.get("override"): continue
        if sl.get("template") != b["template"]: changed.append(sl["n"])
        sl["template"] = b["template"]; sl["focus"] = b["focus"]
    N = max(len(members(p)), 1)
    for sl in p["slots"]: sl["focus"] = min(max(int(sl.get("focus") or 1), 1), N); sl["prompt"] = compose(p, sl)
    annotate_vocals(p, p["slots"])
    return {"slots": p["slots"], "changed": changed}
ROUTES = {"/api/entity": r_entity, "/api/entity/delete": r_entity_delete, "/api/upload": r_upload, "/api/song/add": r_song_add, "/api/song/analyze": r_song_analyze, "/api/song/vocals": r_song_vocals,
          "/api/song/delete": r_song_delete, "/api/plan": r_plan, "/api/compose": r_compose, "/api/project/save": r_project_save, "/api/project/delete": r_project_delete,
          "/api/settings": r_settings, "/api/render/start": r_start, "/api/stitch": r_stitch, "/api/take/pick": r_take_pick, "/api/take/delete": r_take_delete, "/api/take/add": r_take_add, "/api/finalize": r_finalize, "/api/notify/test": r_notify_test, "/api/render/stop": r_stop, "/api/mark/status": r_mark_status, "/api/mark/detect": r_mark_detect, "/api/comfy/test": r_test, "/api/export": r_export, "/api/lyrics/auto": r_lyrics_auto, "/api/preview": r_preview,
          "/api/song/lyrics": r_song_lyrics, "/api/song/lyrics/fix": r_song_lyrics_fix, "/api/story/sections": r_story_sections, "/api/story/brief": r_story_brief,
          "/api/story/import": r_story_import, "/api/story/llm": r_story_llm, "/api/story/apply": r_story_apply, "/api/look/preview": r_look_preview, "/api/cast/upload": r_cast_upload, "/api/headlock/status": r_headlock_status}

def main():
    global DB
    ap = argparse.ArgumentParser(); ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=8765); ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(); os.makedirs(DATA, exist_ok=True); DB = load_db(); save_db()
    twins = split_twin_takes()
    if twins: threading.Thread(target=refetch_takes, args=(twins,), daemon=True).start()
    if a.host != "127.0.0.1": print(tx("ВНИМАНИЕ: сервер открыт для сети и не имеет пароля. Используйте только в доверенной локальной сети."))
    srv = ThreadingHTTPServer((a.host, a.port), H); url = f"http://{a.host}:{a.port}"; print("Lily Cut:", url)
    for p in DB["projects"]:                                       # автопродолжение после отключения света
        if p.get("status") == "running" and DB["settings"].get("auto_resume"):
            print(tx("Продолжаю прерванный рендер:"), p["name"])
            def _resume(pid=p["id"], name=p["name"]):
                notify("resume", tx("Lily Cut запущена заново (после отключения света или перезагрузки). Продолжаю рендер проекта «{0}».", name)); start_render(pid)
            threading.Timer(3, _resume).start(); break
    if not a.no_browser: threading.Timer(1, lambda: webbrowser.open(url)).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: print(tx("Остановлено."))

if __name__ == "__main__": main()
