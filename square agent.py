import discord
from discord.ext import commands, tasks
from discord import app_commands
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime, timedelta
import os, json, logging, asyncio
import smtplib
from email.message import EmailMessage

# ---------------- CONFIG ---------------- #
CONFIG_FILE = "tournaments_config.json"
MASTER_SHEET_NAME = "Tournaments_All"
BANNED_FILE = "banned_users.json"
ADMINS_FILE = "admins.json"


DISCORD_TOKEN = "MTM4MjQ1OTI4ODU5Njc3NTA1Mg.G3JqCD.m6A1CqURHmNoEeKI2LDhyGo4EIRVHp6LSa945I"
ADMIN_EMAIL = "kulkarnishashvat0@gmail.com"
EMAIL_ADDRESS ="squareeagent@gmail.com"
EMAIL_PASSWORD ="hjtj irsm kucd vocq"
SERVICE_ACCOUNT_FILE = "service_account.json" 
# ---------------- LOGGING ---------------- #
logging.basicConfig(level=logging.INFO)

# ---------------- GOOGLE SHEETS ---------------- #
scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
creds = ServiceAccountCredentials.from_json_keyfile_name(SERVICE_ACCOUNT_FILE, scope)
client = gspread.authorize(creds)

try:
    master_sheet = client.open(MASTER_SHEET_NAME)
except gspread.SpreadsheetNotFound:
    master_sheet = client.create(MASTER_SHEET_NAME)
    master_sheet.share(creds.service_account_email, perm_type="user", role="writer")

# ---------------- STORAGE ---------------- #
for file, default in [(CONFIG_FILE, {}), (BANNED_FILE, []), (ADMINS_FILE, [])]:
    if not os.path.exists(file):
        with open(file, "w") as f:
            json.dump(default, f)

def load_config(): return json.load(open(CONFIG_FILE))
def save_config(data): json.dump(data, open(CONFIG_FILE, "w"), indent=4)
def load_banned(): return json.load(open(BANNED_FILE))
def save_banned(data): json.dump(data, open(BANNED_FILE, "w"), indent=4)
def load_admins(): return json.load(open(ADMINS_FILE))
def save_admins(data): json.dump(data, open(ADMINS_FILE, "w"), indent=4)
def is_admin(user_id: int): return user_id in load_admins()

# ---------------- EMAIL ---------------- #
def send_email(subject, body, to):
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = EMAIL_ADDRESS
        msg["To"] = to
        msg.set_content(body)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
            smtp.send_message(msg)
        logging.info(f"📧 Email sent to {to}")
    except Exception as e:
        logging.error(f"❌ Email Error: {repr(e)}", exc_info=True)

# ---------------- SHEET HELPERS ---------------- #
def ensure_columns(ws):
    header = ws.row_values(1)
    required = ["Wins", "Losses"]
    for col in required:
        if col not in header:
            if len(header) >= ws.col_count:
                ws.add_cols(2)
            ws.update_cell(1, len(header) + 1, col)
            header.append(col)

def ensure_capacity(ws, needed_rows=100):
    if len(ws.get_all_values()) + needed_rows > ws.row_count:
        ws.add_rows(needed_rows)

# ---------------- DISCORD BOT ---------------- #
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)
reminders = []

# ---------------- ADMIN CHECK ---------------- #
def admin_only():
    async def predicate(interaction: discord.Interaction):
        if is_admin(interaction.user.id):
            return True
        await interaction.response.send_message("🚫 You are not a Square Agent Admin.", ephemeral=True)
        return False
    return app_commands.check(predicate)

# ---------------- REMINDER ---------------- #
@bot.tree.command(name="remind", description="Set a reminder in minutes")
async def remind(interaction: discord.Interaction, message: str, minutes: int):
    await interaction.response.defer(ephemeral=True)
    remind_time = datetime.utcnow() + timedelta(minutes=minutes)
    reminders.append((interaction.channel.id, message, remind_time))
    await interaction.followup.send(f"⏰ Reminder set for {minutes} minutes from now.", ephemeral=True)

@tasks.loop(seconds=30)
async def reminder_loop():
    now = datetime.utcnow()
    for r in reminders[:]:
        channel_id, msg, remind_time = r
        if now >= remind_time:
            channel = bot.get_channel(channel_id)
            if channel:
                await channel.send(f"⏰ Reminder: {msg}")
            reminders.remove(r)

# ---------------- BOT READY ---------------- #
@bot.event
async def on_ready():
    try:
        synced = await bot.tree.sync()
        print(f"✅ Synced {len(synced)} commands with Discord")
    except Exception as e:
        logging.error(f"❌ Sync Error: {repr(e)}", exc_info=True)
    print(f"✅ Logged in as {bot.user}")
    reminder_loop.start()

# ---------------- TOURNAMENT ---------------- #
@bot.tree.command(name="new_tournament", description="Create a new tournament")
@admin_only()
async def new_tournament(interaction: discord.Interaction, name: str, max_teams: int = 300, teams_per_group: int = 20):
    await interaction.response.defer(ephemeral=True)
    try:
        config = load_config()
        guild_id = str(interaction.guild_id)

        # check if sheet exists
        try:
            master_sheet.worksheet(name)
            await interaction.followup.send(f"⚠️ Tournament **{name}** already exists.", ephemeral=True)
            return
        except gspread.WorksheetNotFound:
            ws = master_sheet.add_worksheet(title=name, rows="1000", cols="12")
            ws.update([[
                "Timestamp","Team","Captain","Email","P1","P2","P3","P4",
                "Status","Group","Wins","Losses"
            ]])

        # ✅ safe channel creation with delays
        category = await interaction.guild.create_category(f"🎮 {name}")
        await asyncio.sleep(1)

        announce_channel = await interaction.guild.create_text_channel("📢-announcements", category=category)
        await asyncio.sleep(1)

        reg_channel = await interaction.guild.create_text_channel("📝-registrations", category=category)
        await asyncio.sleep(1)

        results_channel = await interaction.guild.create_text_channel("🏆-results", category=category)
        await asyncio.sleep(1)

        help_channel = await interaction.guild.create_text_channel("❓-help-desk", category=category)

        if guild_id not in config: 
            config[guild_id] = {}
        config[guild_id][name] = {
            "announce_channel": announce_channel.id,
            "results_channel": results_channel.id,
            "helpdesk_channel": help_channel.id,
            "max_teams": max_teams,
            "teams_per_group": teams_per_group
        }
        save_config(config)

        await interaction.followup.send(f"✅ Tournament **{name}** created successfully!", ephemeral=True)

    except Exception as e:
        logging.error(f"❌ Tournament Error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Failed to create tournament.", ephemeral=True)

@bot.tree.command(name="register", description="Register a team for a tournament")
async def register(interaction: discord.Interaction, tournament: str, team: str, captain: str, captain_email: str,
                   p1: str, p2: str, p3: str, p4: str):
    await interaction.response.defer(ephemeral=True)
    guild_id = str(interaction.guild_id)
    config = load_config()
    banned = load_banned()
    if interaction.user.id in banned:
        await interaction.followup.send("🚫 You are banned from tournaments.", ephemeral=True)
        return
    if guild_id not in config or tournament not in config[guild_id]:
        await interaction.followup.send("❌ Tournament not found.", ephemeral=True)
        return
    try:
        ws = master_sheet.worksheet(tournament)
        ensure_columns(ws)
        ensure_capacity(ws)
        records = ws.get_all_records()
        t_data = config[guild_id][tournament]
        if len(records) >= t_data["max_teams"]:
            await interaction.followup.send("❌ Tournament slots are full!", ephemeral=True)
            return
        group_number = (len(records)//t_data["teams_per_group"]) + 1
        group_name = f"Group {group_number}"
        ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        ws.append_row([
            str(ts), str(team), str(captain), str(captain_email),
            str(p1), str(p2), str(p3), str(p4),
            "Confirmed", str(group_name), 0, 0
        ])
        announce_channel = bot.get_channel(t_data["announce_channel"])
        if announce_channel:
            await announce_channel.send(
                f"🏆 **New Team Registered in {tournament}**\n"
                f"Team: **{team}** | Captain: {captain} | Group: **{group_name}**"
            )
        subject = f"Tournament Registration Confirmed: {team}"
        body = (
            f"🎮 Tournament: {tournament}\n"
            f"Team: {team}\n"
            f"Captain: {captain}\n"
            f"Players: {p1}, {p2}, {p3}, {p4}\n"
            f"Group: {group_name}\n"
            f"✅ Status: Confirmed"
        )
        send_email(subject, body, captain_email)
        send_email(subject, body, ADMIN_EMAIL)
        await interaction.followup.send(
            f"✅ Team **{team}** registered under **{group_name}**. Email sent to {captain_email}", ephemeral=True
        )
    except Exception as e:
        logging.error(f"❌ Registration Error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Registration failed.", ephemeral=True)

# ---------------- COMMUNITY COMMANDS ---------------- #
@bot.tree.command(name="announce", description="Send an announcement to a tournament's channel")
async def announce(interaction: discord.Interaction, tournament: str, message: str):
    await interaction.response.defer(ephemeral=True)
    config = load_config()
    guild_id = str(interaction.guild_id)
    if guild_id not in config or tournament not in config[guild_id]:
        await interaction.followup.send("❌ Tournament not found.", ephemeral=True)
        return
    channel = bot.get_channel(config[guild_id][tournament]["announce_channel"])
    if channel:
        await channel.send(f"📢 **Announcement for {tournament}:**\n{message}")
        await interaction.followup.send("✅ Announcement sent.", ephemeral=True)

@bot.tree.command(name="poll", description="Create a quick poll")
async def poll(interaction: discord.Interaction, question: str, option1: str, option2: str):
    await interaction.response.defer()
    msg = await interaction.followup.send(f"📊 **{question}**\n1️⃣ {option1}\n2️⃣ {option2}")
    sent_msg = await interaction.original_response()
    await sent_msg.add_reaction("1️⃣")
    await sent_msg.add_reaction("2️⃣")

@bot.tree.command(name="survey", description="Collect feedback and save to Google Sheets")
async def survey(interaction: discord.Interaction, tournament: str, feedback: str):
    await interaction.response.defer(ephemeral=True)
    try:
        ws = master_sheet.worksheet(tournament)
        ws.append_row([datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "Feedback", interaction.user.name, feedback])
        await interaction.followup.send("✅ Feedback recorded. Thanks!", ephemeral=True)
    except Exception as e:
        logging.error(f"Survey error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Failed to record feedback.", ephemeral=True)

# ---------------- BAN / UNBAN ---------------- #
@bot.tree.command(name="ban", description="Ban a user from the server (Discord ban)")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
    await interaction.response.defer(ephemeral=True)
    try:
        await member.ban(reason=reason)
        await interaction.followup.send(f"✅ {member} has been banned. Reason: {reason}", ephemeral=True)
    except Exception as e:
        logging.error(f"Ban error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Failed to ban user.", ephemeral=True)

@bot.tree.command(name="unban", description="Unban a user from the server")
@app_commands.checks.has_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user: str):
    await interaction.response.defer(ephemeral=True)
    try:
        banned_users = await interaction.guild.bans()
        name, discriminator = user.split("#")
        for ban_entry in banned_users:
            if (ban_entry.user.name, ban_entry.user.discriminator) == (name, discriminator):
                await interaction.guild.unban(ban_entry.user)
                await interaction.followup.send(f"✅ {user} has been unbanned.", ephemeral=True)
                return
        await interaction.followup.send(f"⚠️ User {user} not found in ban list.", ephemeral=True)
    except Exception as e:
        logging.error(f"Unban error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Failed to unban user.", ephemeral=True)

@bot.tree.command(name="ban_player", description="Ban a player from tournaments (Square Agent only)")
@admin_only()
async def ban_player(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.defer(ephemeral=True)
    banned = load_banned()
    if member.id not in banned:
        banned.append(member.id)
        save_banned(banned)
        await interaction.followup.send(f"🚫 {member.mention} is banned from tournaments.", ephemeral=True)
    else:
        await interaction.followup.send(f"{member.mention} is already banned.", ephemeral=True)

@bot.tree.command(name="unban_player", description="Unban a player from tournaments")
@admin_only()
async def unban_player(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.defer(ephemeral=True)
    banned = load_banned()
    if member.id in banned:
        banned.remove(member.id)
        save_banned(banned)
        await interaction.followup.send(f"✅ {member.mention} is unbanned from tournaments.", ephemeral=True)
    else:
        await interaction.followup.send(f"{member.mention} is not banned.", ephemeral=True)

# ---------------- ADMIN COMMANDS ---------------- #
@bot.tree.command(name="add_admin", description="Grant Square Agent admin role")
@app_commands.checks.has_permissions(administrator=True)
async def add_admin(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.defer(ephemeral=True)
    admins = load_admins()
    if member.id not in admins:
        admins.append(member.id)
        save_admins(admins)
        await interaction.followup.send(f"✅ {member.mention} is now a Square Agent Admin.", ephemeral=True)
    else:
        await interaction.followup.send(f"{member.mention} is already an admin.", ephemeral=True)

@bot.tree.command(name="remove_admin", description="Remove Square Agent admin role")
@app_commands.checks.has_permissions(administrator=True)
async def remove_admin(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.defer(ephemeral=True)
    admins = load_admins()
    if member.id in admins:
        admins.remove(member.id)
        save_admins(admins)
        await interaction.followup.send(f"🚫 {member.mention} is no longer an admin.", ephemeral=True)
    else:
        await interaction.followup.send(f"{member.mention} is not an admin.", ephemeral=True)

@bot.tree.command(name="list_admins", description="List all Square Agent admins")
async def list_admins(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    admins = load_admins()
    if not admins:
        await interaction.followup.send("⚠️ No Square Agent admins yet.", ephemeral=True)
    else:
        names = []
        for admin_id in admins:
            member = interaction.guild.get_member(admin_id)
            if member:
                names.append(member.mention)
        await interaction.followup.send("👑 **Square Agent Admins:**\n" + "\n".join(names), ephemeral=True)

# ---------------- HELP ---------------- #
@bot.tree.command(name="help", description="Show help menu for Square Agent")
async def help_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    help_text = (
        "📖 **Square Agent Commands**\n\n"
        "🎮 Tournament:\n"
        "  • `/new_tournament` – Create tournament\n"
        "  • `/register` – Register team\n"
        "  • `/profile` – Show player stats\n"
        "  • `/leaderboard` – Show groups\n\n"
        "📢 Community:\n"
        "  • `/announce` – Tournament announcement\n"
        "  • `/poll` – Create poll\n"
        "  • `/remind` – Set reminder\n"
        "  • `/survey` – Submit feedback\n\n"
        "⚒️ Admin:\n"
        "  • `/ban_player` – Tournament ban\n"
        "  • `/unban_player` – Remove ban\n"
        "  • `/add_admin` – Grant admin\n"
        "  • `/list_admins` – Show admins\n\n"
        "❓ Support:\n"
        "  • `/contact` – Contact admin"
    )
    await interaction.followup.send(help_text, ephemeral=True)

# ---------------- CONTACT ---------------- #
@bot.tree.command(name="contact", description="Contact the admin")
async def contact(interaction: discord.Interaction, message: str):
    await interaction.response.defer(ephemeral=True)
    try:
        subject = f"Contact from {interaction.user}"
        body = f"User: {interaction.user}\nMessage:\n{message}"
        send_email(subject, body, ADMIN_EMAIL)
        await interaction.followup.send("✅ Your message has been sent to the admin!", ephemeral=True)
    except Exception as e:
        logging.error(f"❌ Contact Error: {repr(e)}", exc_info=True)
        await interaction.followup.send("❌ Failed to send message.", ephemeral=True)

# ---------------- RUN ---------------- #
bot.run(DISCORD_TOKEN)

