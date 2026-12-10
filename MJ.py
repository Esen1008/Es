import sqlite3
import logging
import os
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler

class KeepAliveHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive!")

    # 屏蔽访问日志，防止刷屏
    def log_message(self, format, *args):
        pass

def start_web_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), KeepAliveHandler)
    server.serve_forever()

# 在后台线程启动网页服务，不阻塞 Telegram 机器人运行
threading.Thread(target=start_web_server, daemon=True).start()

from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)

BOT_TOKEN = "9026448304:AAFbFbJ_1HN4pJNVK2f7vAfUv2briPAGo4w"
ADMIN_ID = 8217119221

PAYMENT_INFO = {
    "TNG": {
        "image": "https://placeholder.com",
        "text": "🇲🇾 **TNG eWallet 充值**\n\n收款账号：`012-3456789` (Name: XXX)\n请转账后发送**转账截图**给客服核实上分。"
    },
    "USDT": {
        "image": "https://placeholder.com",
        "text": "💵 **USDT (TRC20) 充值**\n\n钱包地址：`TXXXXXXXXXXXXXXXXXXXXXXXXXXXX`\n转账后请发送**交易截图**给客服上分。"
    },
    "ZFB": {
        "image": "https://placeholder.com",
        "text": "🇨🇳 **支付宝 (ZFB) 充值**\n\n请扫描上方二维码付款，付款后发送**账单截图**给客服上分。"
    }
}

TUTORIAL_TEXT = (
    "📖 **使用教程**\n\n"
    "1️⃣ 点击「1. 充值」选择支付方式付款并联系客服上分。\n"
    "2️⃣ 点击「2. 购买资源」选择编号或手动输入编号。\n"
    "3️⃣ 核对详情后点击「确认购买」即可自动发货。"
)

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)

(
    WAIT_RESOURCE_CODE, ADMIN_ADD_CODE, ADMIN_ADD_PRICE,
    ADMIN_ADD_IMAGE, ADMIN_ADD_DESC, ADMIN_ADD_CONTENT,
    ADMIN_DEL_CODE, ADMIN_ADD_BAL_UID, ADMIN_ADD_BAL_AMOUNT,
    ADMIN_BROADCAST
) = range(10)

def init_db():
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, balance REAL DEFAULT 0.0)")
    c.execute("CREATE TABLE IF NOT EXISTS resources (code TEXT PRIMARY KEY, price REAL, image_id TEXT, description TEXT, secret_content TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS purchases (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, code TEXT, price REAL, buy_time TEXT)")
    conn.commit()
    conn.close()

def register_or_get_user(user_id: int, username: str):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if row is None:
        c.execute("INSERT INTO users (user_id, username, balance) VALUES (?, ?, 0.0)", (user_id, username))
        conn.commit()
        balance = 0.0
    else:
        balance = row[0]
    conn.close()
    return balance

def update_balance(user_id: int, amount: float):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
    conn.commit()
    c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    new_bal = c.fetchone()[0]
    conn.close()
    return new_bal

def get_resource(code: str):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT code, price, image_id, description, secret_content FROM resources WHERE code = ?", (code,))
    row = c.fetchone()
    conn.close()
    return row

def get_resources_page(page: int = 0, per_page: int = 10):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM resources")
    total = c.fetchone()[0]
    c.execute("SELECT code, price, description FROM resources ORDER BY rowid DESC LIMIT ? OFFSET ?", (per_page, page * per_page))
    items = c.fetchall()
    conn.close()
    return items, total

def get_main_menu_keyboard(user_id: int):
    keyboard = [
        [InlineKeyboardButton("1. 充值 💰", callback_data="menu_recharge")],
        [InlineKeyboardButton("2. 购买资源 🛒", callback_data="menu_buy")],
        [InlineKeyboardButton("3. 使用教程 📖", callback_data="menu_tutorial")],
        [InlineKeyboardButton("4. 我的已购 📦", callback_data="menu_my_orders")],
    ]
    if user_id == ADMIN_ID:
        keyboard.append([InlineKeyboardButton("⚙️ 管理员后台", callback_data="admin_panel")])
    return InlineKeyboardMarkup(keyboard)

def get_back_to_main_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    balance = register_or_get_user(user.id, user.username or user.first_name)
    text = f"👋 欢迎来到自动发卡商城！\n\n🆔 您的ID：`{user.id}`\n💳 当前余额：`{balance:.2f}`\n\n请点击下方按钮操作："
    if update.message:
        await update.message.reply_text(text, reply_markup=get_main_menu_keyboard(user.id), parse_mode="Markdown")
    elif update.callback_query:
        query = update.callback_query
        await query.answer()
        try:
            await query.edit_message_text(text, reply_markup=get_main_menu_keyboard(user.id), parse_mode="Markdown")
        except Exception:
            await query.message.delete()
            await context.bot.send_message(chat_id=user.id, text=text, reply_markup=get_main_menu_keyboard(user.id), parse_mode="Markdown")
    return ConversationHandler.END

async def menu_recharge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    keyboard = [
        [InlineKeyboardButton("1. TNG", callback_data="pay_TNG")],
        [InlineKeyboardButton("2. USDT", callback_data="pay_USDT")],
        [InlineKeyboardButton("3. ZFB (支付宝)", callback_data="pay_ZFB")],
        [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]
    ]
    await query.edit_message_text("💰 **请选择您的充值方式：**", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def show_payment_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    info = PAYMENT_INFO[query.data.split("_")[1]]
    await query.message.delete()
    await context.bot.send_photo(chat_id=query.from_user.id, photo=info["image"], caption=info["text"], reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")

async def menu_tutorial(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(TUTORIAL_TEXT, reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")

async def show_resource_page(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0):
    items, total = get_resources_page(page, per_page=10)
    total_pages = max(1, (total + 9) // 10)
    if total == 0:
        text = "🛒 **购买资源**\n\n📭 暂未上架任何资源，请稍后再来。"
        keyboard = [[InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]]
    else:
        text = f"🛒 **请选择资源**（第 `{page + 1}/{total_pages}` 页，共 `{total}` 个）："
        keyboard = []
        for code, price, desc in items:
            short_desc = desc.replace("\n", " ")[:12] + ("..." if len(desc) > 12 else "")
            keyboard.append([InlineKeyboardButton(f"📦 {code} | {short_desc} - 💰{price:.2f}", callback_data=f"sel_res_{code}")])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ 上一页", callback_data=f"buy_page_{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("➡️ 下一页", callback_data=f"buy_page_{page + 1}"))
        keyboard.append(nav)
        keyboard.append([InlineKeyboardButton("⌨️ 手动输入编号", callback_data="menu_buy_manual")])
        keyboard.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")])
    query = update.callback_query
    try:
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    except Exception:
        await query.message.delete()
        await context.bot.send_message(chat_id=query.from_user.id, text=text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def menu_buy_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await show_resource_page(update, context, page=0)

async def menu_buy_page_switch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await show_resource_page(update, context, page=int(query.data.split("_")[-1]))

def check_purchased(user_id: int, code: str) -> bool:
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT id FROM purchases WHERE user_id = ? AND code = ?", (user_id, code))
    ok = c.fetchone() is not None
    conn.close()
    return ok

async def send_resource_preview(chat_id: int, context: ContextTypes.DEFAULT_TYPE, res):
    if check_purchased(chat_id, res[0]):
        cap = f"✅ **您已购买过此资源！**\n\n🔢 **编号**：`{res[0]}`\n📝 **简介**：{res[3]}\n\n🔑 **资源内容：**\n{res[4]}"
        kb = [[InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy"), InlineKeyboardButton("🏠 主菜单", callback_data="back_main")]]
    else:
        context.user_data["buying_code"] = res[0]
        cap = f"📦 **资源详情确认**\n\n🔢 **编号**：`{res[0]}`\n💵 **金额**：`{res[1]:.2f}`\n📝 **简介**：\n{res[3]}\n\n是否确认购买？"
        kb = [[InlineKeyboardButton("✅ 确认购买", callback_data="confirm_buy"), InlineKeyboardButton("❌ 取消返回", callback_data="menu_buy")]]
    await context.bot.send_photo(chat_id=chat_id, photo=res[2], caption=cap, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def select_resource_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    res = get_resource(q.data.replace("sel_res_", "", 1))
    if not res:
        await q.answer("❌ 该资源已下架！", show_alert=True)
        return
    await q.message.delete()
    await send_resource_preview(q.from_user.id, context, res)

async def menu_buy_manual_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("⌨️ **请直接输入您要购买的资源编号：**", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy")]]), parse_mode="Markdown")
    return WAIT_RESOURCE_CODE

async def receive_resource_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    res = get_resource(update.message.text.strip())
    if not res:
        await update.message.reply_text("❌ 未找到该编号，请重新输入：", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy")]]), parse_mode="Markdown")
        return WAIT_RESOURCE_CODE
    await send_resource_preview(update.effective_user.id, context, res)
    return ConversationHandler.END

async def confirm_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid, code = q.from_user.id, context.user_data.get("buying_code")
    if not code:
        await q.message.reply_text("⚠️ 订单已过期。", reply_markup=get_back_to_main_keyboard())
        return
    res = get_resource(code)
    bal = register_or_get_user(uid, "")
    if bal < res[1]:
        await q.message.delete()
        await context.bot.send_message(chat_id=uid, text=f"❌ **余额不足！**\n当前：`{bal:.2f}` | 需付：`{res[1]:.2f}`", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💰 去充值", callback_data="menu_recharge")], [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]]), parse_mode="Markdown")
        return
    new_bal = update_balance(uid, -res[1])
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("INSERT INTO purchases (user_id, code, price, buy_time) VALUES (?, ?, ?, ?)", (uid, code, res[1], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()
    await q.message.delete()
    await context.bot.send_message(chat_id=uid, text=f"🎉 **购买成功！**\n🔢 编号：`{code}` | 余额：`{new_bal:.2f}`\n\n🔑 **资源内容：**\n{res[4]}", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")

async def menu_my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT code, buy_time FROM purchases WHERE user_id = ? ORDER BY id DESC LIMIT 20", (q.from_user.id,))
    rows = c.fetchall()
    conn.close()
    if not rows:
        await q.edit_message_text("📦 **我的已购**\n\n📭 您还没有购买过任何资源哦！", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
        return
    kb = [[InlineKeyboardButton(f"✅ {r[0]} (购买于 {r[1][:10]})", callback_data=f"sel_res_{r[0]}")] for r in rows]
    kb.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")])
    await q.edit_message_text("📦 **我的已购记录**（点击直接查看资源内容）：", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID: return
    await q.answer()
    kb = [
        [InlineKeyboardButton("➕ 添加/更新资源", callback_data="admin_add_res")],
        [InlineKeyboardButton("🗑️ 删除资源", callback_data="admin_del_res")],
        [InlineKeyboardButton("💵 用户手动上分", callback_data="admin_add_bal")],
        [InlineKeyboardButton("📢 群发通告", callback_data="admin_broadcast")],
        [InlineKeyboardButton("👥 注册用户列表", callback_data="admin_user_list")],
        [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]
    ]
    await q.edit_message_text("⚙️ **管理员控制面板**", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def admin_user_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID: return
    await q.answer()
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT user_id, username, balance FROM users ORDER BY rowid DESC LIMIT 30")
    users = c.fetchall()
    conn.close()
    if not users:
        await q.edit_message_text("📭 暂无注册用户。", reply_markup=get_back_to_main_keyboard())
        return
    kb = [[InlineKeyboardButton(f"👤 {u[1] or u[0]} (余额:{u[2]:.1f})", url=f"tg://user?id={u[0]}")] for u in users]
    kb.append([InlineKeyboardButton("🔙 返回后台", callback_data="admin_panel")])
    await q.edit_message_text("👥 **最新注册用户（点击查看主页）：**", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def admin_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("1/5 请输入新资源的 **编号**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_ADD_CODE

async def admin_get_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["code"] = update.message.text.strip()
    await update.message.reply_text("2/5 请输入 **价格**（纯数字）：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_ADD_PRICE

async def admin_get_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data["price"] = float(update.message.text.strip())
        await update.message.reply_text("3/5 请发送 **预览图片**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
        return ADMIN_ADD_IMAGE
    except ValueError:
        await update.message.reply_text("❌ 请输入纯数字：")
        return ADMIN_ADD_PRICE

async def admin_get_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("❌ 请发送图片：")
        return ADMIN_ADD_IMAGE
    context.user_data["img"] = update.message.photo[-1].file_id
    await update.message.reply_text("4/5 请输入 **公开简介**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_ADD_DESC

async def admin_get_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["desc"] = update.message.text
    await update.message.reply_text("5/5 请输入 **发货内容**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_ADD_CONTENT

async def admin_get_content(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("REPLACE INTO resources VALUES (?, ?, ?, ?, ?)", (context.user_data["code"], context.user_data["price"], context.user_data["img"], context.user_data["desc"], update.message.text))
    conn.commit()
    conn.close()
    await update.message.reply_text(f"✅ `{context.user_data['code']}` 上架成功！", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ConversationHandler.END

async def admin_del_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("🗑️ 请输入要删除的 **编号**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_DEL_CODE

async def admin_del_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("DELETE FROM resources WHERE code = ?", (code,))
    ok = c.rowcount
    conn.commit()
    conn.close()
    await update.message.reply_text(f"✅ 已删除 `{code}`" if ok else f"❌ 未找到 `{code}`", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ConversationHandler.END

async def admin_bal_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("💵 请输入要充值的 **用户 ID**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_ADD_BAL_UID

async def admin_bal_uid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data["uid"] = int(update.message.text.strip())
        await update.message.reply_text("请输入增加的 **金额**（负数可扣款）：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
        return ADMIN_ADD_BAL_AMOUNT
    except ValueError:
        await update.message.reply_text("❌ ID 必须是纯数字：")
        return ADMIN_ADD_BAL_UID

async def admin_bal_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amt = float(update.message.text.strip())
        uid = context.user_data["uid"]
        register_or_get_user(uid, "Unknown")
        bal = update_balance(uid, amt)
        await update.message.reply_text(f"✅ 用户 `{uid}` 当前余额：`{bal:.2f}`", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
        try: await context.bot.send_message(chat_id=uid, text=f"💰 **充值到账**：`{amt:.2f}`\n💳 **当前余额**：`{bal:.2f}`", parse_mode="Markdown")
        except Exception: pass
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("❌ 请输入纯数字：")
        return ADMIN_ADD_BAL_AMOUNT

async def admin_broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("📢 请发送要群发的 **文字** 或 **带文字图片**：", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ADMIN_BROADCAST

async def admin_broadcast_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = sqlite3.connect("shop_bot.db")
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    users = c.fetchall()
    conn.close()
    ok, fail = 0, 0
    for (uid,) in users:
        try:
            if update.message.photo:
                await context.bot.send_photo(chat_id=uid, photo=update.message.photo[-1].file_id, caption=f"📢 **系统通告**\n\n{update.message.caption or ''}", parse_mode="Markdown")
            else:
                await context.bot.send_message(chat_id=uid, text=f"📢 **系统通告**\n\n{update.message.text}", parse_mode="Markdown")
            ok += 1
        except Exception: fail += 1
    await update.message.reply_text(f"✅ 群发完毕！成功：`{ok}`，失败：`{fail}`", reply_markup=get_back_to_main_keyboard(), parse_mode="Markdown")
    return ConversationHandler.END

def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(menu_buy_manual_start, pattern="^menu_buy_manual$"),
            CallbackQueryHandler(admin_add_start, pattern="^admin_add_res$"),
            CallbackQueryHandler(admin_del_start, pattern="^admin_del_res$"),
            CallbackQueryHandler(admin_bal_start, pattern="^admin_add_bal$"),
            CallbackQueryHandler(admin_broadcast_start, pattern="^admin_broadcast$"),
        ],
        states={
            WAIT_RESOURCE_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_resource_code)],
            ADMIN_ADD_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_code)],
            ADMIN_ADD_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_price)],
            ADMIN_ADD_IMAGE: [MessageHandler(filters.PHOTO, admin_get_image)],
            ADMIN_ADD_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_desc)],
            ADMIN_ADD_CONTENT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_content)],
            ADMIN_DEL_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_del_execute)],
            ADMIN_ADD_BAL_UID: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_uid)],
            ADMIN_ADD_BAL_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_amount)],
            ADMIN_BROADCAST: [MessageHandler((filters.TEXT | filters.PHOTO) & ~filters.COMMAND, admin_broadcast_send)],
        },
        fallbacks=[CallbackQueryHandler(start, pattern="^back_main$"), CommandHandler("start", start)],
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(start, pattern="^back_main$"))
    app.add_handler(CallbackQueryHandler(menu_recharge, pattern="^menu_recharge$"))
    app.add_handler(CallbackQueryHandler(show_payment_detail, pattern="^pay_(TNG|USDT|ZFB)$"))
    app.add_handler(CallbackQueryHandler(menu_tutorial, pattern="^menu_tutorial$"))
    app.add_handler(CallbackQueryHandler(menu_buy_list, pattern="^menu_buy$"))
    app.add_handler(CallbackQueryHandler(menu_buy_page_switch, pattern="^buy_page_"))
    app.add_handler(CallbackQueryHandler(select_resource_btn, pattern="^sel_res_"))
    app.add_handler(CallbackQueryHandler(confirm_buy, pattern="^confirm_buy$"))
    app.add_handler(CallbackQueryHandler(admin_panel, pattern="^admin_panel$"))
    app.add_handler(CallbackQueryHandler(admin_user_list, pattern="^admin_user_list$"))
    app.add_handler(CallbackQueryHandler(menu_my_orders, pattern="^menu_my_orders$"))

    print("🤖 机器人已启动...")
    app.run_polling()

if __name__ == "__main__":
    main()
