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
            data = json.load(f)
            data.setdefault("next_num", len(data.get("posts", [])) + 1)
            data.setdefault("posts", [])
            data.setdefault("channels", {})
            data.setdefault("cs", "@默认客服号")
            return data
    return {"next_num": 1, "posts": [], "channels": {}, "cs": "@默认客服号"}

def save_data(data: dict):
    if os.path.dirname(DATA_FILE):
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def remove_emojis(text: str) -> str:
    emoji_pattern = re.compile(
        "["
        "\U0001F600-\U0001F64F"
        "\U0001F300-\U0001F5FF"
        "\U0001F680-\U0001F6FF"
        "\U0001F700-\U0001F77F"
        "\U0001F780-\U0001F7FF"
        "\U0001F800-\U0001F8FF"
        "\U0001F900-\U0001F9FF"
        "\U0001FA00-\U0001FA6F"
        "\U0001FA70-\U0001FAFF"
        "\U00002702-\U000027B0"
        "\U000024C2-\U0001F251"
        "\U0000FE00-\U0000FE0F"
        "\U0000200D"
        "]+",
        flags=re.UNICODE
    )
    return emoji_pattern.sub("", text)

def format_caption(text: str, new_code: str, cs_username: str) -> str:
    text = remove_emojis(text)
    text = re.sub(r'编号\s*[:：].*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'视频时长\s*[:：]', '时长：', text, flags=re.IGNORECASE)
    text = re.sub(r'价格\s*[:：]\s*RM\s*\d+(?:\.\d+)?', '价钱：Rm5', text, flags=re.IGNORECASE)
    text = re.sub(r'下单dd\s*[:：].*', f'客服：{cs_username}', text, flags=re.IGNORECASE)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    cleaned_body = "\n".join(lines)
    return f"编号：{new_code}\n{cleaned_body}"

async def sync_channel(channel_id_str: str, context: ContextTypes.DEFAULT_TYPE) -> int:
    data = load_data()
    current_progress = data["channels"].get(channel_id_str, 0)
    pending_posts = [p for p in data["posts"] if p["num"] > current_progress]

    if not pending_posts:
        return 0

    sent_count = 0
    for post in pending_posts:
        try:
            msg = await context.bot.send_photo(
                chat_id=int(channel_id_str),
                photo=post["photo_id"],
                caption=post["caption"]
            )
            post.setdefault("msg_ids", {})[channel_id_str] = msg.message_id
            data["channels"][channel_id_str] = post["num"]
            save_data(data)
            sent_count += 1
            await asyncio.sleep(1.5)
        except Exception as e:
            print(f"同步频道 {channel_id_str} 失败: {e}")
            break

    return sent_count

async def handle_new_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not message.photo or not message.caption:
        await message.reply_text("请同时发送图片和文字说明。")
        return

    data = load_data()
    current_num = data["next_num"]
    new_code = f"A{current_num:03d}"
    photo_file_id = message.photo[-1].file_id
    cs_username = data.get("cs", "@默认客服号")
    new_caption = format_caption(message.caption, new_code, cs_username)

    try:
        archive_msg = await context.bot.send_photo(
            chat_id=ARCHIVE_CHANNEL_ID,
            photo=photo_file_id,
            caption=new_caption
        )
    except Exception as e:
        await message.reply_text(f"发送到总仓库失败：{e}")
        return

    data["posts"].append({
        "num": current_num,
        "code": new_code,
        "photo_id": photo_file_id,
        "caption": new_caption,
        "archive_msg_id": archive_msg.message_id,
        "msg_ids": {}
    })
    data["next_num"] = current_num + 1
    save_data(data)

    channel_ids = list(data["channels"].keys())
    for cid in channel_ids:
        await sync_channel(cid, context)

    await message.reply_text(
        f"已存入总仓库并同步到 {len(channel_ids)} 个频道\n"
        f"编号：{new_code}\n"
        f"客服：{cs_username}"
    )

async def handle_archive_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    edited = update.edited_channel_post
    if not edited or edited.chat.id != ARCHIVE_CHANNEL_ID:
        return

    raw_text = edited.caption or edited.text or ""
    match = re.search(r'编号\s*[:：]\s*(A\d+)', raw_text, flags=re.IGNORECASE)
    if not match:
        return

    target_code = match.group(1).upper()
    clean_text = remove_emojis(raw_text)
    lines = [line.strip() for line in clean_text.splitlines() if line.strip()]
    final_caption = "\n".join(lines)

    data = load_data()
    for post in data["posts"]:
        if post["code"] == target_code:
            post["caption"] = final_caption
            save_data(data)
            for cid, msg_id in post.get("msg_ids", {}).items():
                try:
                    await context.bot.edit_message_caption(
                        chat_id=int(cid),
                        message_id=msg_id,
                        caption=final_caption
                    )
                    await asyncio.sleep(0.5)
                except Exception as e:
                    print(f"同步编辑到 {cid} 失败: {e}")
            break

async def cmd_delete_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not context.args:
        await message.reply_text("用法：/del A003 或 /del 3")
        return

    arg = context.args[0].upper().lstrip("A")
    if not arg.isdigit():
        await message.reply_text("请输入正确的编号，例如：/del A003")
        return

    target_num = int(arg)
    data = load_data()
    target_post = next((p for p in data["posts"] if p["num"] == target_num), None)

    if not target_post:
        await message.reply_text(f"数据库中未找到编号 A{target_num:03d}")
        return

    if target_post.get("archive_msg_id"):
        try:
            await context.bot.delete_message(
                chat_id=ARCHIVE_CHANNEL_ID,
                message_id=target_post["archive_msg_id"]
            )
        except Exception:
            pass

    for cid, msg_id in target_post.get("msg_ids", {}).items():
        try:
            await context.bot.delete_message(chat_id=int(cid), message_id=msg_id)
            await asyncio.sleep(0.5)
        except Exception:
            pass

    data["posts"] = [p for p in data["posts"] if p["num"] != target_num]
    save_data(data)
    await message.reply_text(f"已从数据库、总仓库及所有频道彻底删除编号 A{target_num:03d}")

async def cmd_set_cs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not context.args:
        data = load_data()
        await message.reply_text(f"当前客服：{data.get('cs')}\n修改用法：/cs @新客服号")
        return

    new_cs = context.args[0]
    if not new_cs.startswith("@"):
        new_cs = "@" + new_cs

    data = load_data()
    data["cs"] = new_cs
    save_data(data)
    await message.reply_text(f"客服已更新为：{new_cs}")

async def cmd_add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    if not context.args:
        await message.reply_text(
            "用法：\n"
            "1. 从头补发：/add -1001234567890\n"
            "2. 跳过前5条补发：/add -1001234567890 5"
        )
        return

    channel_id_str = context.args[0]
    if not channel_id_str.startswith("-100"):
        await message.reply_text("频道 ID 必须以 -100 开头")
        return

    data = load_data()
    if len(context.args) >= 2 and context.args[1].isdigit():
        data["channels"][channel_id_str] = int(context.args[1])
    elif channel_id_str not in data["channels"]:
        data["channels"][channel_id_str] = 0
    save_data(data)

    await message.reply_text(f"正在同步频道 {channel_id_str}...")
    sent_count = await sync_channel(channel_id_str, context)
    current_num = data["channels"].get(channel_id_str, 0)
    await message.reply_text(f"同步完成，补发 {sent_count} 条，当前进度：A{current_num:03d}")

async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or message.from_user.id != ADMIN_ID:
        return

    data = load_data()
    total = len(data["posts"])
    next_num = data.get("next_num", 1)
    lines = [
        "当前系统状态",
        f"当前客服：{data.get('cs')}",
        f"在库有效商品：{total} 条（下一条编号 A{next_num:03d}）",
        "",
        "各频道进度："
    ]
    if not data["channels"]:
        lines.append("暂无绑定频道")
    else:
        for cid, progress in data["channels"].items():
            lines.append(f"- {cid} -> 已同步至 A{progress:03d}")

    await message.reply_text("\n".join(lines))

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO, handle_new_post))
    app.add_handler(MessageHandler(filters.UpdateType.EDITED_CHANNEL_POST, handle_archive_edit))
    app.add_handler(CommandHandler("del", cmd_delete_post, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("cs", cmd_set_cs, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("add", cmd_add_channel, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("status", cmd_status, filters=filters.ChatType.PRIVATE))
    print("机器人已启动...")
    app.run_polling()

if __name__ == "__main__":
    main()
