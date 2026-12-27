import asyncio, json, math, os, random, re, struct, subprocess, urllib.parse, wave
import edge_tts, requests
from google import genai
from google.genai import types

FPS = 30
WORK_DIR = "work"
os.makedirs(WORK_DIR, exist_ok=True)


def has_sinhala(text: str) -> bool:
    return bool(re.search(r"[\u0D80-\u0DFF]", text or ""))


def audio_dur(path: str) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path], text=True
    ).strip()
    return float(out)


def snap_fps(sec: float) -> float:
    return max(1, round(sec * FPS)) / FPS


def generate_script(topic: str, lang: str, mood_pref: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing")

    is_si = lang == "si"
    lang_rule = (
        "Write ALL narration, caption, highlight, and reveal_badge in natural, emotional spoken SINHALA (සිංහල Unicode). Keep captions 3-6 words. Keep search_query in simple English (2-3 visual words)."
        if is_si else
        "Write ALL narration, caption, highlight, and reveal_badge in crisp, magnetic ENGLISH. Keep captions 3-7 words. Keep search_query in simple English (2-3 visual words)."
    )
    mood_rule = f"Use mood '{mood_pref}'." if mood_pref in ("dark", "emotional", "motivational") else "Pick best mood: 'dark', 'emotional', or 'motivational'."

    prompt = f"""
You are a viral short-form Reel Director. User topic/script:
\"\"\"{topic}\"\"\"
Create a gripping 5-scene vertical Reel (~18-26s total). If user gave a full script, preserve their message in 5 punchy scenes.
EXACT 5 SCENES:
1. type="hook", fx="shake": Scroll-stopping opening question or bold truth (2s magnet).
2. type="body", fx="push": Emotional tension / relatable pain.
3. type="body", fx="zoom": Building suspense toward the twist.
4. type="reveal", fx="impact": Powerful final revealed message / mic-drop realization.
5. type="cta", fx="push": Ultra-short classy closing CTA.
RULES: {lang_rule} {mood_rule}
'highlight' MUST be an exact 1-2 word substring inside 'caption'.
'narration' = 1 crisp spoken sentence per scene (no emojis/brackets).
'search_query' = concrete Pixabay visual keywords (never repeat).
Return ONLY valid JSON:
{{"title":"Short title","mood":"dark|emotional|motivational","reveal_badge":"THE TRUTH or ඇත්තම පණිවිඩය","scenes":[{{"type":"hook|body|reveal|cta","fx":"shake|push|zoom|impact","narration":"sentence","caption":"short bold text","highlight":"word from caption","search_query":"2-3 english keywords"}}]}}
"""
    dev = genai.Client(api_key=api_key)
    models = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    try:
        for m in dev.models.list():
            n = (getattr(m, "name", "") or "").replace("models/", "")
            acts = getattr(m, "supported_actions", []) or []
            if "gemini" in n and "flash" in n and ("generateContent" in acts or not acts) and n not in models:
                models.append(n)
    except Exception as e:
        print(f"List models note: {e}")
    clients = [("dev", dev)]
    last_err = None
    for mode, client in clients:
        for model in models:
            try:
                print(f"Calling Gemini ({mode}/{model})...")
                resp = client.models.generate_content(
                    model=model, contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.8),
                )
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip())
                data = json.loads(raw)
                if len(data.get("scenes", [])) >= 3:
                    return data
            except Exception as e:
                print(f"Failed ({mode}/{model}): {e}")
                last_err = e
    raise RuntimeError(f"Gemini failed: {last_err}")


async def synth_voice(text: str, voice: str, out_mp3: str):
    for i in range(3):
        try:
            await edge_tts.Communicate(text=text, voice=voice, rate="-4%").save(out_mp3)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 500:
                return
        except Exception as e:
            print(f"TTS retry {i+1}: {e}")
            await asyncio.sleep(1.5)
    raise RuntimeError(f"TTS failed: {text}")


def get_pixabay_video(query: str, out_path: str, used: set) -> bool:
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        return False
    hdrs = {"User-Agent": "Mozilla/5.0"}
    queries = [query, " ".join(query.split()[:2]), (query.split()[0] if query.split() else "night"), "cinematic dark nature", "night city lights"]
    for q in queries:
        if not q:
            continue
        url = f"https://pixabay.com/api/videos/?key={key}&q={urllib.parse.quote_plus(q)}&per_page=15&safesearch=true"
        try:
            r = requests.get(url, headers=hdrs, timeout=20)
            if r.status_code != 200:
                continue
            hits = r.json().get("hits", [])
            random.shuffle(hits)
            for h in hits:
                vid = h.get("id")
                if vid in used:
                    continue
                vids = h.get("videos", {})
                pick = next((vids[s]["url"] for s in ("medium", "large", "small") if vids.get(s, {}).get("url") and vids[s].get("height", 0) >= 540), None)
                if not pick:
                    continue
                print(f"Downloading Pixabay #{vid} for '{q}'...")
                vr = requests.get(pick, headers=hdrs, stream=True, timeout=45)
                if vr.status_code == 200:
                    with open(out_path, "wb") as f:
                        for ch in vr.iter_content(65536):
                            f.write(ch)
                    if os.path.getsize(out_path) > 20000:
                        used.add(vid)
                        return True
        except Exception as e:
            print(f"Pixabay error ({q}): {e}")
    return False


def build_clip(raw_vid: str, out_clip: str, dur: float, fx: str):
    if fx in ("shake", "impact"):
        crop_fx = "crop=1080:1920:'40+if(lt(t,0.40),26*sin(t*72)*exp(-t*5.5),0)':'71+if(lt(t,0.40),26*cos(t*88)*exp(-t*5.5),0)'"
    else:
        crop_fx = "crop=1080:1920:'40+min(t*7,32)':'71-min(t*9,45)'"
    vf = f"scale=1160:2062:force_original_aspect_ratio=increase,crop=1160:2062,{crop_fx},eq=brightness=-0.11:contrast=1.18:saturation=0.80,fps={FPS},format=yuv420p"
    if os.path.exists(raw_vid) and os.path.getsize(raw_vid) > 20000:
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", raw_vid, "-t", f"{dur:.6f}", "-vf", vf, "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "20", out_clip]
    else:
        cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=#090D16:s=1080x1920:r={FPS}:d={dur:.6f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", out_clip]
    subprocess.run(cmd, check=True)


def write_wav(path: str, samples: list, sr: int = 44100):
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        buf = bytearray()
        for l, r in samples:
            buf += struct.pack("<hh", max(-32767, min(32767, int(l * 32767))), max(-32767, min(32767, int(r * 32767))))
        wf.writeframes(buf)


def make_sfx():
    sr = 44100
    hit, ph = [], 0.0
    for i in range(int(sr * 0.95)):
        t = i / sr
        ph += 2 * math.pi * (34.0 + 95.0 * math.exp(-t * 14.0)) / sr
        v = max(-0.95, min(0.95, math.sin(ph) * math.exp(-t * 3.8) * 0.85 + random.uniform(-1, 1) * math.exp(-t * 55.0) * 0.45))
        hit.append((v, v))
    write_wav(f"{WORK_DIR}/sfx_hit.wav", hit, sr)

    whoosh, lp = [], 0.0
    for i in range(int(sr * 0.45)):
        t = i / sr; env = math.sin(math.pi * (t / 0.45)) ** 1.6
        lp += (0.03 + 0.22 * env) * (random.uniform(-1, 1) - lp)
        v = lp * env * 1.6; p = t / 0.45
        whoosh.append((v * (1.1 - 0.3 * p), v * (0.8 + 0.3 * p)))
    write_wav(f"{WORK_DIR}/sfx_whoosh.wav", whoosh, sr)

    riser, ph, lp = [], 0.0, 0.0
    for i in range(int(sr * 1.1)):
        t = i / sr; p = t / 1.1
        env = (p ** 2.2) * (1.0 if p < 0.94 else (1.0 - p) / 0.06)
        ph += 2 * math.pi * (110.0 + 360.0 * (p ** 2)) / sr
        lp += (0.04 + 0.25 * p) * (random.uniform(-1, 1) - lp)
        v = (math.sin(ph) * 0.35 + lp * 0.85) * env * 0.8
        riser.append((v, v))
    write_wav(f"{WORK_DIR}/sfx_riser.wav", riser, sr)


def make_bgm(mood: str, total_dur: float) -> str:
    mdir = os.path.join("assets", "music")
    cands = [os.path.join(mdir, f"{mood}.mp3"), os.path.join(mdir, "default.mp3")]
    if os.path.isdir(mdir):
        cands += [os.path.join(mdir, f) for f in sorted(os.listdir(mdir)) if f.lower().endswith((".mp3", ".wav", ".m4a"))]
    for p in cands:
        if os.path.exists(p) and os.path.getsize(p) > 10000:
            return p

    out = f"{WORK_DIR}/bgm_auto.wav"
    chords = {"dark": (73.42, 110.0, 146.83, 174.61), "emotional": (110.0, 164.81, 220.0, 261.63), "motivational": (130.81, 196.0, 261.63, 329.63)}
    f1, f2, f3, f4 = chords.get(mood, chords["emotional"])
    expr = (
        f"0.22*sin(2*PI*{f1}*t)*(0.75+0.25*sin(2*PI*0.18*t))"
        f"+0.18*sin(2*PI*{f2}*t)*(0.7+0.3*sin(2*PI*0.23*t+1))"
        f"+0.14*sin(2*PI*{f3}*t)*(0.65+0.35*sin(2*PI*0.14*t+2))"
        f"+0.10*sin(2*PI*{f4}*t)*(0.6+0.4*sin(2*PI*0.27*t+3))"
    )
    fade_out = max(0.5, total_dur - 1.5)
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc={expr}|{expr}:s=44100:d={total_dur + 2.0:.2f}",
        "-af", f"lowpass=f=850,aphaser=in_gain=0.6:out_gain=0.8:delay=3.0:decay=0.4:speed=0.35,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.5",
        out
    ], check=True)
    return out


def mix_audio(scenes: list, bgm_path: str, total_dur: float):
    vlist = f"{WORK_DIR}/voice_concat.txt"
    with open(vlist, "w") as f:
        for i in range(len(scenes)):
            f.write(f"file 'voice_padded_{i}.wav'\n")
    vfull = f"{WORK_DIR}/voice_full.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", vlist, "-c:a", "pcm_s16le", vfull], check=True)

    inputs = ["-i", vfull, "-stream_loop", "-1", "-i", bgm_path]
    filt = [
        "[0:a]highpass=f=85,loudnorm=I=-14:TP=-1.5:LRA=9,asplit=2[v_main][v_sc]",
        f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume=0.30[bgm_in]",
        "[bgm_in][v_sc]sidechaincompress=threshold=0.025:ratio=6:attack=35:release=320[bgm_duck]",
    ]
    labels, idx = ["[v_main]", "[bgm_duck]"], 2

    def add_sfx(name, t_sec, vol):
        nonlocal idx
        ms = max(0, int(round(t_sec * 1000)))
        inputs.extend(["-i", f"{WORK_DIR}/{name}"])
        filt.append(f"[{idx}:a]volume={vol:.2f},adelay={ms}|{ms}[sfx{idx}]")
        labels.append(f"[sfx{idx}]"); idx += 1

    for i, sc in enumerate(scenes):
        if sc["type"] == "hook":
            add_sfx("sfx_hit.wav", 0.05, 0.58)
        elif sc["type"] == "reveal":
            add_sfx("sfx_riser.wav", max(0.0, sc["start"] - 1.05), 0.38)
            add_sfx("sfx_hit.wav", sc["start"], 0.68)
        elif i > 0:
            add_sfx("sfx_whoosh.wav", max(0.0, sc["start"] - 0.12), 0.42)

    filt.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95,atrim=0:{total_dur:.3f}[master]")
    subprocess.run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filt), "-map", "[master]", "-c:a", "aac", "-b:a", "192k", "audio_master.m4a"], check=True)


async def main():
    topic = os.environ.get("REEL_TOPIC", "").strip() or "Alone with myself"
    gender = os.environ.get("REEL_VOICE", "male").strip().lower()
    mood_pref = os.environ.get("REEL_MOOD", "auto").strip().lower()
    lang = "si" if has_sinhala(topic) else "en"
    print(f"Topic: {topic} | Lang: {lang.upper()} | Voice: {gender}")

    vmap = {("si", "male"): "si-LK-SameeraNeural", ("si", "female"): "si-LK-ThiliniNeural", ("en", "male"): "en-US-AndrewMultilingualNeural", ("en", "female"): "en-US-AvaMultilingualNeural"}
    voice = vmap.get((lang, gender), "en-US-AndrewMultilingualNeural")
    data = generate_script(topic, lang, mood_pref)
    mood = data.get("mood") if data.get("mood") in ("dark", "emotional", "motivational") else "emotional"

    used, cursor, final_scenes = set(), 0.0, []
    for i, sc in enumerate(data["scenes"]):
        raw_mp3, pad_wav = f"{WORK_DIR}/voice_raw_{i}.mp3", f"{WORK_DIR}/voice_padded_{i}.wav"
        await synth_voice(sc["narration"], voice, raw_mp3)
        st = sc.get("type", "body")
        pre = 0.18 if st == "reveal" else 0.08
        post = 0.65 if st == "reveal" else (0.55 if st == "cta" else 0.28)
        dur = snap_fps(audio_dur(raw_mp3) + pre + post)
        subprocess.run(["ffmpeg", "-y", "-i", raw_mp3, "-af", f"adelay={int(round(pre*1000))}|{int(round(pre*1000))},apad,atrim=0:{dur:.6f}", "-ar", "44100", "-ac", "2", pad_wav], check=True)

        raw_vid, clip_vid = f"{WORK_DIR}/raw_{i}.mp4", f"{WORK_DIR}/clip_{i}.mp4"
        get_pixabay_video(sc.get("search_query", "cinematic dark"), raw_vid, used)
        build_clip(raw_vid, clip_vid, dur, sc.get("fx", "push"))
        final_scenes.append({
            "index": i, "type": st, "fx": sc.get("fx", "push"), "narration": sc["narration"],
            "caption": sc["caption"], "highlight": sc.get("highlight", ""), "search_query": sc.get("search_query", ""),
            "start": round(cursor, 4), "duration": round(dur, 4), "end": round(cursor + dur, 4)
        })
        cursor = round(cursor + dur, 4)

    with open(f"{WORK_DIR}/video_concat.txt", "w") as f:
        for i in range(len(final_scenes)):
            f.write(f"file 'clip_{i}.mp4'\n")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", f"{WORK_DIR}/video_concat.txt", "-c", "copy", "bg_video.mp4"], check=True)

    make_sfx()
    mix_audio(final_scenes, make_bgm(mood, cursor), cursor)

    sb = {"title": data.get("title", topic), "topic": topic, "language": lang, "mood": mood, "reveal_badge": data.get("reveal_badge", "ඇත්තම පණිවිඩය" if lang == "si" else "THE TRUTH"), "fps": FPS, "total_duration": cursor, "scenes": final_scenes}
    with open("storyboard.json", "w", encoding="utf-8") as f:
        json.dump(sb, f, ensure_ascii=False, indent=2)
    with open("script_preview.txt", "w", encoding="utf-8") as f:
        f.write(f"TITLE: {sb['title']}\nLANG: {lang.upper()} | MOOD: {mood} | DURATION: {cursor:.2f}s\n\n")
        for sc in final_scenes:
            f.write(f"[{sc['start']:.2f}s-{sc['end']:.2f}s] ({sc['type'].upper()}/{sc['fx']})\nCaption: {sc['caption']}\nVoice: {sc['narration']}\n\n")
    print(f"Director complete! {cursor:.2f}s ({len(final_scenes)} scenes)")


if __name__ == "__main__":
    asyncio.run(main())
