import discord
from discord.ext import commands
import aiohttp
import os

class GFE(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.user_id = None          # set this to your Discord user ID
        self.style_examples = []
        self.api_key = os.getenv("GROQ_API_KEY")  # or OPENAI_API_KEY
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"
        self.model = "llama-3.1-8b-instant"  # fast + free tier

    @commands.command(name="gfe_setup")
    @commands.is_owner()
    async def gfe_setup(self, ctx, user_id: int = None):
        """Set the user whose style to copy (defaults to you)."""
        self.user_id = user_id or ctx.author.id
        await ctx.send(f"Will learn style from <@{self.user_id}>")

    @commands.command(name="gfe_scan")
    @commands.is_owner()
    async def gfe_scan(self, ctx, limit: int = 200):
        """Scan recent messages from the target user in this channel."""
        if not self.user_id:
            return await ctx.send("Run `!gfe_setup` first.")

        await ctx.send(f"Scanning last {limit} messages...")
        messages = []
        async for msg in ctx.channel.history(limit=limit):
            if msg.author.id == self.user_id and msg.content and not msg.content.startswith("!"):
                messages.append(msg.content)

        # Keep the most recent ones, reverse so oldest first
        self.style_examples = messages[-50:][::-1]
        await ctx.send(f"Loaded {len(self.style_examples)} style examples.")

    @commands.command(name="gfe")
    async def gfe(self, ctx, *, message: str):
        """Reply in your style."""
        if not self.style_examples:
            return await ctx.send("No style examples loaded. Run `!gfe_scan` first.")

        examples = "\n".join(f"- {ex}" for ex in self.style_examples[-20:])
        system = f"""You are me. Reply exactly like I do.

Examples of how I text:
{examples}

Match the tone, length, punctuation, slang, and style of the examples. Do not add anything I wouldn’t say."""

        async with aiohttp.ClientSession() as session:
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": message}
                ],
                "temperature": 0.8,
                "max_tokens": 200
            }
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            async with session.post(self.api_url, json=payload, headers=headers) as resp:
                data = await resp.json()
                reply = data["choices"][0]["message"]["content"]
                await ctx.reply(reply)

async def setup(bot):
    await bot.add_cog(GFE(bot))