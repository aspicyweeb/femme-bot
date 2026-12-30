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
        self.user_id = user_id or ctx.author.id
        await ctx.send(f"Will learn style from <@{self.user_id}>")

    @commands.command(name="gfe_scan")
    @commands.is_owner()
    async def gfe_scan(self, ctx, per_channel: int = 500):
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

        self.style_examples = messages[-80:]
        await status.edit(content=f"Done. Scanned {channels_scanned} channels. Loaded {len(self.style_examples)} style examples.")

    async def _get_reply(self, session, system, user_msg):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg}
            ],
            "temperature": 0.9,
            "max_tokens": 300
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        async with session.post(self.api_url, json=payload, headers=headers) as resp:
            data = await resp.json()
            if resp.status != 200:
                return None, f"API error {resp.status}: {data}"
            content = data["choices"][0]["message"]["content"].strip()
            return content, None

    @commands.command(name="gfe")
    async def gfe(self, ctx, *, message: str):
        if not self.style_examples:
            return await ctx.send("No style examples loaded. Run `!gfe_scan` first.")
        if not self.api_key:
            return await ctx.send("GROQ_API_KEY environment variable is missing.")

        # Recent context
        recent = []
        async for msg in ctx.channel.history(limit=8):
            if msg.id == ctx.message.id:
                continue
            if msg.content:
                recent.append(f"{msg.author.display_name}: {msg.content}")
        recent = recent[::-1]
        recent_text = "\n".join(recent[-5:]) if recent else "(none)"

        # Fewer examples so the model doesn't choke
        examples = "\n".join(f"- {ex}" for ex in self.style_examples[-15:])

        system = f"""Reply exactly like me. Copy my texting style from the examples.

Examples of my messages:
{examples}

Recent chat:
{recent_text}

Reply to the user's message in my style. Keep it short and natural. Always reply with actual text."""

        try:
            async with aiohttp.ClientSession() as session:
                reply, err = await self._get_reply(session, system, message)
                if err:
                    return await ctx.send(err)

                # Retry once if empty
                if not reply:
                    reply, err = await self._get_reply(session, system, message)
                    if err:
                        return await ctx.send(err)

                if not reply:
                    reply = "..."

                await ctx.reply(reply)
        except Exception as e:
            await ctx.send(f"Error: {type(e).__name__}: {e}")

async def setup(bot):
    await bot.add_cog(GFE(bot))