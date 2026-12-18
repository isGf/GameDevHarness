from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


def generate_icon(output: Path) -> None:
    # Render at 4x resolution and downsample with Lanczos for crisp anti-aliased edges
    scale = 4
    size = 256 * scale
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark slate square matching GameDevHarness brand mark (#313946)
    margin = 16 * scale
    radius = 48 * scale
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=radius,
        fill=(49, 57, 70, 255),
    )
    # Subtle inner highlight border (alpha-composited so it never punches through background alpha)
    border = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        (margin + 3 * scale, margin + 3 * scale, size - margin - 3 * scale, size - margin - 3 * scale),
        radius=radius - 3 * scale,
        outline=(84, 98, 120, 140),
        width=4 * scale,
    )
    img = Image.alpha_composite(img, border)

    # Crisp geometric 'G' monogram in warm off-white (#faf9f6)
    fg = (250, 249, 246, 255)
    cx = cy = size // 2
    outer_r = 74 * scale
    inner_r = 43 * scale
    glyph = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glyph)

    gdraw.ellipse((cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r), fill=fg)
    gdraw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), fill=(0, 0, 0, 0))
    # Open the upper-right quadrant (315 deg -> 360 deg in Pillow clockwise coordinates)
    pad = 8 * scale
    gdraw.pieslice(
        (cx - outer_r - pad, cy - outer_r - pad, cx + outer_r + pad, cy + outer_r + pad),
        start=316,
        end=360,
        fill=(0, 0, 0, 0),
    )
    # Horizontal inward crossbar aligned to the right edge of the circle
    bar_top = cy - 9 * scale
    bar_bot = cy + 19 * scale
    bar_left = cx - 2 * scale
    bar_right = cx + outer_r
    gdraw.rounded_rectangle(
        (bar_left, bar_top, bar_right, bar_bot),
        radius=6 * scale,
        fill=fg,
    )
    # Clip the crossbar flush against the outer circle silhouette
    outer_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(outer_mask).ellipse((cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r), fill=255)
    glyph_alpha = ImageChops.darker(glyph.getchannel("A"), outer_mask)
    glyph.putalpha(glyph_alpha)

    composed = Image.alpha_composite(img, glyph)
    final_img = composed.resize((256, 256), Image.Resampling.LANCZOS)

    output.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(
        output,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    generate_icon(Path(__file__).with_name("GameDevHarness.ico"))
