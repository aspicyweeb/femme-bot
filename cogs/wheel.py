import asyncio
import io
import logging
import math
import random
import re
import urllib.request
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

import storage

log = logging.getLogger(__name__)

# Pink, peach, lemon, mint, sky, lavender. Repeats if there are more names.
PASTELS = (
    (255, 184, 196),
    (255, 214, 176),
    (255, 243, 176),
    (190, 232, 186),
    (180, 214, 255),
    (214, 190, 242),
)
INK = (74, 48, 64)
PAPER = (255, 248, 252)
HUB = (255, 252, 254)
POINTER = (255, 140, 176)
EMOJI_RE = re.compile(r"<a?:([a-zA-Z0-9_]+):(\d+)>")

FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def _font(size: int) -> ImageFont.ImageFont:
    for path in FONT_PATHS:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _bucket(data: dict, guild_id: int) -> dict:
    key = str(guild_id)
    bucket = data.get(key)
    if not isinstance(bucket, dict):
        bucket = {}
        data[key] = bucket
    names = bucket.get("names")
    if not isinstance(names, list):
        bucket["names"] = []
    title = bucket.get("title")
    if not isinstance(title, str) or not title.strip():
        bucket["title"] = "Wheel"
    return bucket


def _split_names(raw: str) -> list[str]:
    found = []
    for part in raw.replace("\n", ",").split(","):
        name = " ".join(part.split())
        if not name:
            continue
        found.append(name[:40])
    return found


def _colors(count: int) -> list[tuple[int, int, int]]:
    return [PASTELS[i % len(PASTELS)] for i in range(count)]


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def _fit_label(text: str, room: int, max_height: int) -> tuple[str, ImageFont.ImageFont]:
    label = text
    sizes = [size for size in (26, 22, 18, 15, 13, 11) if size <= max(max_height, 11)]
    if not sizes:
        sizes = [11]
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    for size in sizes:
        font = _font(size)
        width, height = _text_size(probe, label, font)
        if width <= room and height <= max_height:
            return label, font
    font = _font(sizes[-1])
    while len(label) > 1:
        width, _ = _text_size(probe, label + "…", font)
        if width <= room:
            return label + "…", font
        label = label[:-1]
    return "…", font


def _title_bits(title: str) -> list:
    raw = title.strip() or "Wheel"
    for mark in ("**", "__", "~~", "`"):
        raw = raw.replace(mark, "")
    bits = []
    last = 0
    for match in EMOJI_RE.finditer(raw):
        if match.start() > last:
            bits.append(("text", raw[last:match.start()]))
        bits.append(("emoji", match.group(2)))
        last = match.end()
    if last < len(raw):
        bits.append(("text", raw[last:]))
    cleaned = []
    for kind, value in bits:
        if kind == "text":
            value = re.sub(r"\s+", " ", value)
            if not value.strip():
                continue
        cleaned.append((kind, value))
    return cleaned or [("text", "Wheel")]


def _fetch_emoji(emoji_id: str) -> Image.Image | None:
    url = f"https://cdn.discordapp.com/emojis/{emoji_id}.png?size=96"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "femme-bot"})
        with urllib.request.urlopen(request, timeout=6) as resp:
            raw = resp.read()
        image = Image.open(io.BytesIO(raw)).convert("RGBA")
        image.thumbnail((96, 96))
        return image
    except Exception:
        log.warning("couldn't load emoji %s", emoji_id)
        return None


def _emoji_map(title: str) -> dict:
    found = {}
    for match in EMOJI_RE.finditer(title or ""):
        emoji_id = match.group(2)
        if emoji_id not in found:
            found[emoji_id] = _fetch_emoji(emoji_id)
    return found


def _draw_title(image: Image.Image, title: str, emojis: dict) -> int:
    bits = _title_bits(title)
    margin = 28
    max_width = image.width - margin * 2
    chosen = None
    for size in (42, 36, 30, 26, 22, 18):
        font = _font(size)
        pieces = []
        total = 0
        height = size
        for kind, value in bits:
            if kind == "text":
                width, text_height = _text_size(ImageDraw.Draw(image), value, font)
                pieces.append(("text", value, font, width, text_height))
                total += width
                height = max(height, text_height)
            else:
                icon = emojis.get(value)
                if icon is None:
                    continue
                side = int(size * 1.15)
                pieces.append(("emoji", icon, side))
                total += side
                height = max(height, side)
        gaps = 8 * max(0, len(pieces) - 1)
        if total + gaps <= max_width or size == 18:
            chosen = (pieces, total + gaps, height)
            if total + gaps <= max_width:
                break
    pieces, total, height = chosen
    x = (image.width - total) / 2
    y = 22
    draw = ImageDraw.Draw(image)
    for index, piece in enumerate(pieces):
        if index:
            x += 8
        if piece[0] == "text":
            _, text, font, width, text_height = piece
            draw.text((x, y + (height - text_height) / 2), text, font=font, fill=INK)
            x += width
        else:
            _, icon, side = piece
            icon = icon.resize((side, side), Image.Resampling.LANCZOS)
            top = int(y + (height - side) / 2)
            image.paste(icon, (int(x), top), icon)
            x += side
    return int(y + height + 16)


def _paste_label(image: Image.Image, name: str, cx: int, cy: int, radius: int, mid: float, sweep: float) -> None:
    angle = mid % 360
    radians = math.radians(angle)
    inner = 72
    outer = radius * 0.88
    room = max(40, int(outer - inner))
    mid_r = (inner + outer) / 2
    chord = 2 * mid_r * math.sin(math.radians(min(sweep, 80) / 2)) * 0.72
    shown, font = _fit_label(name, room, max(12, int(chord)))
    probe = ImageDraw.Draw(image)
    width, height = _text_size(probe, shown, font)
    stamp = Image.new("RGBA", (width + 4, height + 4), (0, 0, 0, 0))
    ImageDraw.Draw(stamp).text((2, 0), shown, font=font, fill=INK)
    # Run the name out from the middle of the slice. Flip the left half so it stays upright.
    rot = angle + 180 if 90 < angle < 270 else angle
    spun = stamp.rotate(rot, expand=True, resample=Image.Resampling.BICUBIC)
    lx = cx + math.cos(radians) * mid_r
    ly = cy - math.sin(radians) * mid_r
    image.paste(spun, (int(lx - spun.width / 2), int(ly - spun.height / 2)), spun)


def render_frame(title: str, names: list[str], rotation: float, emojis: dict | None = None) -> Image.Image:
    width, height = 900, 1040
    image = Image.new("RGB", (width, height), PAPER)
    header = _draw_title(image, title, emojis or {})
    cx = width // 2
    radius = 360
    cy = header + radius + 28
    if cy + radius + 24 > height:
        cy = height - radius - 24
    sweep = 360 / len(names)
    colors = _colors(len(names))
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    draw = ImageDraw.Draw(image)
    for index, _name in enumerate(names):
        start = rotation + index * sweep
        draw.pieslice(box, start=start, end=start + sweep + 0.35, fill=colors[index], outline=(255, 255, 255), width=3)
    for index, name in enumerate(names):
        mid = rotation + (index + 0.5) * sweep
        _paste_label(image, name, cx, cy, radius, mid, sweep)
    overlay = ImageDraw.Draw(image)
    overlay.ellipse((cx - 36, cy - 36, cx + 36, cy + 36), fill=HUB, outline=INK, width=3)
    tip_y = cy - radius - 6
    overlay.polygon([(cx, tip_y + 34), (cx - 16, tip_y), (cx + 16, tip_y)], fill=POINTER, outline=INK)
    bottom = min(height, cy + radius + 22)
    return image.crop((0, 0, width, bottom))


def render_gif(title: str, names: list[str], winner: int) -> bytes:
    sweep = 360 / len(names)
    # Land the middle of the winning slice under the pointer at 12 o'clock (90°).
    final = (90 - (winner + 0.5) * sweep) % 360
    spins = 4
    emojis = _emoji_map(title)
    frames = []
    durations = []
    steps = 18
    for step in range(steps + 1):
        t = step / steps
        eased = 1 - (1 - t) ** 3
        angle = final + 360 * spins * (1 - eased)
        frames.append(render_frame(title, names, angle, emojis))
        durations.append(70 if step < steps else 2500)
    palette = frames[0].quantize(colors=128)
    packed = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    out = io.BytesIO()
    packed[0].save(
        out,
        format="GIF",
        save_all=True,
        append_images=packed[1:],
        duration=durations,
        loop=0,
        disposal=2,
        optimize=False,
    )
    return out.getvalue()


class Wheel(commands.GroupCog, group_name="wheel", group_description="Pastel prize wheel"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="add", description="Add names. Separate more than one with commas")
    @app_commands.describe(names="One name, or several split by commas")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def add(self, interaction: discord.Interaction, names: str):
        incoming = _split_names(names)
        if not incoming:
            await interaction.response.send_message("Give me at least one name.", ephemeral=True)
            return
        async with storage.lock:
            data = storage.load_obj("wheel.json")
            bucket = _bucket(data, interaction.guild_id)
            have = {item.lower() for item in bucket["names"]}
            added = []
            for name in incoming:
                if name.lower() in have:
                    continue
                if len(bucket["names"]) >= 40:
                    break
                bucket["names"].append(name)
                have.add(name.lower())
                added.append(name)
            storage.save("wheel.json", data)
            count = len(bucket["names"])
        if not added:
            await interaction.response.send_message("Those are already on the wheel, or it's full (40).", ephemeral=True)
            return
        await interaction.response.send_message(
            "Added " + ", ".join(added) + f".\n{count} on the wheel.",
            ephemeral=True,
        )

    @app_commands.command(name="remove", description="Remove one name")
    @app_commands.describe(name="Name to take off")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def remove(self, interaction: discord.Interaction, name: str):
        wanted = " ".join(name.split()).lower()
        async with storage.lock:
            data = storage.load_obj("wheel.json")
            bucket = _bucket(data, interaction.guild_id)
            before = len(bucket["names"])
            bucket["names"] = [item for item in bucket["names"] if item.lower() != wanted]
            storage.save("wheel.json", data)
        if len(bucket["names"]) == before:
            await interaction.response.send_message("That name isn't on the wheel.", ephemeral=True)
            return
        await interaction.response.send_message(f"Removed {name.strip()}.", ephemeral=True)

    @app_commands.command(name="title", description="Set the title drawn above the wheel")
    @app_commands.describe(title="Shown above the wheel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def title(self, interaction: discord.Interaction, title: str):
        clean = " ".join(title.split())
        if not clean:
            await interaction.response.send_message("Title is empty.", ephemeral=True)
            return
        async with storage.lock:
            data = storage.load_obj("wheel.json")
            bucket = _bucket(data, interaction.guild_id)
            bucket["title"] = clean[:200]
            storage.save("wheel.json", data)
        await interaction.response.send_message(f"Title set to {clean[:200]}.", ephemeral=True)

    @app_commands.command(name="list", description="Show the title and every name")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def list_names(self, interaction: discord.Interaction):
        data = storage.load_obj("wheel.json")
        bucket = _bucket(data, interaction.guild_id)
        names = bucket["names"]
        if not names:
            await interaction.response.send_message(f"{bucket['title']}\nNobody on it yet. Use /wheel add.", ephemeral=True)
            return
        lines = [bucket["title"]]
        lines.extend(f"{index}. {name}" for index, name in enumerate(names, start=1))
        await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)

    @app_commands.command(name="clear", description="Remove every name")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def clear(self, interaction: discord.Interaction):
        async with storage.lock:
            data = storage.load_obj("wheel.json")
            bucket = _bucket(data, interaction.guild_id)
            bucket["names"] = []
            storage.save("wheel.json", data)
        await interaction.response.send_message("Wheel cleared.", ephemeral=True)

    @app_commands.command(name="spin", description="Spin the wheel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def spin(self, interaction: discord.Interaction):
        data = storage.load_obj("wheel.json")
        bucket = _bucket(data, interaction.guild_id)
        names = list(bucket["names"])
        if len(names) < 2:
            await interaction.response.send_message("Add at least two names with /wheel add.", ephemeral=True)
            return
        await interaction.response.defer()
        winner = random.randrange(len(names))
        try:
            payload = await asyncio.to_thread(render_gif, bucket["title"], names, winner)
        except Exception:
            log.exception("wheel render failed")
            await interaction.followup.send("Couldn't draw the wheel.", ephemeral=True)
            return
        file = discord.File(io.BytesIO(payload), filename="wheel.gif")
        await interaction.followup.send(f"{bucket['title']}\n{names[winner]}", file=file)


async def setup(bot: commands.Bot):
    await bot.add_cog(Wheel(bot))