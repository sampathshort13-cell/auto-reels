import asyncio, json, math, os, random, re, struct, subprocess, sys, urllib.parse, urllib.request, wave
import edge_tts
from google import genai

SR = 44100
COLORS = {
    "gold": {"accent": "#F5B82E", "deep": "#9A6208", "glow": "rgba(245,184,46,0.45)", "tint": "eq=contrast=1.16:brightness=-0.10:saturation=0.90"},
    "coral": {"accent": "#FF5470", "deep": "#8F142B", "glow": "rgba(255,84,112,0.42)", "tint": "eq=contrast=1.18:brightness=-0.11:saturation=0.86"},
    "cyan": {"accent": "#38BDF8", "deep": "#0C5A82", "glow": "rgba(56,189,248,0.44)", "tint": "eq=contrast=1.15:brightness=-0.10:saturation=0.88"},
    "mint": {"accent": "#34D399", "deep": "#0D6E4E", "glow": "rgba(52,211,153,0.42)", "tint": "eq=contrast=1.15:brightness=-0.09:saturation=0.92"},
}
GAINS = {"sub_thump": 0.48, "bubble_pop": 0.72, "double_pop": 0.68, "marimba_pluck": 0.58, "glass_chime": 0.52, "ui_snap": 0.58, "soft_air": 0.22, "riser_glow": 0.36, "golden_impact": 0.60}
FB_Q = ["mountain sunrise clouds", "dark sky timelapse", "hiker mountain peak", "night city lights", "misty forest morning", "ocean waves dark", "golden sunset horizon", "stars night sky"]


def get_in(flag, envs, idx, default=""):
    for i, a in enumerate(sys.argv):
        if a == flag and i + 1 < len(sys.argv): return sys.argv[i + 1].strip()
        if a.startswith(flag + "="): return a.split("=", 1)[1].strip()
    for k in envs:
        if os.getenv(k, "").strip(): return os.getenv(k).strip()
    pos = [a for a in sys.argv[1:] if not a.startswith("-")]
    return pos[idx].strip() if len(pos) > idx and pos[idx].strip() else default


def run_cmd(cmd, check=True):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and r.returncode != 0:
        raise RuntimeError(f"Cmd failed: {r.stderr.decode('utf-8','ignore')[-300:]}")
    return r


def dur_of(p):
    return float(run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", p]).stdout.decode().strip())


def save_wav(p, samples, sr=SR):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    cl = [max(-32767, min(32767, int(max(-0.95, min(0.95, x)) * 32767))) for x in samples]
    with wave.open(p, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * len(cl), *cl))


def fx(raw, out, af):
    run_cmd(["ffmpeg", "-y", "-i", raw, "-af", af, "-ar", str(SR), "-ac", "2", out])


def build_sfx(d="sfx"):
    os.makedirs(d, exist_ok=True)
    rng, sin, exp, p2 = random.Random(77), math.sin, math.exp, 2.0 * math.pi

    def synth_pop(st_list, total_d, out, af):
        s = [0.0] * int(SR * total_d)
        for st, f0, mult, dd in st_list:
            ph = 0.0
            for i in range(int(dd * SR)):
                idx = int(st * SR) + i
                if idx >= len(s): break
                t = i / SR; ph += p2 * (f0 * (mult ** (t / dd))) / SR
                s[idx] += (sin(ph) + 0.15 * sin(2 * ph)) * min(1.0, t / 0.004) * exp(-t * 35) * 0.82
        save_wav(f"{d}/_{out}.wav", s); fx(f"{d}/_{out}.wav", f"{d}/{out}.wav", af)

    synth_pop([(0.0, 290, 3.4, 0.095)], 0.10, "bubble_pop", "highpass=f=200,lowpass=f=4500,aecho=0.8:0.86:16:0.15,volume=1.65")
    synth_pop([(0.0, 310, 2.65, 0.085), (0.082, 465, 2.65, 0.085)], 0.23, "double_pop", "highpass=f=210,lowpass=f=4600,aecho=0.8:0.86:20:0.16,volume=1.60")

    # marimba_pluck
    s = [(0.68 * sin(p2 * 523.25 * (i/SR)) * min(1, (i/SR)/0.003) * exp(-(i/SR)*14) + 0.24 * sin(p2 * 1046.5 * (i/SR)) * exp(-(i/SR)*40)) * 0.85 for i in range(int(SR * 0.36))]
    save_wav(f"{d}/_mar.wav", s); fx(f"{d}/_mar.wav", f"{d}/marimba_pluck.wav", "highpass=f=180,lowpass=f=4200,aecho=0.8:0.88:35|75:0.20|0.10")

    # glass_chime
    s = [(0.55 * sin(p2 * 880 * (i/SR)) + 0.28 * sin(p2 * 1318.5 * (i/SR)) + 0.18 * sin(p2 * 1760 * (i/SR))) * min(1, (i/SR)/0.007) * exp(-(i/SR)*4.2) * 0.78 for i in range(int(SR * 0.92))]
    save_wav(f"{d}/_chm.wav", s); fx(f"{d}/_chm.wav", f"{d}/glass_chime.wav", "highpass=f=380,lowpass=f=4600,aecho=0.8:0.88:55|115:0.22|0.10")

    # ui_snap
    ph, s = 0.0, []
    for i in range(int(SR * 0.042)):
        t = i / SR; ph += p2 * (460 + 1050 * exp(-t * 95)) / SR
        s.append(sin(ph) * min(1, t / 0.002) * exp(-t * 88) * 0.84)
    save_wav(f"{d}/_ui.wav", s); fx(f"{d}/_ui.wav", f"{d}/ui_snap.wav", "highpass=f=260,lowpass=f=4200,volume=1.55")

    # soft_air
    l1 = l2 = 0.0; s = []
    for i in range(int(SR * 0.40)):
        p = i / (SR * 0.40); l1 = 0.90 * l1 + 0.10 * rng.uniform(-1, 1); l2 = 0.88 * l2 + 0.12 * l1
        s.append(l2 * 2.0 * (sin(math.pi * p) ** 1.8) * 0.72)
    save_wav(f"{d}/_air.wav", s); fx(f"{d}/_air.wav", f"{d}/soft_air.wav", "highpass=f=180,lowpass=f=1300,afade=t=in:d=0.05,afade=t=out:st=0.28:d=0.12")

    # sub_thump
    ph, s = 0.0, []
    for i in range(int(SR * 0.85)):
        t = i / SR; ph += p2 * (38 + 56 * exp(-t * 6)) / SR
        s.append(math.tanh(sin(ph) * 1.2) * min(1, t / 0.012) * exp(-t * 3.4) * 0.86)
    save_wav(f"{d}/_sub.wav", s); fx(f"{d}/_sub.wav", f"{d}/sub_thump.wav", "lowpass=f=145")

    # riser_glow
    lp = p1 = ph2 = 0.0; s = []
    for i in range(int(SR * 1.15)):
        p = i / (SR * 1.15); lp = 0.91 * lp + 0.09 * rng.uniform(-1, 1)
        f1 = 220 * (2 ** (p * 0.9)); p1 += p2 * f1 / SR; ph2 += p2 * f1 * 1.5 / SR
        env = (p ** 2.2) * (1 if p < 0.96 else (1 - p) / 0.04)
        s.append((0.52 * sin(p1) + 0.34 * sin(ph2)) * env * 0.72)
    save_wav(f"{d}/_ris.wav", s); fx(f"{d}/_ris.wav", f"{d}/riser_glow.wav", "highpass=f=160,lowpass=f=1600")

    # golden_impact
    ph, s = 0.0, []
    for i in range(int(SR * 1.28)):
        t = i / SR; ph += p2 * (40 + 70 * exp(-t * 7)) / SR
        sub = sin(ph) * min(1, t / 0.008) * exp(-t * 2.8)
        gl = (sin(p2 * 440 * t) + 0.7 * sin(p2 * 659.25 * t) + 0.5 * sin(p2 * 880 * t)) * min(1, t / 0.025) * exp(-t * 2.6)
        s.append(math.tanh((0.72 * sub + 0.24 * gl) * 1.1) * 0.85)
    save_wav(f"{d}/_imp.wav", s); fx(f"{d}/_imp.wav", f"{d}/golden_impact.wav", "lowpass=f=2400,aecho=0.8:0.88:50|105:0.20|0.10")


def build_bgm(out, total, mood):
    for fold in ("bgm", "music", "assets/bgm", "assets"):
        if os.path.isdir(fold):
            fs = [os.path.join(fold, f) for f in os.listdir(fold) if f.lower().endswith((".mp3", ".m4a", ".wav"))]
            if fs:
                ch = next((f for f in fs if mood in os.path.basename(f).lower()), fs[0])
                run_cmd(["ffmpeg", "-y", "-stream_loop", "-1", "-i", ch, "-t", f"{total:.3f}", "-af", f"afade=t=in:d=1,afade=t=out:st={max(0,total-2.2):.3f}:d=2.2", "-ar", str(SR), "-ac", "2", out])
                return

    sr_g, n = 22050, int(22050 * (total + 1.0))
    beat, step, bar = 60.0 / 102.0, 30.0 / 102.0, 240.0 / 102.0
    prog = [(65.41, [261.63, 329.63, 392.0, 493.88]), (49.0, [196.0, 246.94, 293.66, 392.0]), (55.0, [220.0, 261.63, 329.63, 392.0]), (87.31, [174.61, 220.0, 261.63, 329.63])] if mood in ("motivational", "calm") else [(55.0, [220.0, 261.63, 329.63, 392.0]), (87.31, [174.61, 220.0, 261.63, 329.63]), (65.41, [261.63, 329.63, 392.0, 493.88]), (49.0, [196.0, 246.94, 293.66, 392.0])]
    sin, exp, p2, rng, arp = math.sin, math.exp, 2.0 * math.pi, random.Random(102), [0, 2, 1, 3, 2, 1, 3, 2]
    s = [0.0] * n
    for i in range(n):
        t = i / sr_g
        rf, ch = prog[int(t // bar) % 4]
        pad = sum(sin(p2 * f * t) for f in ch) * 0.085
        bp = t % bar
        kick = sum(sin(p2 * (44 + 70 * exp(-(bp - kb) * 28)) * (bp - kb)) * exp(-(bp - kb) * 18) * (0.36 if kb != beat * 2.5 else 0.18) for kb in (0.0, beat * 2.0, beat * 2.5) if 0.0 <= bp - kb < 0.16)
        sub = sin(p2 * rf * t) * (0.16 + 0.05 * sin(p2 * t / beat))
        si = int(t // step); sdt = t - si * step
        nf = ch[arp[si % 8]] * (2.0 if (si % 8) in (3, 6) else 1.0)
        plk = sin(p2 * nf * sdt) * exp(-sdt * 10.5) * (0.13 if si % 2 == 0 else 0.085)
        hat = rng.uniform(-1, 1) * exp(-sdt * 75) * 0.045 if (si % 2 == 1 and sdt < 0.045) else 0.0
        s[i] = max(-0.9, min(0.9, pad + kick + sub + plk + hat))
    save_wav("sfx/_bgm.wav", s, sr=sr_g)
    run_cmd(["ffmpeg", "-y", "-i", "sfx/_bgm.wav", "-t", f"{total:.3f}", "-af", f"lowpass=f=2200,aecho=0.8:0.86:45|90:0.18|0.09,afade=t=in:d=0.9,afade=t=out:st={max(0,total-2.2):.3f}:d=2.2", "-ar", str(SR), "-ac", "2", out])


def call_gemini(topic, mood_pref):
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    is_si = bool(re.search(r"[\u0D80-\u0DFF]", topic))
    lang = "SI" if is_si else "EN"
    lang_desc = "natural emotional spoken Sinhala Unicode" if is_si else "sharp magnetic spoken English"
    prompt = f"""Creative Director for "DAILY QUEST" ("Life Lessons... For a Better You...").
Write a viral 40-to-45s 3D Kinetic Typography Reel script about: "{topic}"
Language: {lang_desc}. Mood preference: {mood_pref} (pick emotional/motivational/dark/calm).
RULES:
1. Exactly 8 scenes:
   S1: role="HOOK", color="coral", visual="none", badge="WAIT FOR IT" (or SI "ටිකක් නවතින්න")
   S2: role="RELATE", color="cyan", visual="wave"
   S3: role="DEEPEN", color="coral", visual="none"
   S4: role="SHIFT", color="gold", visual="quote_card", badge="THE SHIFT" (or SI "ඇත්තම කතාව")
   S5: role="INSIGHT", color="cyan", visual="graph"
   S6: role="ELEVATE", color="mint", visual="steps", step_items=["3 short words","3 short words","3 short words"]
   S7: role="REVEAL", color="gold", visual="summit", badge="DAILY QUEST TRUTH" (or SI "මතක තියාගන්න")
   S8: role="CTA", color="gold", visual="cta", cta_text="SAVE THIS QUEST ✨" (or SI "SAVE කරගන්න ✨")
2. Each "voice": 11 to 16 natural spoken words (so total ~40-45s).
3. "caption_parts": EXACTLY 2 short punchy phrases (3-5 words each). "big_words": 1-2 power words from caption_parts. Flawless natural grammar, zero redundant words. For S6 (steps), caption_parts must be a short headline that NEVER repeats words from step_items.
4. "video_query": 2-3 simple English words per scene for REAL-LIFE cinematic film footage ONLY (ocean/rain -> misty forest -> mountain sunrise/gold sky). NEVER use abstract words like graph, arrow, chart, line, or animation. NO random food/coffee.
5. "sfx": choose from ["sub_thump","bubble_pop","double_pop","marimba_pluck","glass_chime","ui_snap","golden_impact"], never repeat back-to-back.
Return ONLY JSON: {{"title":"...","lang":"{lang}","mood":"emotional","scenes":[{{"role":"HOOK","color":"coral","visual":"none","badge":"...","cta_text":"","step_items":[],"voice":"...","caption_parts":["...","..."],"big_words":["..."],"sfx":"sub_thump","video_query":"dark storm clouds"}}]}}"""

    dev = genai.Client(api_key=key)
    models = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    try:
        for m in dev.models.list():
            n = (getattr(m, "name", "") or "").replace("models/", "")
            if "gemini" in n and "flash" in n and n not in models: models.append(n)
    except Exception: pass
    raw, err = None, None
    for m in models:
        try:
            print(f"Calling Gemini ({m})...")
            raw = (dev.models.generate_content(model=m, contents=prompt).text or "").strip()
            if raw: break
        except Exception as e: err = e
    if not raw: raise RuntimeError(f"Gemini failed: {err}")
    data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
    data["lang"] = lang
    data["mood"] = mood_pref if mood_pref in ("emotional", "motivational", "dark", "calm") else (data.get("mood") if data.get("mood") in ("emotional", "motivational", "dark", "calm") else "emotional")
    return data


async def synth_vo(text, mp3, lang, gender):
    vs = (["si-LK-ThiliniNeural", "si-LK-SameeraNeural"] if gender == "female" else ["si-LK-SameeraNeural", "si-LK-ThiliniNeural"]) if lang == "SI" else (["en-US-AvaMultilingualNeural", "en-US-JennyNeural"] if gender == "female" else ["en-US-AndrewMultilingualNeural", "en-US-AndrewNeural", "en-US-ChristopherNeural", "en-US-GuyNeural"])
    for v in vs:
        try:
            try: comm = edge_tts.Communicate(text, v, rate="-3%", boundary="WordBoundary")
            except TypeError: comm = edge_tts.Communicate(text, v, rate="-3%")
            buf, wbs = bytearray(), []
            async for ch in comm.stream():
                if ch.get("type") == "audio": buf.extend(ch["data"])
                elif ch.get("type") == "WordBoundary": wbs.append({"w": ch.get("text", ""), "t": round(ch.get("offset", 0) / 1e7, 3)})
            if len(buf) > 500:
                open(mp3, "wb").write(buf); return v, wbs
        except Exception: pass
    raise RuntimeError("TTS failed")


def get_clip(query, out, used, idx):
    px, pex, h = os.getenv("PIXABAY_API_KEY", "").strip(), os.getenv("PEXELS_API_KEY", "").strip(), {"User-Agent": "Mozilla/5.0"}
    for q in [query, " ".join(query.split()[:2]), FB_Q[idx % len(FB_Q)], "cinematic sky"]:
        if not q.strip(): continue
        if px:
            try:
                u = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": px, "q": q, "per_page": 14, "safesearch": "true", "video_type": "film"})
                hits = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=20).read().decode()).get("hits", [])
                hits.sort(key=lambda x: 1 if x.get("videos", {}).get("medium", {}).get("height", 0) >= x.get("videos", {}).get("medium", {}).get("width", 1) else 0, reverse=True)
                for hit in hits:
                    vu = (hit.get("videos", {}).get("medium") or hit.get("videos", {}).get("large") or {}).get("url", "")
                    if vu and vu not in used:
                        used.add(vu); open(out, "wb").write(urllib.request.urlopen(urllib.request.Request(vu, headers=h), timeout=40).read()); return
            except Exception: pass
        if pex:
            try:
                u = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode({"query": q, "orientation": "portrait", "per_page": 8})
                vids = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={**h, "Authorization": pex}), timeout=20).read().decode()).get("videos", [])
                for v in vids:
                    for f in sorted(v.get("video_files", []), key=lambda x: abs((x.get("height") or 0) - 1280)):
                        vu = f.get("link", "")
                        if vu and vu not in used:
                            used.add(vu); open(out, "wb").write(urllib.request.urlopen(urllib.request.Request(vu, headers=h), timeout=40).read()); return
            except Exception: pass
    run_cmd(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x0c0e16:s=1080x1920:r=24:d=7", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", out])


async def main():
    topic = get_in("--topic", ["TOPIC", "REEL_TOPIC", "INPUT_TOPIC"], 0, "Alone but not hopeless")
    gender = get_in("--voice", ["VOICE", "REEL_VOICE", "INPUT_VOICE"], 1, "male").lower()
    mood_p = get_in("--mood", ["MOOD", "REEL_MOOD", "INPUT_MOOD"], 2, "auto").lower()
    os.makedirs("work", exist_ok=True); build_sfx("sfx")

    plan = call_gemini(topic, mood_p)
    scenes, mood, lang = plan["scenes"], plan["mood"], plan["lang"]
    mid_sfx, def_col, air_n, prev = ["bubble_pop", "marimba_pluck", "soft_air", "glass_chime", "ui_snap", "double_pop"], ["coral", "cyan", "coral", "gold", "cyan", "mint", "gold", "gold"], 0, None
    for i, sc in enumerate(scenes):
        sc["role"] = (sc.get("role") or "BODY").upper()
        if sc.get("color") not in COLORS: sc["color"] = def_col[i % 8]
        s = (sc.get("sfx") or "").strip()
        if i == 0 or sc["role"] == "HOOK": s = "sub_thump"
        elif sc["role"] == "REVEAL": s = "golden_impact"
        elif sc["role"] == "CTA" or i == len(scenes) - 1: s = "double_pop"
        else:
            if s not in GAINS or s in ("sub_thump", "riser_glow", "golden_impact"): s = mid_sfx[i % 5]
            if s == "soft_air" and air_n >= 2: s = "marimba_pluck" if prev != "marimba_pluck" else "bubble_pop"
            if s == prev: s = [x for x in mid_sfx if x != prev and not (x == "soft_air" and air_n >= 1)][i % 3]
        if s == "soft_air": air_n += 1
        sc["sfx"], prev = s, s

    cur, vo_ev, sfx_ev, used_v = 0.22, [], [], ""
    for i, sc in enumerate(scenes):
        mp3, wav = f"work/vo_{i:02d}.mp3", f"work/vo_{i:02d}.wav"
        used_v, wbs = await synth_vo((sc.get("voice") or "").strip(), mp3, lang, gender)
        run_cmd(["ffmpeg", "-y", "-i", mp3, "-af", "areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse", "-ar", str(SR), "-ac", "2", wav])
        vd = dur_of(wav)
        pa = 0.90 if i == len(scenes) - 1 else (0.42 if sc["role"] in ("HOOK", "DEEPEN", "ELEVATE") else 0.30)
        st, sd, en = round(cur, 3), round(vd + pa, 3), round(cur + vd + pa, 3)
        sc.update({"start": st, "end": en, "duration": sd, "voice_dur": round(vd, 3), **COLORS[sc["color"]]})
        parts = [str(p).strip() for p in (sc.get("caption_parts") or []) if str(p).strip()]
        if not parts:
            ws = sc["voice"].split(); parts = [" ".join(ws[:len(ws)//2]), " ".join(ws[len(ws)//2:])]
        sc["caption_parts"] = parts[:2]
        sc["mid_offset"] = round(max(0.9, min(vd - 0.8, wbs[len(wbs)//2]["t"])), 3) if len(wbs) >= 4 else round(vd * 0.49, 3)
        vo_ev.append((wav, int(st * 1000)))
        if sc["role"] == "REVEAL" and st > 1.2: sfx_ev.append(("riser_glow", int((st - 1.05) * 1000), GAINS["riser_glow"]))
        sfx_ev.append((sc["sfx"], int(max(0, st - 0.02) * 1000), GAINS.get(sc["sfx"], 0.58)))
        if sc.get("visual") == "steps":
            for si, sn in enumerate(("bubble_pop", "ui_snap", "double_pop")):
                sfx_ev.append((sn, int((st + 0.60 + si * 0.70) * 1000), 0.72))
        elif sc["role"] == "CTA":
            sfx_ev.append(("bubble_pop", int((st + sc["mid_offset"] * 0.65) * 1000), 0.58))
            sfx_ev.append(("double_pop", int((st + sc["mid_offset"] * 0.95) * 1000), 0.72))
        elif sc["role"] == "REVEAL":
            sfx_ev.append(("glass_chime", int((st + sc["mid_offset"] * 0.75) * 1000), 0.50))
        else:
            msfx = "double_pop" if sc["role"] == "SHIFT" else ("bubble_pop" if i % 2 == 0 else "ui_snap")
            sfx_ev.append((msfx, int((st + sc["mid_offset"]) * 1000), 0.60))
        if sc.get("visual") == "graph":
            sfx_ev.append(("glass_chime", int((st + vd * 0.78) * 1000), 0.52))
        cur = en

    scenes[0]["start"], scenes[0]["duration"] = 0.0, round(scenes[0]["end"], 3)
    total = round(cur, 3)
    print(f"V4 Timeline: {len(scenes)} scenes | {total:.2f}s | {used_v}")

    # Mix Voice, SFX, Groove BGM
    vcmd, vf, vl = ["ffmpeg", "-y", "-f", "lavfi", "-t", f"{total:.3f}", "-i", f"anullsrc=r={SR}:cl=stereo"], [], ["[0:a]"]
    for idx, (vp, ms) in enumerate(vo_ev, 1): vcmd += ["-i", vp]; vf.append(f"[{idx}:a]adelay={ms}|{ms}[v{idx}]"); vl.append(f"[v{idx}]")
    vf.append("".join(vl) + f"amix=inputs={len(vl)}:duration=first:normalize=0,highpass=f=85,equalizer=f=200:t=q:w=1.2:g=1.8,equalizer=f=4500:t=q:w=1.3:g=1.8,loudnorm=I=-15:TP=-1.5:LRA=8[vo]")
    run_cmd(vcmd + ["-filter_complex", ";".join(vf), "-map", "[vo]", "-ar", str(SR), "-ac", "2", "work/vo.wav"])

    scmd, sf, sl = ["ffmpeg", "-y", "-f", "lavfi", "-t", f"{total:.3f}", "-i", f"anullsrc=r={SR}:cl=stereo"], [], ["[0:a]"]
    for idx, (sn, ms, g) in enumerate(sfx_ev, 1): scmd += ["-i", f"sfx/{sn}.wav"]; sf.append(f"[{idx}:a]volume={g:.3f},adelay={ms}|{ms}[s{idx}]"); sl.append(f"[s{idx}]")
    sf.append("".join(sl) + f"amix=inputs={len(sl)}:duration=first:normalize=0,alimiter=limit=0.96[so]")
    run_cmd(scmd + ["-filter_complex", ";".join(sf), "-map", "[so]", "-ar", str(SR), "-ac", "2", "work/sfx.wav"])

    build_bgm("work/bgm.wav", total, mood)
    mfc = f"[0:a]aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo,asplit=2[vm][vsc];[1:a]aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo,volume=0.20[bi];[bi][vsc]sidechaincompress=threshold=0.022:ratio=4.5:attack=25:release=300[bd];[2:a]aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo[sm];[vm][bd][sm]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.94[out]"
    if run_cmd(["ffmpeg", "-y", "-i", "work/vo.wav", "-i", "work/bgm.wav", "-i", "work/sfx.wav", "-filter_complex", mfc, "-map", "[out]", "-t", f"{total:.3f}", "-c:a", "aac", "-b:a", "192k", "audio_master.m4a"], check=False).returncode != 0:
        run_cmd(["ffmpeg", "-y", "-i", "work/vo.wav", "-i", "work/bgm.wav", "-i", "work/sfx.wav", "-filter_complex", "[1:a]volume=0.16[b];[0:a][b][2:a]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.94[out]", "-map", "[out]", "-t", f"{total:.3f}", "-c:a", "aac", "-b:a", "192k", "audio_master.m4a"])

    # Changing Atmospheric B-Roll + Smooth Crossfades
    used, xfd, clips = set(), 0.30, []
    for i, sc in enumerate(scenes):
        raw, clp = f"work/r_{i:02d}.mp4", f"work/c_{i:02d}.mp4"
        get_clip(sc.get("video_query", FB_Q[i % len(FB_Q)]), raw, used, i)
        clen = sc["duration"] + (xfd if i < len(scenes) - 1 else 0.5)
        run_cmd(["ffmpeg", "-y", "-stream_loop", "-1", "-i", raw, "-t", f"{clen:.3f}", "-an", "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=24,{sc['tint']},vignette=PI/3.2,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "21", clp])
        clips.append(clp)

    bcmd, fc, prev_l, off = ["ffmpeg", "-y"], [], "[0:v]", 0.0
    for cp in clips: bcmd += ["-i", cp]
    for i in range(len(clips) - 1):
        off += scenes[i]["duration"]; ol = f"[xf{i}]"
        fc.append(f"{prev_l}[{i+1}:v]xfade=transition=fade:duration={xfd:.2f}:offset={off:.3f}{ol}"); prev_l = ol
    if run_cmd(bcmd + ["-filter_complex", ";".join(fc), "-map", prev_l, "-t", f"{total:.3f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", "bg_video.mp4"], check=False).returncode != 0:
        open("work/cat.txt", "w").write("\n".join(f"file '{os.path.abspath(c)}'" for c in clips))
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "work/cat.txt", "-t", f"{total:.3f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", "bg_video.mp4"])

    sb = {"version": "dq-v4", "brand": "DAILY QUEST", "tagline": "Life Lessons... For a Better You...", "title": plan.get("title", topic), "lang": lang, "mood": mood, "duration": total, "fps": 24, "scenes": scenes}
    open("storyboard.json", "w", encoding="utf-8").write(json.dumps(sb, ensure_ascii=False, indent=2))
    out_t = [f"BRAND: DAILY QUEST | V4 | {total:.2f}s | {sb['title']}", ""]
    for sc in scenes: out_t += [f"[{sc['start']:.2f}-{sc['end']:.2f}s] {sc['role']} ({sc['sfx']} | {sc.get('video_query','')})", "Cap: " + " / ".join(sc["caption_parts"]), "VO: " + sc["voice"], ""]
    open("script.txt", "w", encoding="utf-8").write("\n".join(out_t))
    print("DAILY QUEST V4 DIRECTOR DONE!")


if __name__ == "__main__":
    asyncio.run(main())
