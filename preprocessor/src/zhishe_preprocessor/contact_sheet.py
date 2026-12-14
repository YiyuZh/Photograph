"""联系表：每个镜头一张代表帧，按时间排成网格，下方标注镜头号和时间。"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from zhishe_contract.describe import fmt_time

MAX_TILES = 30
GAP = 10
LABEL_HEIGHT = 30
BACKGROUND = (18, 18, 20)
LABEL_COLOR = (225, 225, 228)


def build_contact_sheet(
    tiles: list[tuple[Path, int, float] | tuple[Path, int, float, int | None]],
    output: Path,
    portrait: bool,
) -> Path:
    """``tiles`` 是 (图片路径, 镜头号, 时间[, 镜内序号]) 列表；帧太多时均匀抽样。"""
    if not tiles:
        raise ValueError("没有可用于联系表的关键帧")
    if len(tiles) > MAX_TILES:
        step = (len(tiles) - 1) / (MAX_TILES - 1)
        tiles = [tiles[round(i * step)] for i in range(MAX_TILES)]

    columns = min(len(tiles), 6 if portrait else 4)
    tile_width = 220 if portrait else 360
    with Image.open(tiles[0][0]) as first:
        tile_height = round(tile_width * first.height / first.width)
    rows = math.ceil(len(tiles) / columns)
    sheet = Image.new(
        "RGB",
        (GAP + columns * (tile_width + GAP), GAP + rows * (tile_height + LABEL_HEIGHT + GAP)),
        BACKGROUND,
    )
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=18)
    for position, item in enumerate(tiles):
        path, shot_index, time_sec = item[0], item[1], item[2]
        sub_slot = item[3] if len(item) > 3 else None
        row, column = divmod(position, columns)
        x = GAP + column * (tile_width + GAP)
        y = GAP + row * (tile_height + LABEL_HEIGHT + GAP)
        with Image.open(path) as image:
            image = image.convert("RGB")
            image.thumbnail((tile_width, tile_height), Image.Resampling.LANCZOS)
            sheet.paste(image, (x + (tile_width - image.width) // 2, y + (tile_height - image.height) // 2))
        tag = f"#{shot_index:02d}-{sub_slot}" if sub_slot is not None else f"#{shot_index:02d}"
        draw.text((x + 2, y + tile_height + 5), f"{tag}  {fmt_time(time_sec)}", fill=LABEL_COLOR, font=font)
    sheet.save(output, "JPEG", quality=85, optimize=True)
    return output
