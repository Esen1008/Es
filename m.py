import asyncio
import logging
import math
import os
import re
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ================= 配置区域 =================
TOKEN = "9162034299:AAEcoIitclTYkh2KxoLyntrk6LJKLjLrekE"           # 替换为你的 Bot Token
ADMIN_ID = 8217119221               # 替换为你的 Telegram 数字 ID
DB_FILE = "/data/products.db"      # 必须对应 Railway Volume 的 Mount Path
PAGE_SIZE = 5                      # 每页显示的商品数量
# ===========================================

logging.basicConfig(level=logging.INFO)

def init_db():
    db_dir = os.path.dirname(DB_FILE)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
        
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT,
                    photo_id TEXT,
                    caption TEXT,
                    channel_msg_id INTEGER
                )''')
    # 兼容旧数据库：自动补充 channel_msg_id 列
    try:
        c.execute("ALTER TABLE items ADD COLUMN channel_msg_id INTEGER")
    except sqlite3.OperationalError:
        pass

    c.execute('''CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )''')
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('target_channel', '')")
    conn.commit()
    conn.close()

# --- 动态获取当前数据库最后一条存活的编号 ---
def get_last_active_code() -> str:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT code FROM items ORDER BY id DESC LIMIT 1")
    row = c.fetchone()
    conn.close()
    return row[0] if row else ""

def get_next_code() -> str:
    last_code = get_last_active_code()
    if not last_code:
        return "A001"
    letter = last_code[0].upper()
    num = int(last_code[1:])
    if num < 999:
        return f"{letter}{num + 1:03d}"
    else:
        next_letter = chr(ord(letter) + 1) if letter < 'Z' else 'A'
        return f"{next_letter}001"

def get_setting(key: str) -> str:
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else ""

def set_setting(key: str, value: str):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()

def format_caption(raw_text: str, code: str) -> str:
    numbers = re.findall(r'\d+(?:\.\d+)?', raw_text)
    price = numbers[-1] if numbers else "待定"
    clean_desc = re.sub(r'\s*\d+(?:\.\d+)?\s*$', '', raw_text).strip()
    if not clean_desc:
        clean_desc = "精选好物"
    return f"编号：{code}\n{clean_desc}\n价格：{price}"

def private_menu():
    target = get_setting("target_channel") or "未绑定"
    last_code = get_last_active_code() or "无"
    keyboard = [
        [InlineKeyboardButton(f"📢 主频道: {target} | 当前最新: {last_code}", callback_data="status")],
        [InlineKeyboardButton("📋 查看 / 管理所有商品", callback_data="list_0")],
        [InlineKeyboardButton("📥 导出数据库备份 (.db)", callback_data="export_db")],
        [InlineKeyboardButton("🗑️ 清空所有历史记录", callback_data="confirm_clear")]
    ]
    return InlineKeyboardMarkup(keyboard)

def channel_menu():
    keyboard = [
        [InlineKeyboardButton("✅ 绑定此频道为默认发布频道", callback_data="bind_channel")],
        [InlineKeyboardButton("🔄 同步所有历史记录到此频道", callback_data="sync_history")],
        [InlineKeyboardButton("❌ 关闭此面板", callback_data="close_panel")]
    ]
    return InlineKeyboardMarkup(keyboard)

def build_list_page(page: int):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM items")
    total = c.fetchone()[0]
    
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = max(0, min(page, total_pages - 1))
    offset = page * PAGE_SIZE
    
    c.execute("SELECT id, code, caption FROM items ORDER BY id ASC LIMIT ? OFFSET ?", (PAGE_SIZE, offset))
    rows = c.fetchall()
    conn.close()

    if total == 0:
        kb = [[InlineKeyboardButton("🔙 返回主菜单", callback_data="status")]]
        return "📭 目前数据库里没有任何商品记录。", InlineKeyboardMarkup(kb)

    lines = [f"📦 **已存商品列表** (共 {total} 条 | 第 {page + 1}/{total_pages} 页)\n点击下方对应按钮管理："]
    kb = []
    for item_id, code, caption in rows:
        parts = caption.split('\n')
        desc = parts[1] if len(parts) > 1 else ""
        price_str = parts[2] if len(parts) > 2 else ""
        lines.append(f"• `{code}` | {desc} | {price_str}")
        kb.append([InlineKeyboardButton(f"🔍 管理 {code} ({desc[:8]})", callback_data=f"item_{item_id}_{page}")])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("⬅️ 上一页", callback_data=f"list_{page - 1}"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton("➡️ 下一页", callback_data=f"list_{page + 1}"))
    if nav_row:
        kb.append(nav_row)

    kb.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="status")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID

async def private_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    context.user_data.clear()
    await update.message.reply_text(
        "🤖 **频道自动上架控制台**\n直接发送【图片 + 文案(带价格数字)】即可自动编号并转发到主频道。",
        reply_markup=private_menu(),
        parse_mode="Markdown"
    )

async def channel_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    post = update.channel_post
    if not post or not post.text:
        return
    if post.text.strip().startswith("/start"):
        try:
            await post.delete()
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=post.chat.id,
            text="⚙️ **频道管理面板**（仅管理员可点击）：",
            reply_markup=channel_menu(),
            parse_mode="Markdown"
        )

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private" or not is_admin(update.effective_user.id):
        return

    target_channel = get_setting("target_channel")
    if not target_channel:
        await update.message.reply_text("⚠️ 还没绑定频道！请先把机器人拉进频道设为管理员，并在频道里发送 `/start` 点击绑定。")
        return

    photo_id = update.message.photo[-1].file_id
    raw_caption = update.message.caption or ""

    new_code = get_next_code()
    final_caption = format_caption(raw_caption, new_code)

    try:
        # 发送到目标频道并获取消息对象以记录 message_id
        sent_msg = await context.bot.send_photo(
            chat_id=int(target_channel),
            photo=photo_id,
            caption=final_caption
        )
        
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            "INSERT INTO items (code, photo_id, caption, channel_msg_id) VALUES (?, ?, ?, ?)",
            (new_code, photo_id, final_caption, sent_msg.message_id)
        )
        conn.commit()
        conn.close()

        await update.message.reply_text(
            f"✅ **已发布到主频道！**\n\n{final_caption}",
            reply_markup=private_menu(),
            parse_mode="Markdown"
        )
    except Exception as e:
        await update.message.reply_text(f"❌ 发送失败，请确认机器人是该频道的管理员且拥有【发布消息】权限。\n错误信息: {e}")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private" or not is_admin(update.effective_user.id):
        return

    editing_id = context.user_data.get("editing_price_id")
    if not editing_id:
        return

    new_price = update.message.text.strip()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT code, caption, channel_msg_id FROM items WHERE id = ?", (editing_id,))
    row = c.fetchone()
    
    if row:
        code, old_caption, channel_msg_id = row
        new_caption = re.sub(r'价格：.*', f'价格：{new_price}', old_caption)
        c.execute("UPDATE items SET caption = ? WHERE id = ?", (new_caption, editing_id))
        conn.commit()
        context.user_data.pop("editing_price_id", None)

        # 顺便同步修改主频道里的原帖子文案
        target_channel = get_setting("target_channel")
        sync_note = ""
        if target_channel and channel_msg_id:
            try:
                await context.bot.edit_message_caption(
                    chat_id=int(target_channel),
                    message_id=channel_msg_id,
                    caption=new_caption
                )
                sync_note = "\n✅ 主频道里的原帖子价格也已同步更新！"
            except Exception:
                sync_note = "\n⚠️ 数据库已更新（主频道原帖可能已被手动删除，未同步修改）。"

        await update.message.reply_text(
            f"✅ **{code} 价格已更新！**\n\n新文案预览：\n{new_caption}{sync_note}",
            reply_markup=private_menu(),
            parse_mode="Markdown"
        )
    else:
        context.user_data.pop("editing_price_id", None)
        await update.message.reply_text("⚠️ 未找到该商品记录。", reply_markup=private_menu())
    
    conn.close()

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("⛔ 仅机器人主人可操作", show_alert=True)
        return

    await query.answer()
    data = query.data
    chat_id = query.message.chat.id

    # 1. 绑定频道
    if data == "bind_channel":
        set_setting("target_channel", str(chat_id))
        try:
            await query.message.delete()
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=f"✅ **绑定成功！**\n主频道已设置为：`{chat_id}`\n现在直接发【图片+文案】给我即可自动发布。",
            reply_markup=private_menu(),
            parse_mode="Markdown"
        )

    # 2. 同步历史到新频道
    elif data == "sync_history":
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT photo_id, caption FROM items ORDER BY id ASC")
        rows = c.fetchall()
        conn.close()

        try:
            await query.message.delete()
        except Exception:
            pass

        if not rows:
            await context.bot.send_message(chat_id=ADMIN_ID, text="📭 数据库里还没有任何历史记录，无法同步。")
            return

        status_msg = await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=f"⏳ 开始向新频道同步，共 **{len(rows)}** 条记录。\n每 3 秒发送一条，请勿关闭机器人...",
            parse_mode="Markdown"
        )
        
        success_count = 0
        for photo_id, caption in rows:
            try:
                await context.bot.send_photo(chat_id=chat_id, photo=photo_id, caption=caption)
                success_count += 1
                await asyncio.sleep(3)
            except Exception as e:
                logging.error(f"同步出错: {e}")
                await asyncio.sleep(5)

        await status_msg.edit_text(f"🎉 **新频道同步完成！** 成功补发 {success_count}/{len(rows)} 条历史记录。", parse_mode="Markdown")

    # 3. 关闭频道面板
    elif data == "close_panel":
        try:
            await query.message.delete()
        except Exception:
            pass

    # 4. 导出数据库备份文件
    elif data == "export_db":
        if not os.path.exists(DB_FILE):
            await context.bot.send_message(chat_id=chat_id, text="⚠️ 暂未找到数据库文件。")
            return
        try:
            with open(DB_FILE, "rb") as f:
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=f,
                    filename="products_backup.db",
                    caption=f"📦 **Volume 数据库备份**\n当前路径：`{DB_FILE}`",
                    parse_mode="Markdown"
                )
        except Exception as e:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 导出失败: {e}")

    # 5. 分页查看商品列表
    elif data.startswith("list_"):
        context.user_data.pop("editing_price_id", None)
        page = int(data.split("_")[1])
        text, kb = build_list_page(page)
        if query.message.photo:
            await query.message.delete()
            await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="Markdown")
        else:
            await query.edit_message_text(text=text, reply_markup=kb, parse_mode="Markdown")

    # 6. 查看单个商品详情
    elif data.startswith("item_"):
        _, item_id, page = data.split("_")
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT code, photo_id, caption FROM items WHERE id = ?", (item_id,))
        row = c.fetchone()
        conn.close()

        if not row:
            await query.edit_message_text("⚠️ 该商品已被删除。", reply_markup=private_menu())
            return

        code, photo_id, caption = row
        kb = [
            [InlineKeyboardButton("✏️ 修改此商品价格", callback_data=f"editprice_{item_id}_{page}")],
            [InlineKeyboardButton("🗑️ 删除此条记录（同步删频道帖子）", callback_data=f"delitem_{item_id}_{page}")],
            [InlineKeyboardButton("🔙 返回商品列表", callback_data=f"list_{page}")]
        ]
        await query.message.delete()
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=photo_id,
            caption=f"📌 **商品详情预览**\n\n{caption}",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )

    # 7. 触发修改价格状态
    elif data.startswith("editprice_"):
        _, item_id, page = data.split("_")
        context.user_data["editing_price_id"] = int(item_id)
        kb = [[InlineKeyboardButton("❌ 取消修改", callback_data=f"item_{item_id}_{page}")]]
        await query.message.delete()
        await context.bot.send_message(
            chat_id=chat_id,
            text="✍️ **请输入新的价格数字**（例如直接回复 `68`）：",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )

    # 8. 删除单条商品记录（同步删除主频道对应消息）
    elif data.startswith("delitem_"):
        _, item_id, page = data.split("_")
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT code, channel_msg_id FROM items WHERE id = ?", (item_id,))
        row = c.fetchone()
        
        del_note = ""
        if row:
            code, channel_msg_id = row
            c.execute("DELETE FROM items WHERE id = ?", (item_id,))
            conn.commit()

            # 尝试删除主频道对应的帖子
            target_channel = get_setting("target_channel")
            if target_channel and channel_msg_id:
                try:
                    await context.bot.delete_message(chat_id=int(target_channel), message_id=channel_msg_id)
                    del_note = f"✅ **{code}** 已从数据库和主频道同步删除！"
                except Exception:
                    del_note = f"✅ **{code}** 已从数据库删除（主频道原帖可能已被手动删除）。"
            else:
                del_note = f"✅ **{code}** 已从数据库删除！"
        else:
            del_note = "⚠️ 记录不存在。"
            
        conn.close()

        await query.message.delete()
        text, kb = build_list_page(int(page))
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"{del_note}\n\n{text}",
            reply_markup=kb,
            parse_mode="Markdown"
        )

    # 9. 清空全部确认与执行（可选同步清空主频道）
    elif data == "confirm_clear":
        keyboard = [
            [InlineKeyboardButton("⚠️ 仅清空数据库（保留主频道帖子）", callback_data="do_clear_db")],
            [InlineKeyboardButton("💥 清空数据库 + 删光主频道帖子", callback_data="do_clear_all")],
            [InlineKeyboardButton("🔙 取消", callback_data="status")]
        ]
        await query.edit_message_text("请选择清空方式（编号都将重置为 `A001`）：", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data in ("do_clear_db", "do_clear_all"):
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        
        if data == "do_clear_all":
            target_channel = get_setting("target_channel")
            if target_channel:
                c.execute("SELECT channel_msg_id FROM items WHERE channel_msg_id IS NOT NULL")
                msg_ids = [r[0] for r in c.fetchall()]
                await query.edit_message_text(f"⏳ 正在清理主频道里的 {len(msg_ids)} 条帖子，请稍候...")
                for mid in msg_ids:
                    try:
                        await context.bot.delete_message(chat_id=int(target_channel), message_id=mid)
                        await asyncio.sleep(0.3)
                    except Exception:
                        pass

        c.execute("DELETE FROM items")
        conn.commit()
        conn.close()
        
        msg_text = "🗑️ 数据库记录已全部清空，下一条编号已自动重置为 `A001`。"
        if data == "do_clear_all":
            await context.bot.send_message(chat_id=chat_id, text=msg_text, reply_markup=private_menu(), parse_mode="Markdown")
        else:
            await query.edit_message_text(msg_text, reply_markup=private_menu(), parse_mode="Markdown")

    # 10. 返回主控制台
    elif data == "status":
        context.user_data.pop("editing_price_id", None)
        await query.edit_message_text("🤖 **频道自动上架控制台**", reply_markup=private_menu(), parse_mode="Markdown")

def main():
    init_db()
    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CommandHandler("start", private_start, filters=filters.ChatType.PRIVATE))
    app.add_handler(MessageHandler(filters.ChatType.CHANNEL & filters.TEXT, channel_start))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(button_handler))
    
    print("频道管理机器人（双端同步版）已启动...")
    app.run_polling()

if __name__ == "__main__":
    main()
