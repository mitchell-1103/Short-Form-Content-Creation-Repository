"""Word-pop captions as an ASS subtitle file, burned in by FFmpeg's libass.

Same words, timing, colors, band and caption style as the editor's own
Captions (pipeline/editor.py), so the layout and safe-zone checks still apply.
libass adds what the PIL sprites can't: smooth anti-aliased outline, soft
blurred shadow and a real eased pop on every caption group.

    python pipeline/editor.py --job job-0001 --captions libass
"""
from __future__ import annotations

import re
from pathlib import Path

PLAY_W, PLAY_H = 1080, 1920
SHADOW = "&H64000000&"        # soft, 60% black
FS_SCALE = 1.55               # libass font size vs PIL pixel size (calibrated on Montserrat ExtraBold)


def ass_color(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    r, g, b = rgb
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}&"


def ass_time(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _escape(word: str) -> str:
    return word.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(captions, family: str, duration: float) -> str:
    """ASS text for every caption group of an editor Captions object."""
    st, fr, L = captions.style, captions.frame, captions.layout
    stroke = int(st.get("stroke_px", 0) or 0)
    act = float(st.get("active_scale", 1.0) or 1.0) if captions.highlight else 1.0
    x = round(fr.cx)
    y = round((fr.band[0] + fr.band[1]) / 2)
    # Montserrat's cell is taller than its caps; the PIL box is centered the same way.
    head = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {PLAY_W}", f"PlayResY: {PLAY_H}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{family},{L['caption_font_px']},{ass_color(captions.fg)},{ass_color(captions.fg)},"
        f"{ass_color((8, 10, 20))},{SHADOW},0,0,0,0,100,100,0,0,1,{stroke},3,5,0,0,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    lines = []
    for gi, g in enumerate(captions.groups):
        words = [captions.shown(t.text) for t in g.tokens]
        from editor import fit_size
        size = fit_size(" ".join(words), captions.fonts, "head", L["caption_font_px"],
                        L["caption_min_font_px"], captions.max_width(fr, st))
        # one event per spoken-word state, like the PIL captions
        starts = [max(g.start, t.start - 0.02) for t in g.tokens]
        starts[0] = g.start
        for hi, s in enumerate(starts):
            e = starts[hi + 1] if hi + 1 < len(starts) else g.end
            if e - s < 0.01:
                continue
            parts = []
            for i, (w, tok) in enumerate(zip(words, g.tokens)):
                tone = captions.tone_color(tok.text)
                color = tone or (captions.hl if (captions.highlight and i == hi) else captions.fg)
                if tone and captions.highlight and i != hi and st.get("style") == "word_pop":
                    color = tuple(int(0.55 * c + 0.45 * 255) for c in tone)
                big = act != 1.0 and i == hi
                sc = round(100 * act) if big else 100
                parts.append(f"{{\\c{ass_color(color)}\\fscx{sc}\\fscy{sc}}}{_escape(w)}")
            pop = "\\fscx92\\fscy92\\t(0,90,\\fscx100\\fscy100)" if hi == 0 else ""
            lines.append(f"Dialogue: 0,{ass_time(s)},{ass_time(min(e, duration))},Cap,,0,0,0,,"
                         f"{{\\an5\\pos({x},{y})\\fs{round(size * FS_SCALE)}\\blur0.6{pop}}}" + " ".join(parts))
    return "\n".join(head + lines) + "\n"


def write_ass(captions, fonts, path: Path, duration: float) -> Path:
    fam, sub = fonts.get("head", 40).getname()
    family = fam if sub in ("Regular", "Bold") else f"{fam} {sub}"   # "Montserrat ExtraBold" for the static file
    path.write_text(build_ass(captions, family, duration), encoding="utf-8")
    return path


def ffmpeg_filter(ass_path: Path, fonts_dir: Path) -> str:
    esc = lambda p: re.sub(r"([\\:'\[\],])", r"\\\1", str(p))
    return f"ass=filename={esc(ass_path)}:fontsdir={esc(fonts_dir)}"
