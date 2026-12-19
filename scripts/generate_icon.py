from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFilter


def _lerp(a: float, b: float, t: float) -> int:
    return int(round(a + (b - a) * t))


def generate_icons(out_dir: str) -> tuple[str, str]:
    """Generate a frameless, borderless transparent PNG-style icon and multi-res ICO."""
    os.makedirs(out_dir, exist_ok=True)
    S = 1024  # 4x supersampling for crisp anti-aliased edges

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Document silhouette coordinates (no outer square box!)
    doc_l, doc_t, doc_r, doc_b = 150, 96, 744, 888
    fold = 168
    radius = 64

    # 1. Soft ambient drop shadow behind the floating document
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shd = ImageDraw.Draw(shadow, "RGBA")
    shd.rounded_rectangle((doc_l + 14, doc_t + 26, doc_r + 14, doc_b + 26), radius=radius, fill=(15, 23, 42, 72))
    shd.polygon(
        [(doc_r - fold + 14, doc_t + 26), (doc_r + 24, doc_t + 26), (doc_r + 24, doc_t + fold + 26)],
        fill=(0, 0, 0, 0),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=24))
    canvas = Image.alpha_composite(canvas, shadow)

    # 2. Floating document sheet with subtle cool-white vertical gradient
    sheet_mask = Image.new("L", (S, S), 0)
    sm_draw = ImageDraw.Draw(sheet_mask)
    sm_draw.rounded_rectangle((doc_l, doc_t, doc_r, doc_b), radius=radius, fill=255)
    sm_draw.polygon([(doc_r - fold, doc_t), (doc_r + 8, doc_t), (doc_r + 8, doc_t + fold)], fill=0)

    sheet_grad = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    px = sheet_grad.load()
    for y in range(doc_t, doc_b + 1):
        t = (y - doc_t) / max(1, doc_b - doc_t)
        r = _lerp(255, 239, t)
        g = _lerp(255, 246, t)
        b = _lerp(255, 255, t)
        for x in range(doc_l, doc_r + 1):
            px[x, y] = (r, g, b, 255)

    sheet = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sheet.paste(sheet_grad, (0, 0), sheet_mask)

    # Subtle crisp edge outline on the floating page so it pops on light & dark wallpapers
    edge_draw = ImageDraw.Draw(sheet, "RGBA")
    edge_draw.rounded_rectangle((doc_l, doc_t, doc_r, doc_b), radius=radius, outline=(147, 197, 253, 190), width=8)
    # Re-clear folded top-right triangle outside the fold
    edge_draw.polygon([(doc_r - fold, doc_t - 4), (doc_r + 10, doc_t - 4), (doc_r + 10, doc_t + fold)], fill=(0, 0, 0, 0))
    # Vibrant folded corner dog-ear
    edge_draw.polygon(
        [(doc_r - fold, doc_t), (doc_r - fold, doc_t + fold), (doc_r, doc_t + fold)],
        fill=(59, 130, 246, 255),
    )
    edge_draw.line([(doc_r - fold, doc_t), (doc_r - fold, doc_t + fold), (doc_r, doc_t + fold)], fill=(37, 99, 235, 255), width=6)

    canvas = Image.alpha_composite(canvas, sheet)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # 3. Clean Markdown typography bars inside the floating document
    bar_x = doc_l + 86
    # Bold azure heading pill
    draw.rounded_rectangle((bar_x, 244, bar_x + 250, 298), radius=27, fill=(37, 99, 235, 255))
    # Content lines
    draw.rounded_rectangle((bar_x, 362, doc_r - 104, 400), radius=19, fill=(148, 163, 184, 220))
    draw.rounded_rectangle((bar_x, 444, doc_r - 148, 482), radius=19, fill=(148, 163, 184, 190))
    draw.rounded_rectangle((bar_x, 526, doc_r - 210, 564), radius=19, fill=(148, 163, 184, 165))
    # Subtle Markdown "M" tag at bottom-left of page
    draw.rounded_rectangle((bar_x, 668, bar_x + 178, 762), radius=24, fill=(219, 234, 254, 255))
    m_pts = [
        (bar_x + 36, 740),
        (bar_x + 36, 690),
        (bar_x + 62, 690),
        (bar_x + 89, 720),
        (bar_x + 116, 690),
        (bar_x + 142, 690),
        (bar_x + 142, 740),
        (bar_x + 120, 740),
        (bar_x + 120, 714),
        (bar_x + 89, 744),
        (bar_x + 58, 714),
        (bar_x + 58, 740),
    ]
    draw.polygon(m_pts, fill=(37, 99, 235, 255))

    # 4. Dynamic frameless swift lightning circle badge overlapping bottom-right
    cx, cy, br = 724, 716, 204
    b_shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bsd = ImageDraw.Draw(b_shadow, "RGBA")
    bsd.ellipse((cx - br + 10, cy - br + 20, cx + br + 10, cy + br + 20), fill=(14, 116, 144, 95))
    b_shadow = b_shadow.filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.alpha_composite(canvas, b_shadow)

    badge_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(badge_mask).ellipse((cx - br, cy - br, cx + br, cy + br), fill=255)
    badge_grad = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bpx = badge_grad.load()
    for y in range(cy - br, cy + br + 1):
        t = (y - (cy - br)) / max(1, 2 * br)
        r = _lerp(14, 37, t)
        g = _lerp(165, 99, t)
        b = _lerp(233, 235, t)
        for x in range(cx - br, cx + br + 1):
            bpx[x, y] = (r, g, b, 255)

    badge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    badge.paste(badge_grad, (0, 0), badge_mask)
    bd = ImageDraw.Draw(badge, "RGBA")
    bd.ellipse((cx - br, cy - br, cx + br, cy + br), outline=(255, 255, 255, 245), width=22)

    bolt = [
        (cx + 28, cy - 108),
        (cx - 78, cy + 16),
        (cx - 6, cy + 16),
        (cx - 32, cy + 112),
        (cx + 82, cy - 16),
        (cx + 10, cy - 16),
    ]
    bd.polygon(bolt, fill=(255, 255, 255, 255))
    canvas = Image.alpha_composite(canvas, badge)

    png_256 = canvas.resize((256, 256), Image.Resampling.LANCZOS)
    png_path = os.path.join(out_dir, "app_icon.png")
    ico_path = os.path.join(out_dir, "app_icon.ico")
    png_256.save(png_path, format="PNG")
    png_256.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return png_path, ico_path


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    png_p, ico_p = generate_icons(os.path.join(root, "assets"))
    print("GENERATED:", png_p, ico_p)
