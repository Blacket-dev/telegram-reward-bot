from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from sqlalchemy import create_engine, Column, Integer, String, Float, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker
from datetime import datetime

# ========== CONFIGURATION ==========
import os

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS_STR = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(x.strip()) for x in ADMIN_IDS_STR.split(",") if x.strip()]         # Replace with your Telegram user ID
REFERRAL_BONUS = 10
MIN_WITHDRAWAL = 100
# ===================================

# ========== DATABASE SETUP ==========
Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    telegram_id = Column(Integer, unique=True)
    username = Column(String)
    balance = Column(Float, default=0)
    referrer_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class Channel(Base):
    __tablename__ = 'channels'
    id = Column(Integer, primary_key=True)
    channel_username = Column(String)
    name = Column(String)
    reward = Column(Float)

class Task(Base):
    __tablename__ = 'tasks'
    id = Column(Integer, primary_key=True)
    channel_id = Column(Integer, ForeignKey('channels.id'))
    reward = Column(Float)
    is_active = Column(Boolean, default=True)

class UserTask(Base):
    __tablename__ = 'user_tasks'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    task_id = Column(Integer, ForeignKey('tasks.id'))
    status = Column(String)
    completed_at = Column(DateTime, default=datetime.utcnow)

class Withdrawal(Base):
    __tablename__ = 'withdrawals'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    amount = Column(Float)
    status = Column(String)
    requested_at = Column(DateTime, default=datetime.utcnow)

engine = create_engine('sqlite:///bot.db')
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine)
# ===================================

# ========== HELPER FUNCTIONS ==========

def main_menu_keyboard():
    keyboard = [
        [InlineKeyboardButton("📋 Tasks", callback_data="menu_tasks"),
         InlineKeyboardButton("💰 Balance", callback_data="menu_balance")],
        [InlineKeyboardButton("🔗 Referral", callback_data="menu_referral"),
         InlineKeyboardButton("💸 Withdraw", callback_data="menu_withdraw")],
        [InlineKeyboardButton("❓ Help", callback_data="menu_help")]
    ]
    return InlineKeyboardMarkup(keyboard)

# ========== BOT COMMANDS ==========

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    session = SessionLocal()
    db_user = session.query(User).filter_by(telegram_id=user.id).first()

    if not db_user:
        referrer_id = None
        if context.args and context.args[0].startswith('ref'):
            referrer_code = context.args[0][3:]
            referrer = session.query(User).filter_by(id=int(referrer_code)).first()
            if referrer:
                referrer_id = referrer.id

        db_user = User(telegram_id=user.id, username=user.username, referrer_id=referrer_id)
        session.add(db_user)
        session.commit()

        if referrer_id:
            referrer.balance += REFERRAL_BONUS
            session.commit()
            try:
                await context.bot.send_message(
                    chat_id=referrer.telegram_id,
                    text=f"🎉 New user joined via your link! You earned {REFERRAL_BONUS} coins."
                )
            except:
                pass

    await update.message.reply_text(
        f"👋 Welcome, {user.first_name}!\n"
        f"💰 Balance: {db_user.balance} coins\n"
        f"Use the menu below or /help for commands.",
        reply_markup=main_menu_keyboard()
    )


async def tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session = SessionLocal()
    active_tasks = session.query(Task).filter_by(is_active=True).all()
    if not active_tasks:
        await update.effective_message.reply_text("No tasks available right now.")
        return

    keyboard = []
    for task in active_tasks:
        channel = session.query(Channel).get(task.channel_id)
        keyboard.append([InlineKeyboardButton(
            f"Join {channel.name} (+{task.reward} coins)",
            callback_data=f"join_{task.id}"
        )])

    await update.effective_message.reply_text("📋 Available tasks:", reply_markup=InlineKeyboardMarkup(keyboard))


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data.startswith('join_'):
        task_id = int(data.split('_')[1])
        session = SessionLocal()
        task = session.query(Task).get(task_id)
        channel = session.query(Channel).get(task.channel_id)

        keyboard = [[InlineKeyboardButton("✅ Verify", callback_data=f"verify_{task_id}")]]
        await query.edit_message_text(
            f"📢 Join this channel:\n{channel.channel_username}\n\n"
            f"After joining, press Verify to get your reward.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    elif data.startswith('verify_'):
        task_id = int(data.split('_')[1])
        user = update.effective_user
        session = SessionLocal()
        task = session.query(Task).get(task_id)
        channel = session.query(Channel).get(task.channel_id)

        try:
            member = await context.bot.get_chat_member(chat_id=channel.channel_username, user_id=user.id)
            if member.status in ['member', 'administrator', 'creator']:
                db_user = session.query(User).filter_by(telegram_id=user.id).first()
                if not db_user:
                    await query.edit_message_text("❌ Please /start first.")
                    return

                existing = session.query(UserTask).filter_by(user_id=db_user.id, task_id=task_id).first()
                if existing:
                    await query.edit_message_text("✅ You already completed this task and received your reward.")
                else:
                    db_user.balance += task.reward
                    session.add(UserTask(user_id=db_user.id, task_id=task_id, status='completed'))
                    session.commit()
                    await query.edit_message_text(
                        f"✅ Task completed! You earned {task.reward} coins.\n"
                        f"💰 Your balance: {db_user.balance} coins"
                    )
            else:
                await query.edit_message_text("❌ You haven't joined the channel yet. Join first, then press Verify again.")
        except Exception as e:
            await query.edit_message_text("⚠️ Error verifying. Make sure the bot is an admin in that channel.")

    # Menu callbacks
    elif data == "menu_tasks":
        await tasks(update, context)
    elif data == "menu_balance":
        await balance(update, context)
    elif data == "menu_referral":
        await referral(update, context)
    elif data == "menu_withdraw":
        await withdraw(update, context)
    elif data == "menu_help":
        await help_command(update, context)


async def referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    session = SessionLocal()
    db_user = session.query(User).filter_by(telegram_id=user.id).first()
    if not db_user:
        await update.effective_message.reply_text("Please /start first.")
        return

    bot_username = context.bot.username
    link = f"https://t.me/{bot_username}?start=ref{db_user.id}"
    await update.effective_message.reply_text(
        f"🔗 Your referral link:\n{link}\n\n"
        f"Share it with friends. You earn {REFERRAL_BONUS} coins for each new user who joins via your link."
    )


async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    session = SessionLocal()
    db_user = session.query(User).filter_by(telegram_id=user.id).first()
    if db_user:
        await update.effective_message.reply_text(f"💰 Your balance: {db_user.balance} coins.")
    else:
        await update.effective_message.reply_text("Please /start first.")


async def withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    session = SessionLocal()
    db_user = session.query(User).filter_by(telegram_id=user.id).first()
    if not db_user:
        await update.effective_message.reply_text("Please /start first.")
        return

    if db_user.balance < MIN_WITHDRAWAL:
        await update.effective_message.reply_text(f"❌ Minimum withdrawal is {MIN_WITHDRAWAL} coins.")
        return

    withdrawal = Withdrawal(user_id=db_user.id, amount=db_user.balance, status='pending')
    session.add(withdrawal)
    session.commit()
    await update.effective_message.reply_text("✅ Withdrawal request submitted. Admin will process it soon.")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📌 **Available Commands**\n\n"
        "/start - Register and see menu\n"
        "/tasks - View available tasks\n"
        "/referral - Get your referral link\n"
        "/balance - Check your balance\n"
        "/withdraw - Request withdrawal\n"
        "/menu - Main menu\n"
        "/help - This help message"
    )
    await update.effective_message.reply_text(text)


# ========== ADMIN COMMANDS ==========

async def add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /addchannel @channelusername reward")
        return
    channel_username = context.args[0]
    reward = float(context.args[1])
    session = SessionLocal()
    channel = Channel(channel_username=channel_username, name=channel_username, reward=reward)
    session.add(channel)
    session.commit()
    await update.message.reply_text(f"✅ Channel {channel_username} added with reward {reward} coins.")


async def add_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /addtask channel_id reward")
        return
    channel_id = int(context.args[0])
    reward = float(context.args[1])
    session = SessionLocal()
    task = Task(channel_id=channel_id, reward=reward, is_active=True)
    session.add(task)
    session.commit()
    await update.message.reply_text(f"✅ Task added for channel ID {channel_id} with reward {reward} coins.")


async def list_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    session = SessionLocal()
    channels = session.query(Channel).all()
    if not channels:
        await update.message.reply_text("No channels added yet.")
        return
    text = "📋 Channels:\n"
    for ch in channels:
        text += f"ID: {ch.id} | Username: {ch.channel_username} | Reward: {ch.reward}\n"
    tasks = session.query(Task).all()
    if tasks:
        text += "\n📋 Tasks:\n"
        for t in tasks:
            text += f"Task ID: {t.id} | Channel ID: {t.channel_id} | Reward: {t.reward} | Active: {t.is_active}\n"
    await update.message.reply_text(text)


async def deactivate_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    if len(context.args) < 1:
        await update.message.reply_text("Usage: /deactivatetask task_id")
        return
    task_id = int(context.args[0])
    session = SessionLocal()
    task = session.query(Task).get(task_id)
    if task:
        task.is_active = False
        session.commit()
        await update.message.reply_text(f"✅ Task {task_id} deactivated.")
    else:
        await update.message.reply_text("❌ Task not found.")


async def delete_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    if len(context.args) < 1:
        await update.message.reply_text("Usage: /deletechannel channel_id")
        return
    channel_id = int(context.args[0])
    session = SessionLocal()
    channel = session.query(Channel).get(channel_id)
    if channel:
        tasks = session.query(Task).filter_by(channel_id=channel_id).all()
        for t in tasks:
            session.delete(t)
        session.delete(channel)
        session.commit()
        await update.message.reply_text(f"✅ Channel {channel_id} and its tasks deleted.")
    else:
        await update.message.reply_text("❌ Channel not found.")


async def pending_withdrawals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    session = SessionLocal()
    pending = session.query(Withdrawal).filter_by(status='pending').all()
    if not pending:
        await update.message.reply_text("No pending withdrawals.")
        return
    text = "⏳ Pending Withdrawals:\n\n"
    for w in pending:
        user = session.query(User).get(w.user_id)
        name = user.username or f"User{user.id}"
        text += f"ID: {w.id} | {name} | Amount: {w.amount} coins\n"
    await update.message.reply_text(text)


# ========== MAIN ==========
def main():
    app = Application.builder().token(TOKEN).build()

    # User commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("tasks", tasks))
    app.add_handler(CommandHandler("referral", referral))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CommandHandler("withdraw", withdraw))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("menu", start))  # menu shows same as start

    # Admin commands
    app.add_handler(CommandHandler("addchannel", add_channel))
    app.add_handler(CommandHandler("addtask", add_task))
    app.add_handler(CommandHandler("listchannels", list_channels))
    app.add_handler(CommandHandler("deactivatetask", deactivate_task))
    app.add_handler(CommandHandler("deletechannel", delete_channel))
    app.add_handler(CommandHandler("pending", pending_withdrawals))

    # Callback handler
    app.add_handler(CallbackQueryHandler(button_handler))

    print("Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()