import os
import json
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord.ext import commands
from discord import app_commands

# ============================================================
# CONFIG
# ============================================================
TOKEN = os.getenv("DISCORD_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")
GUILD_ID = int(os.getenv("GUILD_ID", "1407568064987533473"))  # optional, faster slash sync if set

EMBED_COLOR = 0x8240B7
SUCCESS_COLOR = 0x22C55E
ERROR_COLOR = 0xEF4444
WAIT_COLOR = 0xF59E0B

# Ticket roles
SUPPORT_ROLE_ID = 1477411291856638044
GIRL_SUPPORT_ROLE_ID = 1488192711566561300
ADMINISTRATOR_ROLE_ID = 1488194280710344776

# Extra permission roles for Claim / Close error embed
EXTRA_TICKET_PERMISSION_ROLE_IDS = {
    1466102368356798801,
    1479205207689920625,
    1484221403711541432,
    1482227493909037076,
    1482227629720342670,
}

# Channels
TICKET_REQUEST_LOG_CHANNEL_ID = 1471981262351634474
TICKET_CLOSE_LOG_CHANNEL_ID = 1488204071616647258
AUTO_THREAD_CHANNEL_IDS = {1487508885513179378, 1104918419121385533}

# Auto reactions
AUTO_REACTION_EMOJIS = [
    1488247009847808162,
    1458216548899618898,
    1458212400678440992,
]

# Images
PANEL_IMAGE_URL = "https://i.postimg.cc/0Nw4BvMv/tsmym-bdwn-%CA%BFnwan.png"
RULES_IMAGE_URL = "https://i.postimg.cc/ZYcMgVRy/hl-ant-mtakd-mn-fth-altdhkrt.png"
SUCCESS_IMAGE_URL = "https://i.postimg.cc/GhvHd8WV/copyright-success.png"
WAIT_IMAGE_URL = "https://i.postimg.cc/ZqGGbntC/copyright-wait.png"
FAIL_IMAGE_URL = "https://i.postimg.cc/SRdN551G/copyright-fail.png"
INFO_IMAGE_URL = RULES_IMAGE_URL  # change later if you want a different image for Some Information

DB_FILE = "data.json"

# ============================================================
# INTENTS / BOT
# ============================================================
intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.messages = True
intents.message_content = False

bot = commands.Bot(command_prefix="!", intents=intents)

# ============================================================
# STORAGE
# ============================================================
def default_db() -> dict:
    return {
        "ticket_counter": 0,
        "tickets": {},
        "user_open_ticket": {},
        "message_counts": {},
        "support_message_counts": {},
        "warnings": {},
        "panel_message_ids": [],
    }


def load_db() -> dict:
    if not os.path.exists(DB_FILE):
        data = default_db()
        save_db(data)
        return data
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        data = default_db()
        save_db(data)
        return data


def save_db(data: dict) -> None:
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


db = load_db()

# ============================================================
# HELPERS
# ============================================================
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return now_utc().isoformat()


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def fmt_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return "Unknown"
    return discord.utils.format_dt(dt, style="F")


def user_has_any_role(member: discord.Member, role_ids: set[int]) -> bool:
    return any(role.id in role_ids for role in member.roles)


def sanitize_name(text: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in text)
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-")[:40] or "user"


def get_ticket_type_config(ticket_type: str) -> dict:
    mapping = {
        "support": {
            "label": "Support Ticket",
            "role_id": SUPPORT_ROLE_ID,
            "prefix": "support",
        },
        "girl": {
            "label": "Girl Ticket",
            "role_id": GIRL_SUPPORT_ROLE_ID,
            "prefix": "girl",
        },
        "administrator": {
            "label": "Administrator Ticket",
            "role_id": ADMINISTRATOR_ROLE_ID,
            "prefix": "admin",
        },
    }
    return mapping[ticket_type]


def make_embed(title: str, description: str = "", color: int = EMBED_COLOR) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    return embed


def get_required_roles_text(guild: discord.Guild) -> str:
    lines = []
    for role_id in EXTRA_TICKET_PERMISSION_ROLE_IDS:
        role = guild.get_role(role_id)
        lines.append(f"• {role.mention if role else f'<@&{role_id}>'}")
    return "\n".join(lines)


def ensure_guild_bucket(container: dict, guild_id: int) -> dict:
    key = str(guild_id)
    if key not in container:
        container[key] = {}
    return container[key]


def increment_message_count(guild_id: int, user_id: int, support: bool = False) -> None:
    guild_bucket = ensure_guild_bucket(db["message_counts"], guild_id)
    uid = str(user_id)
    guild_bucket[uid] = guild_bucket.get(uid, 0) + 1
    if support:
        support_bucket = ensure_guild_bucket(db["support_message_counts"], guild_id)
        support_bucket[uid] = support_bucket.get(uid, 0) + 1
    save_db(db)


def top_member(guild_id: int, support: bool = False) -> Optional[tuple[int, int]]:
    source = db["support_message_counts"] if support else db["message_counts"]
    bucket = source.get(str(guild_id), {})
    if not bucket:
        return None
    uid, count = max(bucket.items(), key=lambda item: item[1])
    return int(uid), int(count)


def reset_counts(guild_id: int, support: bool = False) -> None:
    source = db["support_message_counts"] if support else db["message_counts"]
    source[str(guild_id)] = {}
    save_db(db)


def get_warning_count(guild_id: int, user_id: int) -> int:
    bucket = ensure_guild_bucket(db["warnings"], guild_id)
    return int(bucket.get(str(user_id), 0))


def add_warning(guild_id: int, user_id: int) -> int:
    bucket = ensure_guild_bucket(db["warnings"], guild_id)
    uid = str(user_id)
    bucket[uid] = int(bucket.get(uid, 0)) + 1
    save_db(db)
    return bucket[uid]


def remove_warning(guild_id: int, user_id: int) -> int:
    bucket = ensure_guild_bucket(db["warnings"], guild_id)
    uid = str(user_id)
    current = int(bucket.get(uid, 0))
    if current > 0:
        bucket[uid] = current - 1
    save_db(db)
    return int(bucket.get(uid, 0))


def parse_duration(text: str) -> Optional[timedelta]:
    text = text.strip().lower()
    if not text:
        return None
    try:
        unit = text[-1]
        value = int(text[:-1])
    except Exception:
        return None
    if value <= 0:
        return None
    if unit == "s":
        return timedelta(seconds=value)
    if unit == "m":
        return timedelta(minutes=value)
    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    return None


def support_command_allowed(member: discord.Member) -> bool:
    return user_has_any_role(member, {SUPPORT_ROLE_ID, GIRL_SUPPORT_ROLE_ID, ADMINISTRATOR_ROLE_ID})


def best_reset_allowed(member: discord.Member) -> bool:
    return user_has_any_role(member, {ADMINISTRATOR_ROLE_ID})


def ticket_button_allowed(member: discord.Member, ticket_role_id: int) -> bool:
    allowed_roles = set(EXTRA_TICKET_PERMISSION_ROLE_IDS)
    allowed_roles.add(ticket_role_id)
    allowed_roles.add(ADMINISTRATOR_ROLE_ID)
    return user_has_any_role(member, allowed_roles)


async def send_permission_error(interaction: discord.Interaction) -> None:
    if not interaction.guild:
        return
    embed = make_embed(
        title="Permission System",
        description=(
            "You do not have permission to use this command.\n\n"
            "• Required roles:\n"
            f"{get_required_roles_text(interaction.guild)}"
        ),
        color=ERROR_COLOR,
    )
    embed.set_image(url=FAIL_IMAGE_URL)
    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def send_simple_success(interaction: discord.Interaction, title: str, description: str) -> None:
    embed = make_embed(title=title, description=description, color=SUCCESS_COLOR)
    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================
# FEEDBACK VIEW
# ============================================================
class FeedbackView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def handle_rating(self, interaction: discord.Interaction, stars: int):
        embed = make_embed(
            title="Thank you",
            description=f"Your feedback has been received: {'⭐' * stars}",
            color=SUCCESS_COLOR,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="⭐", style=discord.ButtonStyle.secondary, custom_id="feedback_1")
    async def one(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.handle_rating(interaction, 1)

    @discord.ui.button(label="⭐⭐", style=discord.ButtonStyle.secondary, custom_id="feedback_2")
    async def two(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.handle_rating(interaction, 2)

    @discord.ui.button(label="⭐⭐⭐", style=discord.ButtonStyle.secondary, custom_id="feedback_3")
    async def three(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.handle_rating(interaction, 3)

    @discord.ui.button(label="⭐⭐⭐⭐", style=discord.ButtonStyle.secondary, custom_id="feedback_4")
    async def four(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.handle_rating(interaction, 4)

    @discord.ui.button(label="⭐⭐⭐⭐⭐", style=discord.ButtonStyle.secondary, custom_id="feedback_5")
    async def five(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.handle_rating(interaction, 5)


# ============================================================
# TICKET VIEWS
# ============================================================
class TicketActionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.secondary, custom_id="ticket_claim")
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not interaction.channel:
            return

        ticket = db["tickets"].get(str(interaction.channel.id))
        if not ticket:
            await interaction.response.send_message("This ticket record was not found.", ephemeral=True)
            return

        role_id = int(ticket["responsible_role_id"])
        if not isinstance(interaction.user, discord.Member) or not ticket_button_allowed(interaction.user, role_id):
            await send_permission_error(interaction)
            return

        if ticket.get("claimed_by"):
            member = interaction.guild.get_member(int(ticket["claimed_by"]))
            await interaction.response.send_message(
                f"This ticket is already claimed by {member.mention if member else 'someone' }.",
                ephemeral=True,
            )
            return

        ticket["claimed_by"] = interaction.user.id
        ticket["claimed_at"] = iso_now()
        save_db(db)

        embed = make_embed(
            title="Ticket System",
            description=f"The ticket has been claimed by {interaction.user.mention}.",
            color=SUCCESS_COLOR,
        )
        embed.set_image(url=SUCCESS_IMAGE_URL)
        await interaction.response.send_message(embed=embed)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.secondary, custom_id="ticket_close")
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not interaction.channel:
            return

        ticket = db["tickets"].get(str(interaction.channel.id))
        if not ticket:
            await interaction.response.send_message("This ticket record was not found.", ephemeral=True)
            return

        role_id = int(ticket["responsible_role_id"])
        if not isinstance(interaction.user, discord.Member) or not ticket_button_allowed(interaction.user, role_id):
            await send_permission_error(interaction)
            return

        guild = interaction.guild
        opener = guild.get_member(int(ticket["opener_id"]))
        claimed_by = guild.get_member(int(ticket["claimed_by"])) if ticket.get("claimed_by") else None
        opened_at = parse_iso(ticket.get("opened_at"))
        closed_at = now_utc()
        reason = ticket.get("reason", "No reason")
        ticket_label = ticket.get("ticket_label", "Unknown Ticket")
        ticket_id = ticket.get("ticket_id", 0)

        # DM summary
        if opener:
            try:
                summary = make_embed(
                    title="Your ticket has been closed.",
                    description=(
                        f"**Opened By:** {opener.mention}\n"
                        f"**Claimed By:** {(claimed_by.mention if claimed_by else 'Not claimed')}\n"
                        f"**Reason:** {reason}\n"
                        f"**Closed By:** {interaction.user.mention}\n"
                        f"**Opened At:** {fmt_dt(opened_at)}\n"
                        f"**Closed At:** {fmt_dt(closed_at)}\n"
                        f"**Ticket ID:** {ticket_id}"
                    ),
                    color=EMBED_COLOR,
                )
                await opener.send(embed=summary)

                feedback = make_embed(
                    title="We value your feedback",
                    description="Please rate your experience:",
                    color=EMBED_COLOR,
                )
                await opener.send(embed=feedback, view=FeedbackView())
            except Exception:
                pass

        # close log
        log_channel = guild.get_channel(TICKET_CLOSE_LOG_CHANNEL_ID)
        if isinstance(log_channel, discord.TextChannel):
            log_embed = make_embed(
                title="Ticket Closed",
                description=(
                    f"**User:** {opener.mention if opener else f'<@{ticket.get('opener_id')}>'}\n"
                    f"**Claimed By:** {claimed_by.mention if claimed_by else 'Not claimed'}\n"
                    f"**Ticket Type:** {ticket_label}\n"
                    f"**Reason:** {reason}"
                ),
                color=EMBED_COLOR,
            )
            await log_channel.send(embed=log_embed)

        # mark closed in db before deleting channel
        db["user_open_ticket"].pop(str(ticket.get("opener_id")), None)
        db["tickets"].pop(str(interaction.channel.id), None)
        save_db(db)

        await interaction.response.send_message("Closing ticket...", ephemeral=True)
        await asyncio.sleep(1)
        try:
            await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
        except Exception:
            pass


class TicketReasonModal(discord.ui.Modal, title="Ticket System"):
    reason = discord.ui.TextInput(
        label="Reason",
        placeholder="Please provide all the details of the reason for opening the ticket.",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=1000,
    )

    def __init__(self, ticket_type_key: str):
        super().__init__()
        self.ticket_type_key = ticket_type_key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("This can only be used in a server.", ephemeral=True)
            return

        user_id_key = str(interaction.user.id)
        existing_channel_id = db["user_open_ticket"].get(user_id_key)
        if existing_channel_id:
            ch = interaction.guild.get_channel(int(existing_channel_id))
            if ch:
                await interaction.response.send_message(
                    f"You already have an open ticket: {ch.mention}",
                    ephemeral=True,
                )
                return
            db["user_open_ticket"].pop(user_id_key, None)
            save_db(db)

        cfg = get_ticket_type_config(self.ticket_type_key)
        responsible_role = interaction.guild.get_role(cfg["role_id"])

        db["ticket_counter"] += 1
        ticket_id = db["ticket_counter"]
        save_db(db)

        channel_name = f"{cfg['prefix']}-{sanitize_name(interaction.user.display_name)}-{ticket_id}"

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
            ),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
        }
        if responsible_role:
            overwrites[responsible_role] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_messages=True,
            )

        category = None
        if isinstance(interaction.channel, discord.TextChannel):
            category = interaction.channel.category

        ticket_channel = await interaction.guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            reason=f"Ticket opened by {interaction.user}",
        )

        db["tickets"][str(ticket_channel.id)] = {
            "ticket_id": ticket_id,
            "ticket_label": cfg["label"],
            "ticket_type_key": self.ticket_type_key,
            "opener_id": interaction.user.id,
            "responsible_role_id": cfg["role_id"],
            "reason": str(self.reason),
            "opened_at": iso_now(),
            "claimed_by": None,
            "claimed_at": None,
        }
        db["user_open_ticket"][user_id_key] = ticket_channel.id
        save_db(db)

        # request log
        request_log = interaction.guild.get_channel(TICKET_REQUEST_LOG_CHANNEL_ID)
        if isinstance(request_log, discord.TextChannel):
            mention_role = responsible_role.mention if responsible_role else f"<@&{cfg['role_id']}>"
            request_embed = make_embed(
                title="Ticket Request",
                description=(
                    f"**User:** {interaction.user.mention}\n"
                    f"**Ticket Type:** {cfg['label']}\n"
                    f"**Reason:** {self.reason}\n"
                    f"**Responsible Role:** {mention_role}"
                ),
                color=EMBED_COLOR,
            )
            await request_log.send(content=f"{mention_role}", embed=request_embed)

        # ticket channel main embed
        top_mentions = f"{interaction.user.mention} {(responsible_role.mention if responsible_role else f'<@&{cfg['role_id']}>')}"
        wait_embed = make_embed(
            title=f"Ticket Created - {cfg['label']}",
            description=(
                "Please wait for the staff to assist you, To save time, "
                "please write the full reason for opening the ticket."
            ),
            color=WAIT_COLOR,
        )
        wait_embed.set_image(url=WAIT_IMAGE_URL)

        reason_embed = make_embed(
            title="Ticket System - Reason",
            description=str(self.reason),
            color=WAIT_COLOR,
        )

        await ticket_channel.send(content=top_mentions, allowed_mentions=discord.AllowedMentions(users=True, roles=True))
        await ticket_channel.send(embed=wait_embed)
        await ticket_channel.send(embed=reason_embed, view=TicketActionView())

        # success response
        success_embed = make_embed(
            title="Ticket Created",
            description=f"Your ticket has been created successfully in {ticket_channel.mention}.",
            color=SUCCESS_COLOR,
        )
        success_embed.set_image(url=SUCCESS_IMAGE_URL)
        view = GoToTicketView(ticket_channel)
        await interaction.response.send_message(embed=success_embed, view=view, ephemeral=True)


class TicketTypeSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label="Support Ticket",
                description="Open a ticket for support.",
                value="support",
            ),
            discord.SelectOption(
                label="Girl Ticket",
                description="Open a support ticket for girls only.",
                value="girl",
            ),
            discord.SelectOption(
                label="Administrator Ticket",
                description="Open a ticket to speak to an administrator.",
                value="administrator",
            ),
        ]
        super().__init__(
            placeholder="Please select a type to open a ticket.",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="ticket_type_select",
        )

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(TicketReasonModal(self.values[0]))


class TicketTypeView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(TicketTypeSelect())


class GoToTicketView(discord.ui.View):
    def __init__(self, channel: discord.TextChannel):
        super().__init__(timeout=300)
        self.add_item(discord.ui.Button(label="Go to Ticket", url=channel.jump_url))


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Open Ticket", style=discord.ButtonStyle.success, custom_id="panel_open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = make_embed(
            title="Ticket System",
            description=(
                "Welcome to the ticket system, here you can open a ticket and get help from the staff team.\n"
                "*Please read the rules before opening a ticket.*"
            ),
            color=EMBED_COLOR,
        )
        embed.set_image(url=RULES_IMAGE_URL)
        await interaction.response.send_message(embed=embed, view=TicketTypeView(), ephemeral=True)

    @discord.ui.button(label="Some Information", style=discord.ButtonStyle.secondary, custom_id="panel_some_information")
    async def some_information(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = make_embed(title="Information", color=EMBED_COLOR)
        embed.set_image(url=INFO_IMAGE_URL)
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================
# EVENTS
# ============================================================
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} ({bot.user.id})")


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    # counters
    support_member = isinstance(message.author, discord.Member) and user_has_any_role(
        message.author,
        {SUPPORT_ROLE_ID, GIRL_SUPPORT_ROLE_ID},
    )
    increment_message_count(message.guild.id, message.author.id, support=support_member)

    # auto reactions + thread
    if message.channel.id in AUTO_THREAD_CHANNEL_IDS:
        for emoji_id in AUTO_REACTION_EMOJIS:
            emoji = bot.get_emoji(emoji_id)
            if emoji:
                try:
                    await message.add_reaction(emoji)
                except Exception:
                    pass
        try:
            existing_thread = None
            try:
                existing_thread = message.thread
            except Exception:
                existing_thread = None
            if existing_thread is None:
                await message.create_thread(name=f"Thread - {message.author.display_name}")
        except Exception:
            pass


# ============================================================
# CHECKS
# ============================================================
def support_check():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return False
        if support_command_allowed(interaction.user):
            return True
        await send_permission_error(interaction)
        return False
    return app_commands.check(predicate)


def admin_reset_check():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return False
        if best_reset_allowed(interaction.user):
            return True
        await send_permission_error(interaction)
        return False
    return app_commands.check(predicate)


# ============================================================
# SLASH COMMANDS
# ============================================================
@bot.tree.command(name="send_ticket_panel", description="Send the ticket panel.")
@support_check()
async def send_ticket_panel(interaction: discord.Interaction):
    embed = make_embed(
        title="Ticket System",
        description="Welcome to the ticket system, here you can open a ticket and get help from the staff team.",
        color=EMBED_COLOR,
    )
    embed.set_image(url=PANEL_IMAGE_URL)
    await interaction.channel.send(embed=embed, view=TicketPanelView())
    await send_simple_success(interaction, "Done", "The ticket panel has been sent.")


@bot.tree.command(name="best", description="Show the best member by messages.")
async def best(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
    result = top_member(interaction.guild.id, support=False)
    if not result:
        return await interaction.response.send_message(embed=make_embed("Best Member", "No data found yet."), ephemeral=True)
    user_id, count = result
    member = interaction.guild.get_member(user_id)
    embed = make_embed(
        title="Best Member",
        description=f"🥇 **Member:** {member.mention if member else f'<@{user_id}>'}\n**Messages:** {count}",
        color=EMBED_COLOR,
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="bestsupport", description="Show the best support member by messages.")
async def bestsupport(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
    result = top_member(interaction.guild.id, support=True)
    if not result:
        return await interaction.response.send_message(embed=make_embed("Best Support", "No data found yet."), ephemeral=True)
    user_id, count = result
    member = interaction.guild.get_member(user_id)
    embed = make_embed(
        title="Best Support",
        description=f"🥇 **Member:** {member.mention if member else f'<@{user_id}>'}\n**Messages:** {count}",
        color=EMBED_COLOR,
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="bestsformat", description="Reset best member stats.")
@admin_reset_check()
async def bestsformat(interaction: discord.Interaction):
    reset_counts(interaction.guild.id, support=False)
    await interaction.response.send_message(embed=make_embed("Best Reset", "Best member statistics have been reset.", color=EMBED_COLOR), ephemeral=True)


@bot.tree.command(name="formatbestsupport", description="Reset best support stats.")
@admin_reset_check()
async def formatbestsupport(interaction: discord.Interaction):
    reset_counts(interaction.guild.id, support=True)
    await interaction.response.send_message(embed=make_embed("Best Support Reset", "Best support statistics have been reset.", color=EMBED_COLOR), ephemeral=True)


@bot.tree.command(name="kick", description="Kick a member.")
@support_check()
@app_commands.describe(member="Member to kick", reason="Reason")
async def kick(interaction: discord.Interaction, member: discord.Member, reason: Optional[str] = "No reason provided"):
    if member.top_role >= interaction.user.top_role and interaction.guild.owner_id != interaction.user.id:
        return await interaction.response.send_message("You cannot kick this member.", ephemeral=True)
    try:
        await member.kick(reason=f"{interaction.user}: {reason}")
        await interaction.response.send_message(embed=make_embed("Kick", f"{member.mention} has been kicked.\n**Reason:** {reason}"))
    except Exception as e:
        await interaction.response.send_message(f"Failed to kick member: {e}", ephemeral=True)


@bot.tree.command(name="ban", description="Ban a member.")
@support_check()
@app_commands.describe(member="Member to ban", reason="Reason")
async def ban(interaction: discord.Interaction, member: discord.Member, reason: Optional[str] = "No reason provided"):
    if member.top_role >= interaction.user.top_role and interaction.guild.owner_id != interaction.user.id:
        return await interaction.response.send_message("You cannot ban this member.", ephemeral=True)
    try:
        await member.ban(reason=f"{interaction.user}: {reason}")
        await interaction.response.send_message(embed=make_embed("Ban", f"{member.mention} has been banned.\n**Reason:** {reason}"))
    except Exception as e:
        await interaction.response.send_message(f"Failed to ban member: {e}", ephemeral=True)


@bot.tree.command(name="timeout", description="Timeout a member.")
@support_check()
@app_commands.describe(member="Member to timeout", duration="Like 10m, 1h, 1d", reason="Reason")
async def timeout_cmd(interaction: discord.Interaction, member: discord.Member, duration: str, reason: Optional[str] = "No reason provided"):
    td = parse_duration(duration)
    if td is None:
        return await interaction.response.send_message("Invalid duration. Use examples like 10m, 1h, 1d.", ephemeral=True)
    try:
        await member.timeout(td, reason=f"{interaction.user}: {reason}")
        await interaction.response.send_message(embed=make_embed("Timeout", f"{member.mention} has been timed out for **{duration}**.\n**Reason:** {reason}"))
    except Exception as e:
        await interaction.response.send_message(f"Failed to timeout member: {e}", ephemeral=True)


@bot.tree.command(name="untimeout", description="Remove timeout from a member.")
@support_check()
@app_commands.describe(member="Member to remove timeout from", reason="Reason")
async def untimeout(interaction: discord.Interaction, member: discord.Member, reason: Optional[str] = "No reason provided"):
    try:
        await member.timeout(None, reason=f"{interaction.user}: {reason}")
        await interaction.response.send_message(embed=make_embed("Untimeout", f"Timeout removed from {member.mention}.\n**Reason:** {reason}"))
    except Exception as e:
        await interaction.response.send_message(f"Failed to remove timeout: {e}", ephemeral=True)


@bot.tree.command(name="clear", description="Delete a number of messages.")
@support_check()
@app_commands.describe(amount="Number of messages to delete")
async def clear(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
    if not isinstance(interaction.channel, discord.TextChannel):
        return await interaction.response.send_message("This command must be used in a text channel.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(embed=make_embed("Clear", f"Deleted **{len(deleted)}** messages."), ephemeral=True)


@bot.tree.command(name="lock", description="Lock the current channel.")
@support_check()
async def lock(interaction: discord.Interaction):
    if not isinstance(interaction.channel, discord.TextChannel):
        return await interaction.response.send_message("This command must be used in a text channel.", ephemeral=True)
    overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
    overwrite.send_messages = False
    await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
    await interaction.response.send_message(embed=make_embed("Lock", "This channel has been locked."))


@bot.tree.command(name="unlock", description="Unlock the current channel.")
@support_check()
async def unlock(interaction: discord.Interaction):
    if not isinstance(interaction.channel, discord.TextChannel):
        return await interaction.response.send_message("This command must be used in a text channel.", ephemeral=True)
    overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
    overwrite.send_messages = None
    await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
    await interaction.response.send_message(embed=make_embed("Unlock", "This channel has been unlocked."))


@bot.tree.command(name="warn", description="Warn a member.")
@support_check()
@app_commands.describe(member="Member to warn", reason="Reason for warning")
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str):
    count = add_warning(interaction.guild.id, member.id)
    try:
        dm_embed = make_embed(
            title="Warning",
            description=f"You have received **1 warning**.\n\n**Reason:** {reason}",
            color=EMBED_COLOR,
        )
        await member.send(embed=dm_embed)
    except Exception:
        pass
    await interaction.response.send_message(
        embed=make_embed("Warn", f"{member.mention} has been warned.\n**Total warnings:** {count}\n**Reason:** {reason}"),
        ephemeral=False,
    )


@bot.tree.command(name="unwarn", description="Remove one warning from a member.")
@support_check()
@app_commands.describe(member="Member to remove a warning from")
async def unwarn(interaction: discord.Interaction, member: discord.Member):
    count = remove_warning(interaction.guild.id, member.id)
    await interaction.response.send_message(embed=make_embed("Unwarn", f"One warning removed from {member.mention}.\n**Remaining warnings:** {count}"))


# ============================================================
# SYNC / STARTUP
# ============================================================
@bot.event
async def setup_hook():
    bot.add_view(TicketPanelView())
    bot.add_view(TicketActionView())
    bot.add_view(FeedbackView())

    if GUILD_ID:
        guild = discord.Object(id=GUILD_ID)
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        print(f"Synced commands to guild {GUILD_ID}")
    else:
        await bot.tree.sync()
        print("Synced global commands")


if __name__ == "__main__":
    if TOKEN == "PUT_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("Please set your bot token in DISCORD_TOKEN env var or replace TOKEN.")
    bot.run(TOKEN)
