import os
import re
import json
import asyncio
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

BOT_TOKEN = "9162034299:AAEcoIitclTYkh2KxoLyntrk6LJKLjLrekE"
ADMIN_ID = 8217119221
ARCHIVE_CHANNEL_ID = -1005784661732
DATA_FILE = "/app/data/channel_sync_data.json"

def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"posts": [], "channels": {}}

def save_data(data: dict):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def format_caption(text: str, new_code: str) -> str:
    text = re.sub(r'编号\s*[:：]\s*JL[a-zA-Z0-9_-]*\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'价格\s*[:：]\s*Rm\s*\d+(?:\.\d+)?', '价钱：Rm5', text, flags=re.IGNORECASE)
    text = re.sub(r'下单dd\s*[:：]\s*@', '客服：@', text, flags=re.IGNORECASE)
    return f"编号：{new_code}\n{text.strip()}"

async def sync_channel(channel_id_str: str, context: ContextTypes.DEFAULT_TYPE) -> int:
    data = load_data()
    total_posts = len(data["posts"])
    current_progress = data["channels"].get(channel_id_str, 0)

    if current_progress >= total_posts:
        return 0

    sent_count = 0
    for post in data["posts"][current_progress:]:
        try:
            await context.bot.send_photo(
                chat_id=int(channel_id_str),
                photo=post["photo_id"],
                caption=post["caption"]
            )
            data["channels"][channel_id_str] = post["num"]
            save_data(data)
            sent_count += 1
            await asyncio.sleep(1.5)
        except Exception as e:
            print(f"同步到频道 {channel_id_str} 失败: {e}")
            break

    return sent_count

async def handle_new_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not message.photo or not message.caption:
        await message.reply_text("❌ 请同时发送【图片 + 文字说明】。")
        return

    data = load_data()
    next_num = len(data["posts"]) + 1
    new_code = f"A{next_num:03d}"
    photo_file_id = message.photo[-1].file_id
    new_caption = format_caption(message.caption, new_code)

    try:
        await context.bot.send_photo(
            chat_id=ARCHIVE_CHANNEL_ID,
            photo=photo_file_id,
            caption=new_caption
        )
    except Exception as e:
        await message.reply_text(f"❌ 发送到总仓库频道失败，请检查 Bot 是否为仓库管理员。\n错误：{e}")
        return

    data["posts"].append({
        "num": next_num,
        "code": new_code,
        "photo_id": photo_file_id,
        "caption": new_caption
    })
    save_data(data)

    channel_ids = list(data["channels"].keys())
    for cid in channel_ids:
        await sync_channel(cid, context)

    await message.reply_text(
        f"✅ 已存入总仓库并同步到 {len(channel_ids)} 个频道！\n"
        f"当前最新编号：{new_code}"
    )

async def cmd_add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not context.args:
        await message.reply_text(
            "💡 **绑定/同步频道用法**（在私聊发送）：\n"
            "1️⃣ 从头开始补发全部：\n`/add -1001234567890`\n"
            "2️⃣ 跳过前 5 条，从第 6 条开始补发：\n`/add -1001234567890 5`",
            parse_mode="Markdown"
        )
        return

    channel_id_str = context.args[0]
    if not channel_id_str.startswith("-100"):
        await message.reply_text("❌ 频道 ID 通常以 `-100` 开头，请检查后重试。")
        return

    data = load_data()
    
    if len(context.args) >= 2 and context.args[1].isdigit():
        data["channels"][channel_id_str] = int(context.args[1])
    elif channel_id_str not in data["channels"]:
        data["channels"][channel_id_str] = 0
        
    save_data(data)

    await message.reply_text(f"⏳ 正在为频道 `{channel_id_str}` 检查并补发缺失内容...", parse_mode="Markdown")
    sent_count = await sync_channel(channel_id_str, context)
    current_num = data["channels"].get(channel_id_str, 0)
    
    await message.reply_text(
        f"✅ 同步完成！本次补发了 **{sent_count}** 条内容。\n"
        f"该频道目前已同步至第 **{current_num}** 条（A{current_num:03d}）。",
        parse_mode="Markdown"
    )

async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    data = load_data()
    total = len(data["posts"])
    lines = [f"📊 **当前系统状态**", f"📦 总仓库已存：第 {total} 条 (A{total:03d})", "", "📢 **各频道同步进度**："]
    
    if not data["channels"]:
        lines.append("暂无绑定的客户频道")
    else:
        for cid, progress in data["channels"].items():
            lines.append(f"• `{cid}` ➔ 已同步到 A{progress:03d}")

    await message.reply_text("\n".join(lines), parse_mode="Markdown")

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO, handle_new_post))
    app.add_handler(CommandHandler("add", cmd_add_channel, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("status", cmd_status, filters=filters.ChatType.PRIVATE))
    print("🤖 机器人已启动...")
    app.run_polling()

if __name__ == "__main__":
    main()

