import json
import os
import shutil
from pathlib import Path
from .config import BGM_DIR
from .db import get_conn, new_id, now_ts
from .storage import project_dir

_SEED_OMNI_RAW = os.environ.get("SEED_OMNI_DIR", "").strip()
OLD_OMNI = Path(_SEED_OMNI_RAW) if _SEED_OMNI_RAW else None

SEED_PROMPTS = {
    1: ("Vrindavan Lane Walk", "Little blue-skinned Kanha walks happily forward along the sunlit petal-strewn Vrindavan lane holding his clay makhan pot with both hands, gentle joyful bounce, peacock feather swaying softly, white calf blinking on the left, pink flower petals drifting."),
    2: ("Thoughtful Pause", "Close-up of little Kanha pausing thoughtfully, blinking his big expressive eyes, looking upward with a sweet curious smile while gently cradling his clay makhan pot."),
    3: ("Talking to Maiya", "Little Kanha talking excitedly and playfully to Maiya Yashoda, gesturing with his raised right hand while Maiya listens with a warm tender smile."),
    4: ("Sad Boy Under Tree", "The sad little poor boy sits alone beneath the great banyan tree, chin resting on his hand, blinking slowly with downcast tearful eyes."),
    5: ("Kanha Comforts Boy", "Little Kanha leans forward kindly toward the boy under the banyan tree, gesturing warmly with his open hand."),
    6: ("Boy Crying Close-Up", "Close-up of the tearful little boy looking up pleadingly, glistening tears rolling gently down his cheeks as he raises his small open hands."),
    7: ("Kanha's Compassion", "Close-up of little Kanha looking down tenderly at his clay makhan pot, eyes softening with deep compassion in warm golden light."),
    8: ("Sharing the Makhan Pot", "Close-up of little Kanha smoothly extending the clay makhan pot into the boy's reaching hands as the boy lights up in gratitude."),
    9: ("Offering With Love", "Medium shot under the banyan tree as little Kanha lovingly offers the clay makhan pot to the boy, smiling warmly."),
    10: ("Grateful Wonder", "Over-the-shoulder shot of the little boy hugging the clay makhan pot closely, blinking softly with shining grateful eyes."),
    11: ("Kanha's Radiant Smile", "Close-up of little Kanha beaming with a joyful, magical smile under the banyan tree, peacock feather gently swaying."),
    12: ("Running Home Joyfully", "The overjoyed little boy runs happily forward along the sunny Vrindavan path hugging the clay makhan pot while Kanha waves behind."),
    13: ("Feeding Mother", "Heartwarming close-up of the joyful boy feeding a pinch of white makhan to his delighted mother as she hugs him warmly."),
    14: ("Sunset Bansuri Finale", "Peaceful golden sunset over Vrindavan river and temples, pink petals drifting as little Kanha serenely plays his bansuri flute."),
}

SEED_DIALOGUES = {
    1: ("narrator", "वृंदावन की गलियों में एक दिन नन्हे कान्हा अपनी माखन की मटकी लेकर निकले।", "warm, gentle Indian storytelling"),
    2: ("narrator", "लेकिन आज उनके मन में कुछ अलग ही था।", "softly intrigued storytelling"),
    3: ("kanha", "मैया! आज मैं माखन नहीं खाऊँगा, आज किसी भूखे को खिलाऊँगा।", "excited, playful, magical child voice"),
    4: ("narrator", "थोड़ी दूर जाते ही कान्हा को एक छोटा बालक पेड़ के नीचे बैठा रोता हुआ दिखाई दिया।", "soft, compassionate storytelling"),
    5: ("kanha", "अरे मित्र! तुम यहाँ अकेले क्यों बैठे हो? और रो क्यों रहे हो?", "sweet, caring, gentle child voice"),
    6: ("balak", "कान्हा! मेरे घर में खाने को कुछ नहीं है। मेरी माँ भी भूखी है।", "tearful, trembling soft young voice"),
    7: ("narrator", "बालक की बात सुनकर कान्हा का हृदय पिघल गया।", "tender, deeply moved storytelling"),
    8: ("narrator", "उन्होंने तुरंत अपनी माखन की मटकी उसकी ओर बढ़ा दी।", "warm, uplifting storytelling"),
    9: ("kanha", "लो मित्र! इसे अपनी माँ के पास ले जाओ। उनकी मुस्कान ही मेरी सबसे बड़ी खुशी है।", "radiant, loving magical child voice"),
    10: ("balak", "लेकिन कान्हा, तुम क्या खाओगे?", "innocent, surprised soft young voice"),
    11: ("kanha", "दूसरों का पेट भरने से जो खुशी मिलती है, वही मेरा माखन है।", "joyful, enchanting smiling child voice"),
    12: ("narrator", "उस दिन नन्हे कान्हा ने सबको सिखाया कि सच्ची खुशी अपने लिए जीने में नहीं,", "heartwarming devotional storytelling"),
    13: ("narrator", "बल्कि दूसरों के चेहरे पर मुस्कान लाने में है।", "heartwarming devotional storytelling"),
    14: ("narrator", "किसी भूखे को भोजन जरूर कराएँ। यही सच्ची सेवा है। जय श्री कृष्ण!", "peaceful, inspiring devotional finale"),
}


def seed_if_empty():
    with get_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM projects").fetchone()["c"]
        if cnt > 0:
            return
        if not OLD_OMNI or not OLD_OMNI.exists():
            return

    ts = now_ts()
    pid = "kanha_demo"
    pdir = project_dir(pid)

    # Copy reusable BGM into bgm_library
    bgm_src = OLD_OMNI / "audio" / "bgm_raw.wav"
    bgm_name = ""
    if bgm_src.is_file():
        bgm_name = "vrindavan_bansuri_santoor.wav"
        shutil.copy2(bgm_src, BGM_DIR / bgm_name)

    # Copy initial showcase final video & SRT if present
    out_vid = ""
    out_srt = ""
    out_dur = 0.0
    src_mp4 = OLD_OMNI / "Kanha_Ki_Matki_Animated_1080p.mp4"
    src_srt = OLD_OMNI / "Kanha-hi.srt"
    if src_mp4.is_file():
        dst_mp4 = pdir / "exports" / "final_1080p.mp4"
        shutil.copy2(src_mp4, dst_mp4)
        out_vid = str(dst_mp4)
        out_dur = 75.55
    if src_srt.is_file():
        dst_srt = pdir / "exports" / "subtitles.srt"
        shutil.copy2(src_srt, dst_srt)
        out_srt = str(dst_srt)

    # Read saved voices & timeline
    old_voices = {}
    vfile = OLD_OMNI / "audio" / "voices.json"
    if vfile.is_file():
        old_voices = json.loads(vfile.read_text(encoding="utf-8"))

    old_tl = {}
    tfile = OLD_OMNI / "audio" / "timeline.json"
    if tfile.is_file():
        old_tl = json.loads(tfile.read_text(encoding="utf-8"))
    scenes_meta = {s["scene"]: s for s in old_tl.get("scenes", [])}

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO projects
            (id, title, description, language, video_engine, voice_enabled, tts_provider,
             lip_sync_enabled, upscale_enabled, bgm_mode, bgm_track, output_video_path,
             output_srt_path, output_duration, status, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                pid,
                "कान्हा की मटकी और सच्ची खुशी",
                "Pre-loaded Vrindavan storybook episode — edit any scene, continue the story, swap endings, or render with Modal Wan 2.2!",
                "hi-IN",
                "modal_wan22",
                1,
                "gemini",
                1,
                1,
                "library",
                bgm_name,
                out_vid,
                out_srt,
                out_dur,
                "ready" if out_vid else "draft",
                ts,
                ts,
            ),
        )

        role_to_id = {}
        voice_defs = [
            ("narrator", "Narrator (Didi)", "narrator", "female", "Warm, soothing Indian woman storyteller in clear, melodic Hindi."),
            ("kanha", "Little Kanha", "character", "female", "Bright, sparkling, innocent, magical animated child soprano in Hindi."),
            ("balak", "Little Boy", "character", "male", "Soft, tender, tearful young character voice in Hindi."),
        ]
        for role_key, name, rlabel, gender, desc in voice_defs:
            vid = new_id("v")
            role_to_id[role_key] = vid
            p_vid = old_voices.get(role_key, {}).get("voice_id", "")
            conn.execute(
                """
                INSERT INTO voices
                (id, project_id, name, role_label, provider, provider_voice_id, gender, language_code, description, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (vid, pid, name, rlabel, "gemini", p_vid, gender, "hi-IN", desc, ts),
            )

        for sn in range(1, 15):
            kf_src = OLD_OMNI / "keyframes" / f"scene_{sn:02d}.png"
            kf_dst = pdir / "keyframes" / f"scene_{sn:02d}.png"
            if kf_src.is_file():
                shutil.copy2(kf_src, kf_dst)

            # Copy voice WAV for scenes 1..11 & 14 (12..13 share line_12 in old export)
            v_dst_str = ""
            v_dur = 0.0
            v_status = "pending"
            line_map = {**{i: f"line_{i:02d}" for i in range(1, 12)}, 14: "line_13"}
            if sn in line_map:
                wav_src = OLD_OMNI / "audio" / f"{line_map[sn]}_trim.wav"
                if wav_src.is_file():
                    wav_dst = pdir / "audio" / f"scene_{sn:02d}.wav"
                    shutil.copy2(wav_src, wav_dst)
                    v_dst_str = str(wav_dst)
                    v_status = "ready"
                    for lp in old_tl.get("lines", []):
                        if lp["id"] == line_map[sn]:
                            v_dur = float(lp["duration"])

            # Copy pre-rendered animated clip (prefer Omni 1080p clip for instant playback)
            clip_src = OLD_OMNI / "clips" / f"scene_{sn:02d}.mp4"
            clip_raw_str = ""
            clip_enh_str = ""
            clip_status = "pending"
            if clip_src.is_file():
                clip_dst = pdir / "clips_enhanced" / f"scene_{sn:02d}.mp4"
                shutil.copy2(clip_src, clip_dst)
                clip_raw_str = str(clip_dst)
                clip_enh_str = str(clip_dst)
                clip_status = "ready"

            title, motion = SEED_PROMPTS[sn]
            role_key, dialogue, style = SEED_DIALOGUES[sn]
            dur = float(scenes_meta.get(sn, {}).get("duration") or 5.0)
            conn.execute(
                """
                INSERT INTO scenes
                (id, project_id, order_index, title, image_path, voice_id, dialogue, speech_style,
                 motion_prompt, duration, voice_audio_path, voice_duration, clip_raw_path,
                 clip_enhanced_path, clip_status, voice_status, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    f"sc_{sn:02d}",
                    pid,
                    sn - 1,
                    title,
                    str(kf_dst) if kf_dst.is_file() else "",
                    role_to_id[role_key],
                    dialogue,
                    style,
                    motion,
                    round(dur, 2),
                    v_dst_str,
                    v_dur,
                    clip_raw_str,
                    clip_enh_str,
                    clip_status,
                    v_status,
                    ts,
                ),
            )
