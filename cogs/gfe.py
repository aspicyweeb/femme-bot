import discord
from discord.ext import commands
import aiohttp
import os
import asyncio

class GFE(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.user_id = None
        self.style_examples = []
        self.api_key = os.getenv("GROQ_API_KEY")
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"
        self.model = "openai/gpt-oss-20b"

    @commands.command(name="gfe_setup")
    @commands.is_owner()
    async def gfe_setup(self, ctx, user_id: int = None):
        """Set the user whose style to copy (defaults to you)."""
        self.user_id = user_id or ctx.author.id
        await ctx.send(f"Will learn style from <@{self.user_id}>")

    @commands.command(name="gfe_scan")
    @commands.is_owner()
    async def gfe_scan(self, ctx, per_channel: int = 500):
        """Scan the whole server for your messages.
        per_channel = how many messages to check in each channel (default 500).
        """
        if not self.user_id:
            return await ctx.send("Run `!gfe_setup` first.")
        if not ctx.guild:
            return await ctx.send("This only works in a server.")

        status = await ctx.send("Starting full server scan...")
        messages = []
        channels_scanned = 0

        for channel in ctx.guild.text_channels:
            if not channel.permissions_for(ctx.guild.me).read_message_history:
                continue
            try:
                async for msg in channel.history(limit=per_channel):
                    if msg.author.id == self.user_id and msg.content and not msg.content.startswith(("!", "/")):
                        messages.append(msg.content)
                channels_scanned += 1
                if channels_scanned % 5 == 0:
                    await status.edit(content=f"Scanned {channels_scanned} channels... found {len(messages)} messages so far")
                await asyncio.sleep(0.4)
            except Exception:
                continue

        # Keep the most recent examples so the prompt stays reasonable
        self.style_examples = messages[-100:]
        await status.edit(content=f"Done. Scanned {channels_scanned} channels. Loaded {len(self.style_examples)} style examples.")

    @commands.command(name="gfe")
    async def gfe(self, ctx, *, message: str):
        """Reply in your style."""
        if not self.style_examples:
            return await ctx.send("No style examples loaded. Run `!gfe_scan` first.")
        if not self.api_key:
            return await ctx.send("GROQ_API_KEY environment variable is missing.")

        examples = "\n".join(f"- {ex}" for ex in self.style_examples[-25:])
        system = f"""You are me. Reply exactly like I do.

Examples of how I text:
{examples}

Match the tone, length, punctuation, slang, and style of the examples. Do not add anything I wouldn’t say."""

        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": message}
                    ],
                    "temperature": 0.8,
                    "max_tokens": 250
                }
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                }
                async with session.post(self.api_url, json=payload, headers=headers) as resp:
                    data = await resp.json()
                    if resp.status != 200:
                        return await ctx.send(f"API error {resp.status}: {data}")
                    reply = data["choices"][0]["message"]["content"]
                    await ctx.reply(reply)
        except Exception as e:
            await ctx.send(f"Error: {type(e).__name__}: {e}")

async def setup(bot):
    await bot.add_cog(GFE(bot))