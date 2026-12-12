import asyncio
import io
import logging
import math
import random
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


def _fit_label(draw: ImageDraw.ImageDraw, text: str, max_width: int) -> tuple[str, ImageFont.ImageFont]:
    label = text
    for size in (28, 24, 20, 17, 14, 12):
        font = _font(size)
        width, _ = _text_size(draw, label, font)
        if width <= max_width:
            return label, font
    font = _font(12)
    while len(label) > 1:
        width, _ = _text_size(draw, label + "…", font)
        if width <= max_width:
            return label + "…", font
        label = label[:-1]
    return "…", font


def render_frame(title: str, names: list[str], rotation: float) -> Image.Image:
    width, height = 720, 820
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    title_font = _font(36)
    title = title.strip() or "Wheel"
    if len(title) > 42:
        title = title[:41] + "…"
    tw, _ = _text_size(draw, title, title_font)
    draw.text(((width - tw) / 2, 28), title, font=title_font, fill=INK)

    cx, cy, radius = width // 2, 450, 280
    sweep = 360 / len(names)
    colors = _colors(len(names))
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    for index, name in enumerate(names):
        start = rotation + index * sweep
        draw.pieslice(box, start=start, end=start + sweep + 0.4, fill=colors[index], outline=(255, 255, 255), width=3)

    label_draw = ImageDraw.Draw(image)
    half = math.radians(sweep / 2)
    chord = 2 * radius * 0.66 * math.sin(half) * 0.82
    max_label = max(36, int(min(chord, radius * 0.55)))
    for index, name in enumerate(names):
        mid = rotation + (index + 0.5) * sweep
        radians = math.radians(mid)
        lx = cx + math.cos(radians) * radius * 0.64
        ly = cy - math.sin(radians) * radius * 0.64
        shown, font = _fit_label(label_draw, name, max_label)
        tw, th = _text_size(label_draw, shown, font)
        draw.text((lx - tw / 2, ly - th / 2), shown, font=font, fill=INK)

    overlay = ImageDraw.Draw(image)
    overlay.ellipse((cx - 34, cy - 34, cx + 34, cy + 34), fill=HUB, outline=INK, width=3)
    tip_y = cy - radius - 8
    overlay.polygon([(cx, tip_y + 36), (cx - 16, tip_y), (cx + 16, tip_y)], fill=POINTER, outline=INK)
    return image


def render_gif(title: str, names: list[str], winner: int) -> bytes:
    sweep = 360 / len(names)
    # Land the middle of the winning slice under the pointer at 12 o'clock (90°).
    final = (90 - (winner + 0.5) * sweep) % 360
    spins = 4
    frames = []
    durations = []
    steps = 18
    for step in range(steps + 1):
        t = step / steps
        eased = 1 - (1 - t) ** 3
        angle = final + 360 * spins * (1 - eased)
        frames.append(render_frame(title, names, angle))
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
            bucket["title"] = clean[:80]
            storage.save("wheel.json", data)
        await interaction.response.send_message(f"Title set to {clean[:80]}.", ephemeral=True)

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
        lines = [f"**{bucket['title']}**"]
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
        await interaction.followup.send(f"**{bucket['title']}**\n{names[winner]}", file=file)


async def setup(bot: commands.Bot):
    await bot.add_cog(Wheel(bot))