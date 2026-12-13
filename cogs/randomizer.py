import asyncio
import logging
import random

import discord
from discord import app_commands
from discord.ext import commands

import storage

log = logging.getLogger(__name__)

BLUES = (0xD7ECFF, 0xC5E4FF, 0xB7DAFF, 0xA8D2FF, 0xC9E8FF)


def _bucket(data: dict, guild_id: int) -> dict:
    key = str(guild_id)
    bucket = data.get(key)
    if not isinstance(bucket, dict):
        bucket = {}
        data[key] = bucket
    if not isinstance(bucket.get("names"), list):
        bucket["names"] = []
    title = bucket.get("title")
    if not isinstance(title, str) or not title.strip():
        bucket["title"] = "Randomizer"
    return bucket


def _split_names(raw: str) -> list[str]:
    found = []
    for part in raw.replace("\n", ",").split(","):
        name = " ".join(part.split())
        if name:
            found.append(name[:40])
    return found


def _card(title: str, name: str, color: int, landed: bool, count: int) -> discord.Embed:
    embed = discord.Embed(title=title[:256], description=f"# {name}", color=color)
    if landed:
        embed.set_footer(text=f"✦  {count} names")
    return embed


class Randomizer(commands.GroupCog, group_name="randomizer", group_description="Pastel blue name picker"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Set the title and replace the list")
    @app_commands.describe(title="Shown above the name. Emoji and **bold** are fine", names="Comma-separated names")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_list(self, interaction: discord.Interaction, title: str, names: str):
        clean = " ".join(title.split())
        incoming = _split_names(names)
        if not clean:
            await interaction.response.send_message("Title is empty.", ephemeral=True)
            return
        if len(incoming) < 2:
            await interaction.response.send_message("Give me at least two names, split by commas.", ephemeral=True)
            return
        async with storage.lock:
            data = storage.load_obj("randomizer.json")
            bucket = _bucket(data, interaction.guild_id)
            bucket["title"] = clean[:200]
            bucket["names"] = incoming[:80]
            storage.save("randomizer.json", data)
        await interaction.response.send_message(
            f"Ready.\n{clean[:200]}\n{len(bucket['names'])} names. Use /randomizer pick.",
            ephemeral=True,
        )

    @app_commands.command(name="add", description="Add names without wiping the list")
    @app_commands.describe(names="One name, or several split by commas")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def add(self, interaction: discord.Interaction, names: str):
        incoming = _split_names(names)
        if not incoming:
            await interaction.response.send_message("Give me at least one name.", ephemeral=True)
            return
        async with storage.lock:
            data = storage.load_obj("randomizer.json")
            bucket = _bucket(data, interaction.guild_id)
            have = {item.lower() for item in bucket["names"]}
            added = []
            for name in incoming:
                if name.lower() in have or len(bucket["names"]) >= 80:
                    continue
                bucket["names"].append(name)
                have.add(name.lower())
                added.append(name)
            storage.save("randomizer.json", data)
            count = len(bucket["names"])
        if not added:
            await interaction.response.send_message("Those are already on the list, or it's full.", ephemeral=True)
            return
        await interaction.response.send_message("Added " + ", ".join(added) + f".\n{count} names.", ephemeral=True)

    @app_commands.command(name="remove", description="Remove one name")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def remove(self, interaction: discord.Interaction, name: str):
        wanted = " ".join(name.split()).lower()
        async with storage.lock:
            data = storage.load_obj("randomizer.json")
            bucket = _bucket(data, interaction.guild_id)
            before = len(bucket["names"])
            bucket["names"] = [item for item in bucket["names"] if item.lower() != wanted]
            storage.save("randomizer.json", data)
        if len(bucket["names"]) == before:
            await interaction.response.send_message("That name isn't on the list.", ephemeral=True)
            return
        await interaction.response.send_message(f"Removed {name.strip()}.", ephemeral=True)

    @app_commands.command(name="list", description="Show the title and every name")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def list_names(self, interaction: discord.Interaction):
        data = storage.load_obj("randomizer.json")
        bucket = _bucket(data, interaction.guild_id)
        names = bucket["names"]
        if not names:
            await interaction.response.send_message("Nothing yet. Use /randomizer setup.", ephemeral=True)
            return
        lines = [bucket["title"]]
        lines.extend(f"{index}. {name}" for index, name in enumerate(names, start=1))
        await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)

    @app_commands.command(name="clear", description="Remove the title and every name")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def clear(self, interaction: discord.Interaction):
        async with storage.lock:
            data = storage.load_obj("randomizer.json")
            data[str(interaction.guild_id)] = {"title": "Randomizer", "names": []}
            storage.save("randomizer.json", data)
        await interaction.response.send_message("Cleared.", ephemeral=True)

    @app_commands.command(name="pick", description="Flash through the names and land on one")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def pick(self, interaction: discord.Interaction):
        data = storage.load_obj("randomizer.json")
        bucket = _bucket(data, interaction.guild_id)
        names = list(bucket["names"])
        title = bucket["title"]
        if len(names) < 2:
            await interaction.response.send_message("Add at least two names with /randomizer setup.", ephemeral=True)
            return
        winner = random.choice(names)
        await interaction.response.send_message(embed=_card(title, random.choice(names), BLUES[0], False, len(names)))
        previous = None
        for step in range(7):
            await asyncio.sleep(0.28 + step * 0.07)
            choice = random.choice(names)
            if len(names) > 1:
                while choice == previous:
                    choice = random.choice(names)
            previous = choice
            try:
                await interaction.edit_original_response(embed=_card(title, choice, BLUES[step % len(BLUES)], False, len(names)))
            except discord.HTTPException:
                log.exception("randomizer flash skipped a frame")
                break
        await asyncio.sleep(0.45)
        try:
            await interaction.edit_original_response(embed=_card(title, winner, 0x9EDEFF, True, len(names)))
        except discord.HTTPException:
            log.exception("randomizer final frame failed")


async def setup(bot: commands.Bot):
    await bot.add_cog(Randomizer(bot))