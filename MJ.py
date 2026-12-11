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
# ---------- 6.1 资源管理二级菜单 ----------
async def admin_res_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [
        [InlineKeyboardButton("➕ 添加 / 更新资源", callback_data="admin_add_res")],
        [InlineKeyboardButton("🗑️ 删除资源", callback_data="admin_del_res")],
        [InlineKeyboardButton("📋 查看已上架资源", callback_data="admin_list_res")],
        [InlineKeyboardButton("🔙 返回管理面板", callback_data="admin_panel")],
    ]
    await safe_edit_or_send(
        update, context, "📦 <b>资源管理中心</b>", InlineKeyboardMarkup(kb)
    )


async def admin_list_res(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT code, price, description FROM resources ORDER BY rowid DESC LIMIT 30"
        ).fetchall()

    if not rows:
        text = "📭 当前没有任何已上架资源。"
    else:
        lines = ["📋 <b>已上架资源列表（最近30条）：</b>\n"]
        for r in rows:
            short_d = r["description"].replace("\n", " ")[:15]
            lines.append(
                f"• <code>{esc(r['code'])}</code> | 💰{r['price']:.2f} | {esc(short_d)}"
            )
        text = "\n".join(lines)

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔙 返回资源管理", callback_data="admin_res_menu")]]
    )
    await safe_edit_or_send(update, context, text, kb)


async def admin_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "1/5 请输入新资源的 <b>编号</b>（若编号已存在则自动覆盖更新）：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_ADD_CODE


async def admin_get_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    if len(code) > 40:
        await update.message.reply_text("❌ 编号过长（最多40字符），请重新输入：")
        return ADMIN_ADD_CODE
    context.user_data["code"] = code
    await update.message.reply_text(
        "2/5 请输入 <b>价格</b>（纯数字）：",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ADMIN_ADD_PRICE


async def admin_get_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip())
        if price < 0:
            raise ValueError
        context.user_data["price"] = price
        await update.message.reply_text(
            "3/5 请发送 <b>预览图片</b>：",
            reply_markup=get_back_to_main_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return ADMIN_ADD_IMAGE
    except ValueError:
        await update.message.reply_text("❌ 请输入有效的非负数字：")
        return ADMIN_ADD_PRICE


async def admin_get_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("❌ 请发送图片：")
        return ADMIN_ADD_IMAGE
    context.user_data["img"] = update.message.photo[-1].file_id
    await update.message.reply_text(
        "4/5 请输入 <b>公开简介</b>：",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ADMIN_ADD_DESC


async def admin_get_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["desc"] = update.message.text
    await update.message.reply_text(
        "5/5 请输入 <b>发货内容</b>：",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ADMIN_ADD_CONTENT


async def admin_get_content(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = context.user_data["code"]
    with closing(get_db()) as conn, conn:
        conn.execute(
            "REPLACE INTO resources VALUES (?, ?, ?, ?, ?)",
            (
                code,
                context.user_data["price"],
                context.user_data["img"],
                context.user_data["desc"],
                update.message.text,
            ),
        )
    await update.message.reply_text(
        f"✅ <code>{esc(code)}</code> 上架/更新成功！",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔙 返回资源管理", callback_data="admin_res_menu")]]
        ),
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END


async def admin_del_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "🗑️ 请输入要删除的 <b>资源编号</b>：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_DEL_CODE


async def admin_del_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    with closing(get_db()) as conn, conn:
        cursor = conn.execute("DELETE FROM resources WHERE code = ?", (code,))
        ok = cursor.rowcount
    msg = (
        f"✅ 已删除 <code>{esc(code)}</code>"
        if ok
        else f"❌ 未找到 <code>{esc(code)}</code>"
    )
    await update.message.reply_text(
        msg,
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔙 返回资源管理", callback_data="admin_res_menu")]]
        ),
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END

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
# ================= 5. 用户端核心逻辑 =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    display_name = user.username or user.first_name or ""
    balance = register_or_get_user(user.id, display_name)
    text = (
        f"👋 欢迎来到自动发卡商城！\n\n"
        f"🆔 您的ID：<code>{user.id}</code>\n"
        f"💳 当前余额：<code>{balance:.2f}</code>\n\n"
        f"请点击下方按钮操作："
    )
    if update.callback_query:
        await update.callback_query.answer()
    await safe_edit_or_send(update, context, text, get_main_menu_keyboard(user.id))
    return ConversationHandler.END


async def menu_recharge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    payments = get_all_payments()
    if not payments:
        await safe_edit_or_send(
            update,
            context,
            "⚠️ 暂未配置收款方式，请直接联系客服充值。",
            InlineKeyboardMarkup(
                [
                    [get_support_button()],
                    [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")],
                ]
            ),
        )
        return

    keyboard = [
        [InlineKeyboardButton(f"💳 {p['name']}", callback_data=f"pay_{p['name']}")]
        for p in payments
    ]
    keyboard.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")])
    await safe_edit_or_send(
        update, context, "💰 <b>请选择您的充值方式：</b>", InlineKeyboardMarkup(keyboard)
    )


async def show_payment_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    pay_name = query.data.replace("pay_", "", 1)
    info = get_payment(pay_name)
    if not info:
        await query.answer("❌ 该收款方式已失效或被删除！", show_alert=True)
        return

    await query.answer()
    try:
        await query.message.delete()
    except TelegramError:
        pass

    support_url = "https://t.me" + SUPPORT_USERNAME.lstrip("@")
    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("💬 联系客服发截图上分", url=support_url)],
            [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")],
        ]
    )
    await context.bot.send_photo(
        chat_id=query.from_user.id,
        photo=info["image_id"],
        caption=info["description"],
        reply_markup=kb,
        parse_mode=ParseMode.HTML,
    )


async def menu_tutorial(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await safe_edit_or_send(update, context, TUTORIAL_TEXT, get_back_to_main_keyboard())
async def show_resource_page(
    update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0
):
    items, total = get_resources_page(page, per_page=10)
    total_pages = max(1, (total + 9) // 10)
    if total == 0:
        text = "🛒 <b>购买资源</b>\n\n📭 暂未上架任何资源，请稍后再来。"
        keyboard = [[InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")]]
    else:
        text = f"🛒 <b>请选择资源</b>（第 <code>{page + 1}/{total_pages}</code> 页，共 <code>{total}</code> 个）："
        keyboard = []
        for item in items:
            code, price, desc = item["code"], item["price"], item["description"]
            clean_desc = desc.replace("\n", " ")
            short_desc = clean_desc[:12] + ("..." if len(clean_desc) > 12 else "")
            keyboard.append(
                [
                    InlineKeyboardButton(
                        f"📦 {code} | {short_desc} - 💰{price:.2f}",
                        callback_data=f"sel_res_{code}",
                    )
                ]
            )
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ 上一页", callback_data=f"buy_page_{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("➡️ 下一页", callback_data=f"buy_page_{page + 1}"))
        keyboard.append(nav)
        keyboard.append([InlineKeyboardButton("⌨️ 手动输入编号", callback_data="menu_buy_manual")])
        keyboard.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")])

    await safe_edit_or_send(update, context, text, InlineKeyboardMarkup(keyboard))


async def menu_buy_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    await show_resource_page(update, context, page=0)


async def menu_buy_page_switch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    page = int(query.data.split("_")[-1])
    await show_resource_page(update, context, page=page)


async def noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


async def send_resource_preview(
    chat_id: int, context: ContextTypes.DEFAULT_TYPE, res
):
    code = res["code"]
    price = res["price"]
    desc = esc(res["description"])
    secret = esc(res["secret_content"])

    if check_purchased(chat_id, code):
        cap = (
            f"✅ <b>您已购买过此资源！</b>\n\n"
            f"🔢 <b>编号</b>：<code>{esc(code)}</code>\n"
            f"📝 <b>简介</b>：{desc}\n\n"
            f"🔑 <b>资源内容：</b>\n{secret}"
        )
        kb = [
            [
                InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy"),
                InlineKeyboardButton("🏠 主菜单", callback_data="back_main"),
            ]
        ]
    else:
        context.user_data["buying_code"] = code
        cap = (
            f"📦 <b>资源详情确认</b>\n\n"
            f"🔢 <b>编号</b>：<code>{esc(code)}</code>\n"
            f"💵 <b>金额</b>：<code>{price:.2f}</code>\n"
            f"📝 <b>简介</b>：\n{desc}\n\n"
            f"是否确认购买？"
        )
        kb = [
            [
                InlineKeyboardButton("✅ 确认购买", callback_data="confirm_buy"),
                InlineKeyboardButton("❌ 取消返回", callback_data="menu_buy"),
            ]
        ]

    await context.bot.send_photo(
        chat_id=chat_id,
        photo=res["image_id"],
        caption=cap,
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode=ParseMode.HTML,
    )


async def select_resource_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    code = q.data.replace("sel_res_", "", 1)
    res = get_resource(code)
    if not res:
        await q.answer("❌ 该资源已下架或不存在！", show_alert=True)
        return
    await q.answer()
    try:
        await q.message.delete()
    except TelegramError:
        pass
    await send_resource_preview(q.from_user.id, context, res)


async def menu_buy_manual_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "⌨️ <b>请直接输入您要购买的资源编号：</b>",
        InlineKeyboardMarkup([[InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy")]]),
    )
    return WAIT_RESOURCE_CODE


async def receive_resource_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    res = get_resource(code)
    if not res:
        await update.message.reply_text(
            "❌ 未找到该编号，请重新输入：",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔙 返回列表", callback_data="menu_buy")]]
            ),
            parse_mode=ParseMode.HTML,
        )
        return WAIT_RESOURCE_CODE
    await send_resource_preview(update.effective_user.id, context, res)
    return ConversationHandler.END
async def confirm_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    code = context.user_data.pop("buying_code", None)

    if not code:
        await q.answer("⚠️ 订单已处理或已过期，请重新选择。", show_alert=True)
        return

    await q.answer()
    register_or_get_user(uid, q.from_user.username or q.from_user.first_name or "")
    success, result_data, balance_info = process_purchase_transaction(uid, code)

    try:
        await q.message.delete()
    except TelegramError:
        pass

    if not success:
        if result_data == "NOT_FOUND":
            msg = "❌ <b>购买失败：</b>该资源刚刚已下架。"
            kb = get_back_to_main_keyboard()
        elif result_data == "INSUFFICIENT":
            res = get_resource(code)
            need = res["price"] if res else 0.0
            msg = f"❌ <b>余额不足！</b>\n当前：<code>{balance_info:.2f}</code> | 需付：<code>{need:.2f}</code>"
            kb = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("💰 去充值", callback_data="menu_recharge")],
                    [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")],
                ]
            )
        else:
            msg = "⚠️ 系统繁忙，交易未扣款，请稍后再试。"
            kb = get_back_to_main_keyboard()

        await context.bot.send_message(
            chat_id=uid, text=msg, reply_markup=kb, parse_mode=ParseMode.HTML
        )
        return

    await context.bot.send_message(
        chat_id=uid,
        text=(
            f"🎉 <b>购买成功！</b>\n"
            f"🔢 编号：<code>{esc(code)}</code> | 余额：<code>{balance_info:.2f}</code>\n\n"
            f"🔑 <b>资源内容：</b>\n{esc(result_data)}"
        ),
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )


async def menu_my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT code, buy_time FROM purchases WHERE user_id = ? ORDER BY id DESC LIMIT 20",
            (q.from_user.id,),
        ).fetchall()

    if not rows:
        await safe_edit_or_send(
            update,
            context,
            "📦 <b>我的已购</b>\n\n📭 您还没有购买过任何资源哦！",
            get_back_to_main_keyboard(),
        )
        return

    kb = [
        [
            InlineKeyboardButton(
                f"✅ {r['code']} (购买于 {r['buy_time'][:10]})",
                callback_data=f"sel_res_{r['code']}",
            )
        ]
        for r in rows
    ]
    kb.append([InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")])
    await safe_edit_or_send(
        update,
        context,
        "📦 <b>我的已购记录</b>（点击直接查看资源内容）：",
        InlineKeyboardMarkup(kb),
    )


# ================= 6. 管理员后台逻辑 =================
def check_admin(update: Update) -> bool:
    return bool(update.effective_user and is_admin(update.effective_user.id))


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [
        [InlineKeyboardButton("📦 资源管理", callback_data="admin_res_menu")],
        [InlineKeyboardButton("💳 付款方式管理", callback_data="admin_pay_menu")],
        [InlineKeyboardButton("💵 用户手动上分", callback_data="admin_add_bal")],
        [InlineKeyboardButton("📢 群发通告", callback_data="admin_broadcast")],
        [InlineKeyboardButton("👥 注册用户列表", callback_data="admin_user_list")],
        [InlineKeyboardButton("🔙 返回主菜单", callback_data="back_main")],
    ]
    await safe_edit_or_send(
        update, context, "⚙️ <b>管理员控制面板</b>", InlineKeyboardMarkup(kb)
    )
# ---------- 6.2 付款方式管理二级菜单 ----------
async def admin_pay_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [
        [InlineKeyboardButton("➕ 添加 / 更换付款方式", callback_data="admin_pay_add")],
        [InlineKeyboardButton("🗑️ 删除付款方式", callback_data="admin_pay_del")],
        [InlineKeyboardButton("👀 查看当前付款方式", callback_data="admin_pay_list")],
        [InlineKeyboardButton("🔙 返回管理面板", callback_data="admin_panel")],
    ]
    await safe_edit_or_send(
        update, context, "💳 <b>付款方式管理</b>", InlineKeyboardMarkup(kb)
    )


async def admin_pay_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    payments = get_all_payments()
    if not payments:
        text = "📭 当前没有配置任何付款方式。"
    else:
        lines = ["💳 <b>当前已启用的付款方式：</b>\n"]
        for p in payments:
            lines.append(f"• <b>{esc(p['name'])}</b>")
        text = "\n".join(lines)

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔙 返回付款管理", callback_data="admin_pay_menu")]]
    )
    await safe_edit_or_send(update, context, text, kb)


async def admin_pay_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "1/3 请输入付款方式 <b>名称</b>（例如 <code>TNG</code>，若名称相同则会直接覆盖更换）：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_PAY_NAME


async def admin_pay_get_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) > 25:
        await update.message.reply_text("❌ 名称过长（最多25字），请重新输入：")
        return ADMIN_PAY_NAME
    context.user_data["pay_name"] = name
    await update.message.reply_text(
        "2/3 请发送该付款方式的 <b>收款二维码图片</b>：",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ADMIN_PAY_IMAGE


async def admin_pay_get_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("❌ 请发送图片（二维码）：")
        return ADMIN_PAY_IMAGE
    context.user_data["pay_img"] = update.message.photo[-1].file_id
    await update.message.reply_text(
        "3/3 请输入 <b>收款账号及说明文字</b>：",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ADMIN_PAY_TEXT


async def admin_pay_get_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = context.user_data["pay_name"]
    img = context.user_data["pay_img"]
    desc = esc(update.message.text)
    with closing(get_db()) as conn, conn:
        conn.execute("REPLACE INTO payments VALUES (?, ?, ?)", (name, img, desc))
    await update.message.reply_text(
        f"✅ 付款方式 <b>{esc(name)}</b> 已保存/更新！",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔙 返回付款管理", callback_data="admin_pay_menu")]]
        ),
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END


async def admin_pay_del_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "🗑️ 请输入要删除的付款方式 <b>名称</b>（区分大小写，如 <code>TNG</code>）：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_PAY_DEL


async def admin_pay_del_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    with closing(get_db()) as conn, conn:
        cursor = conn.execute("DELETE FROM payments WHERE name = ?", (name,))
        ok = cursor.rowcount
    msg = (
        f"✅ 已删除付款方式 <b>{esc(name)}</b>"
        if ok
        else f"❌ 未找到名为 <b>{esc(name)}</b> 的付款方式"
    )
    await update.message.reply_text(
        msg,
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔙 返回付款管理", callback_data="admin_pay_menu")]]
        ),
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END

# ---------- 6.3 用户管理、上分与群发 ----------
async def admin_user_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        users = conn.execute(
            "SELECT user_id, username, balance FROM users ORDER BY rowid DESC LIMIT 30"
        ).fetchall()

    if not users:
        await safe_edit_or_send(
            update, context, "📭 暂无注册用户。", get_back_to_main_keyboard()
        )
        return

    kb = [
        [
            InlineKeyboardButton(
                f"👤 {u['username'] or u['user_id']} (余额:{u['balance']:.1f})",
                url=f"tg://user?id={u['user_id']}",
            )
        ]
        for u in users
    ]
    kb.append([InlineKeyboardButton("🔙 返回后台", callback_data="admin_panel")])
    await safe_edit_or_send(
        update,
        context,
        "👥 <b>最新注册用户（点击查看主页）：</b>",
        InlineKeyboardMarkup(kb),
    )

async def admin_bal_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "💵 请输入要充值的 <b>用户 ID</b>：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_ADD_BAL_UID

async def admin_bal_uid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data["uid"] = int(update.message.text.strip())
        await update.message.reply_text(
            "请输入增加的 <b>金额</b>（负数可扣款）：",
            reply_markup=get_back_to_main_keyboard(),
            parse_mode=ParseMode.HTML,
        )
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
        await update.message.reply_text(
            f"✅ 用户 <code>{uid}</code> 当前余额：<code>{bal:.2f}</code>",
            reply_markup=get_back_to_main_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=f"💰 <b>充值到账</b>：<code>{amt:.2f}</code>\n💳 <b>当前余额</b>：<code>{bal:.2f}</code>",
                parse_mode=ParseMode.HTML,
            )
        except TelegramError:
            pass
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("❌ 请输入纯数字：")
        return ADMIN_ADD_BAL_AMOUNT

async def admin_broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(
        update,
        context,
        "📢 请发送要群发的 <b>文字</b> 或 <b>带文字图片</b>：",
        get_back_to_main_keyboard(),
    )
    return ADMIN_BROADCAST

async def admin_broadcast_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with closing(get_db()) as conn:
        users = conn.execute("SELECT user_id FROM users").fetchall()

    status_msg = await update.message.reply_text(f"⏳ 开始群发，共 {len(users)} 位用户...")
    ok, fail = 0, 0
    photo_id = update.message.photo[-1].file_id if update.message.photo else None
    raw_text = update.message.caption if photo_id else update.message.text
    formatted_text = f"📢 <b>系统通告</b>\n\n{esc(raw_text or '')}"

    for row in users:
        uid = row["user_id"]
        try:
            if photo_id:
                await context.bot.send_photo(
                    chat_id=uid,
                    photo=photo_id,
                    caption=formatted_text,
                    parse_mode=ParseMode.HTML,
                )
            else:
                await context.bot.send_message(
                    chat_id=uid, text=formatted_text, parse_mode=ParseMode.HTML
                )
            ok += 1
            await asyncio.sleep(0.05)
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after)
            fail += 1
        except (Forbidden, TelegramError):
            fail += 1

    await status_msg.edit_text(
        f"✅ 群发完毕！成功：<code>{ok}</code>，失败：<code>{fail}</code>",
        reply_markup=get_back_to_main_keyboard(),
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END

# ================= 7. 程序主入口 =================
def main():
    threading.Thread(target=start_web_server, daemon=True).start()
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(menu_buy_manual_start, pattern="^menu_buy_manual$"),
            CallbackQueryHandler(admin_add_start, pattern="^admin_add_res$"),
            CallbackQueryHandler(admin_del_start, pattern="^admin_del_res$"),
            CallbackQueryHandler(admin_bal_start, pattern="^admin_add_bal$"),
            CallbackQueryHandler(admin_broadcast_start, pattern="^admin_broadcast$"),
            CallbackQueryHandler(admin_pay_add_start, pattern="^admin_pay_add$"),
            CallbackQueryHandler(admin_pay_del_start, pattern="^admin_pay_del$"),
        ],
        states={
            WAIT_RESOURCE_CODE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_resource_code)
            ],
            ADMIN_ADD_CODE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_code)
            ],
            ADMIN_ADD_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_price)
            ],
            ADMIN_ADD_IMAGE: [MessageHandler(filters.PHOTO, admin_get_image)],
            ADMIN_ADD_DESC: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_desc)
            ],
            ADMIN_ADD_CONTENT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_content)
            ],
            ADMIN_DEL_CODE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_del_execute)
            ],
            ADMIN_ADD_BAL_UID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_uid)
            ],
            ADMIN_ADD_BAL_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_amount)
            ],
            ADMIN_BROADCAST: [
                MessageHandler(
                    (filters.TEXT | filters.PHOTO) & ~filters.COMMAND,
                    admin_broadcast_send,
                )
            ],
            ADMIN_PAY_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_get_name)
            ],
            ADMIN_PAY_IMAGE: [MessageHandler(filters.PHOTO, admin_pay_get_image)],
            ADMIN_PAY_TEXT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_get_text)
            ],
            ADMIN_PAY_DEL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_del_execute)
            ],
        },
        fallbacks=[
            CallbackQueryHandler(start, pattern="^back_main$"),
            CommandHandler("start", start),
        ],
        per_message=False,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(start, pattern="^back_main$"))
    app.add_handler(CallbackQueryHandler(menu_recharge, pattern="^menu_recharge$"))
    app.add_handler(CallbackQueryHandler(show_payment_detail, pattern="^pay_"))
    app.add_handler(CallbackQueryHandler(menu_tutorial, pattern="^menu_tutorial$"))
    app.add_handler(CallbackQueryHandler(menu_buy_list, pattern="^menu_buy$"))
    app.add_handler(CallbackQueryHandler(menu_buy_page_switch, pattern="^buy_page_"))
    app.add_handler(CallbackQueryHandler(noop_callback, pattern="^noop$"))
    app.add_handler(CallbackQueryHandler(select_resource_btn, pattern="^sel_res_"))
    app.add_handler(CallbackQueryHandler(confirm_buy, pattern="^confirm_buy$"))
    app.add_handler(CallbackQueryHandler(admin_panel, pattern="^admin_panel$"))
    app.add_handler(CallbackQueryHandler(admin_res_menu, pattern="^admin_res_menu$"))
    app.add_handler(CallbackQueryHandler(admin_list_res, pattern="^admin_list_res$"))
    app.add_handler(CallbackQueryHandler(admin_pay_menu, pattern="^admin_pay_menu$"))
    app.add_handler(CallbackQueryHandler(admin_pay_list, pattern="^admin_pay_list$"))
    app.add_handler(CallbackQueryHandler(admin_user_list, pattern="^admin_user_list$"))
    app.add_handler(CallbackQueryHandler(menu_my_orders, pattern="^menu_my_orders$"))

    logger.info("🤖 机器人已启动...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
