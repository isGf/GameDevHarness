from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def generate_icon(output: Path) -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark slate square matching HarnessWK brand mark (#313946)
    margin = 16
    radius = 48
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=radius,
        fill=(49, 57, 70, 255),
    )
    # Subtle top highlight border
    draw.rounded_rectangle(
        (margin + 3, margin + 3, size - margin - 3, size - margin - 3),
        radius=radius - 3,
        outline=(84, 98, 120, 140),
        width=4,
    )

    # Crisp geometric 'H' monogram in crisp white (#ffffff)
    fg = (250, 249, 246, 255)
    bar_w = 34
    left_x = 64
    right_x = size - 64 - bar_w
    top_y = 60
    bot_y = size - 60
    mid_h = 30
    mid_y = (size - mid_h) // 2

    draw.rounded_rectangle((left_x, top_y, left_x + bar_w, bot_y), radius=8, fill=fg)
    draw.rounded_rectangle((right_x, top_y, right_x + bar_w, bot_y), radius=8, fill=fg)
    draw.rounded_rectangle((left_x, mid_y, right_x + bar_w, mid_y + mid_h), radius=6, fill=fg)

    output.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        output,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    generate_icon(Path(__file__).with_name("HarnessWK.ico"))
