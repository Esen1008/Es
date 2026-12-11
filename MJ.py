import asyncio, html, logging, os, sqlite3
from contextlib import closing
from datetime import datetime
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import Forbidden, RetryAfter, TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, ConversationHandler, MessageHandler, filters

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9026448304:AAFbFbJ_1HN4pJNVK2f7vAfUv2briPAGo4w")
ADMIN_IDS = [int(x.strip()) for x in os.environ.get("ADMIN_IDS", "8217119221,7390965648").split(",") if x.strip()]
SUPPORT_USERNAME = os.environ.get("SUPPORT_USERNAME", "@YourSupportUsername")
DB_PATH = os.environ.get("DB_PATH", "/data/shop_bot.db")

TUTORIAL_TEXT = "<b>使用教程</b>\n\n1. 点击「1. 充值」选择支付方式付款并联系客服上分。\n2. 点击「2. 购买资源」选择编号或手动输入编号。\n3. 核对详情后点击「确认购买」即可自动发货。"

(WAIT_RESOURCE_CODE, ADMIN_RES_CODE, ADMIN_RES_PRICE, ADMIN_RES_IMAGE, ADMIN_RES_DESC, ADMIN_RES_CONTENT, ADMIN_DEL_CODE, ADMIN_ADD_BAL_UID, ADMIN_ADD_BAL_AMOUNT, ADMIN_BROADCAST, ADMIN_PAY_NAME, ADMIN_PAY_NUMBER, ADMIN_PAY_IMAGE, ADMIN_PAY_DEL) = range(14)

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    with closing(get_db()) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, balance REAL DEFAULT 0.0)")
        conn.execute("CREATE TABLE IF NOT EXISTS resources (code TEXT PRIMARY KEY, price REAL, image_id TEXT, description TEXT, secret_content TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS purchases (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, code TEXT, price REAL, buy_time TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS payments (name TEXT PRIMARY KEY, number_info TEXT, image_id TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS balance_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL, after_balance REAL, log_time TEXT)")


def register_or_get_user(user_id: int, username: str) -> float:
    with closing(get_db()) as conn, conn:
        row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO users (user_id, username, balance) VALUES (?, ?, 0.0)", (user_id, username))
            return 0.0
        if username and username != "Unknown":
            conn.execute("UPDATE users SET username = ? WHERE user_id = ?", (username, user_id))
        return float(row["balance"])

def update_balance(user_id: int, amount: float) -> float:
    with closing(get_db()) as conn, conn:
        conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        return float(conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()["balance"])

def get_resource(code: str):
    with closing(get_db()) as conn:
        return conn.execute("SELECT * FROM resources WHERE code = ?", (code,)).fetchone()

def get_resources_page(page: int = 0, per_page: int = 10):
    with closing(get_db()) as conn:
        total = conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
        items = conn.execute("SELECT code, price, description FROM resources ORDER BY rowid DESC LIMIT ? OFFSET ?", (per_page, page * per_page)).fetchall()
        return items, total

def check_purchased(user_id: int, code: str) -> bool:
    with closing(get_db()) as conn:
        return conn.execute("SELECT 1 FROM purchases WHERE user_id = ? AND code = ?", (user_id, code)).fetchone() is not None

def process_purchase_transaction(user_id: int, code: str):
    try:
        with closing(get_db()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            res = conn.execute("SELECT price, secret_content FROM resources WHERE code = ?", (code,)).fetchone()
            if not res:
                conn.rollback()
                return False, "NOT_FOUND", 0.0
            user = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            bal = float(user["balance"]) if user else 0.0
            price = float(res["price"])
            if bal < price:
                conn.rollback()
                return False, "INSUFFICIENT", bal
            new_bal = bal - price
            conn.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_bal, user_id))
            conn.execute("INSERT INTO purchases (user_id, code, price, buy_time) VALUES (?, ?, ?, ?)", (user_id, code, price, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            conn.commit()
            return True, res["secret_content"], new_bal
    except Exception as e:
        logger.error(f"Transaction failed: {e}")
        return False, "ERROR", 0.0

def get_all_payments():
    with closing(get_db()) as conn:
        return conn.execute("SELECT * FROM payments").fetchall()

def get_payment(name: str):
    with closing(get_db()) as conn:
        return conn.execute("SELECT * FROM payments WHERE name = ?", (name,)).fetchone()

def esc(text: str) -> str:
    return html.escape(str(text)) if text else ""

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def check_admin(update: Update) -> bool:
    return bool(update.effective_user and is_admin(update.effective_user.id))

def get_support_button():
    return InlineKeyboardButton("联系客服", url=f"https://t.me{SUPPORT_USERNAME.lstrip('@')}")

def get_main_menu_keyboard(user_id: int):
    kb = [[InlineKeyboardButton("1. 充值", callback_data="menu_recharge")], [InlineKeyboardButton("2. 购买资源", callback_data="menu_buy")], [InlineKeyboardButton("3. 使用教程", callback_data="menu_tutorial")], [InlineKeyboardButton("4. 我的已购", callback_data="menu_my_orders")]]
    if is_admin(user_id):
        kb.append([InlineKeyboardButton("管理员后台", callback_data="admin_panel")])
    return InlineKeyboardMarkup(kb)

def get_back_to_main_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("返回主菜单", callback_data="back_main")]])

async def safe_edit_or_send(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, reply_markup=None):
    if update.callback_query:
        q = update.callback_query
        try:
            await q.edit_message_text(text=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
            return
        except TelegramError:
            try:
                await q.message.delete()
            except TelegramError:
                pass
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    balance = register_or_get_user(user.id, user.username or user.first_name or "")
    text = f"欢迎来到自动发卡商城！\n\n您的ID：<code>{user.id}</code>\n当前余额：<code>{balance:.2f}</code>\n\n请点击下方按钮操作："
    if update.callback_query:
        await update.callback_query.answer()
    await safe_edit_or_send(update, context, text, get_main_menu_keyboard(user.id))
    return ConversationHandler.END

async def menu_recharge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    payments = get_all_payments()
    if not payments:
        await safe_edit_or_send(update, context, "暂未配置收款方式，请直接联系客服充值。", InlineKeyboardMarkup([[get_support_button()], [InlineKeyboardButton("返回主菜单", callback_data="back_main")]]))
        return
    keyboard = [[InlineKeyboardButton(f"{p['name']}", callback_data=f"pay_{p['name']}")] for p in payments]
    keyboard.append([InlineKeyboardButton("返回主菜单", callback_data="back_main")])
    await safe_edit_or_send(update, context, "<b>请选择您的充值方式：</b>", InlineKeyboardMarkup(keyboard))

async def show_payment_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    pay_name = query.data.replace("pay_", "", 1)
    info = get_payment(pay_name)
    if not info:
        await query.answer("该收款方式已失效或被删除！", show_alert=True)
        return
    await query.answer()
    try:
        await query.message.delete()
    except TelegramError:
        pass
    support_url = f"https://t.me{SUPPORT_USERNAME.lstrip('@')}"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("联系客服发截图上分", url=support_url)], [InlineKeyboardButton("返回主菜单", callback_data="back_main")]])
    caption_text = f"<b>{esc(info['name'])} 收款信息</b>\n\n<b>收款号码/账号：</b>\n<code>{esc(info['number_info'])}</code>\n\n转账完成后请截图联系客服上分。"
    if info["image_id"]:
        await context.bot.send_photo(chat_id=query.from_user.id, photo=info["image_id"], caption=caption_text, reply_markup=kb, parse_mode=ParseMode.HTML)
    else:
        await context.bot.send_message(chat_id=query.from_user.id, text=caption_text, reply_markup=kb, parse_mode=ParseMode.HTML)

async def menu_tutorial(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    await safe_edit_or_send(update, context, TUTORIAL_TEXT, get_back_to_main_keyboard())

async def show_resource_page(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0):
    items, total = get_resources_page(page, per_page=10)
    total_pages = max(1, (total + 9) // 10)
    if total == 0:
        text = "<b>购买资源</b>\n\n暂未上架任何资源，请稍后再来。"
        keyboard = [[InlineKeyboardButton("返回主菜单", callback_data="back_main")]]
    else:
        text = f"<b>请选择资源</b>（第 <code>{page + 1}/{total_pages}</code> 页，共 <code>{total}</code> 个）："
        keyboard = []
        for item in items:
            code, price, desc = item["code"], item["price"], item["description"]
            clean_desc = desc.replace("\n", " ")
            short_desc = clean_desc[:12] + ("..." if len(clean_desc) > 12 else "")
            keyboard.append([InlineKeyboardButton(f"{code} | {short_desc} - 价格:{price:.2f}", callback_data=f"sel_res_{code}")])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("上一页", callback_data=f"buy_page_{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("下一页", callback_data=f"buy_page_{page + 1}"))
        keyboard.append(nav)
        keyboard.append([InlineKeyboardButton("手动输入编号", callback_data="menu_buy_manual")])
        keyboard.append([InlineKeyboardButton("返回主菜单", callback_data="back_main")])
    await safe_edit_or_send(update, context, text, InlineKeyboardMarkup(keyboard))

async def menu_buy_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    await show_resource_page(update, context, page=0)

async def menu_buy_page_switch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await show_resource_page(update, context, page=int(query.data.split("_")[-1]))

async def noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()

async def send_resource_preview(chat_id: int, context: ContextTypes.DEFAULT_TYPE, res):
    code, price, desc, secret = res["code"], res["price"], esc(res["description"]), esc(res["secret_content"])
    if check_purchased(chat_id, code):
        cap = f"<b>您已购买过此资源！</b>\n\n<b>编号</b>：<code>{esc(code)}</code>\n<b>简介</b>：{desc}\n\n<b>资源内容：</b>\n{secret}"
        kb = [[InlineKeyboardButton("返回列表", callback_data="menu_buy"), InlineKeyboardButton("主菜单", callback_data="back_main")]]
    else:
        context.user_data["buying_code"] = code
        cap = f"<b>资源详情确认</b>\n\n<b>编号</b>：<code>{esc(code)}</code>\n<b>金额</b>：<code>{price:.2f}</code>\n<b>简介</b>：\n{desc}\n\n是否确认购买？"
        kb = [[InlineKeyboardButton("确认购买", callback_data="confirm_buy"), InlineKeyboardButton("取消返回", callback_data="menu_buy")]]
    await context.bot.send_photo(chat_id=chat_id, photo=res["image_id"], caption=cap, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)

async def select_resource_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    res = get_resource(q.data.replace("sel_res_", "", 1))
    if not res:
        await q.answer("该资源已下架或不存在！", show_alert=True)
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
    await safe_edit_or_send(update, context, "<b>请直接输入您要购买的资源编号：</b>", InlineKeyboardMarkup([[InlineKeyboardButton("返回列表", callback_data="menu_buy")]]))
    return WAIT_RESOURCE_CODE

async def receive_resource_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    res = get_resource(update.message.text.strip())
    if not res:
        await update.message.reply_text("未找到该编号，请重新输入：", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("返回列表", callback_data="menu_buy")]]), parse_mode=ParseMode.HTML)
        return WAIT_RESOURCE_CODE
    await send_resource_preview(update.effective_user.id, context, res)
    return ConversationHandler.END

async def confirm_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid, code = q.from_user.id, context.user_data.pop("buying_code", None)
    if not code:
        await q.answer("订单已处理或已过期，请重新选择。", show_alert=True)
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
            msg, kb = "<b>购买失败：</b>该资源刚刚已下架。", get_back_to_main_keyboard()
        elif result_data == "INSUFFICIENT":
            res = get_resource(code)
            need = res["price"] if res else 0.0
            msg = f"<b>余额不足！</b>\n当前：<code>{balance_info:.2f}</code> | 需付：<code>{need:.2f}</code>"
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("去充值", callback_data="menu_recharge")], [InlineKeyboardButton("返回主菜单", callback_data="back_main")]])
        else:
            msg, kb = "系统繁忙，交易未扣款，请稍后再试。", get_back_to_main_keyboard()
        await context.bot.send_message(chat_id=uid, text=msg, reply_markup=kb, parse_mode=ParseMode.HTML)
        return
    await context.bot.send_message(chat_id=uid, text=f"<b>购买成功！</b>\n编号：<code>{esc(code)}</code> | 余额：<code>{balance_info:.2f}</code>\n\n<b>资源内容：</b>\n{esc(result_data)}", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)

async def menu_my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT code, buy_time FROM purchases WHERE user_id = ? ORDER BY id DESC LIMIT 20", (q.from_user.id,)).fetchall()
    if not rows:
        await safe_edit_or_send(update, context, "<b>我的已购</b>\n\n您还没有购买过任何资源！", get_back_to_main_keyboard())
        return
    kb = [[InlineKeyboardButton(f"{r['code']} (购买于 {r['buy_time'][:10]})", callback_data=f"sel_res_{r['code']}")] for r in rows]
    kb.append([InlineKeyboardButton("返回主菜单", callback_data="back_main")])
    await safe_edit_or_send(update, context, "<b>我的已购记录</b>（点击直接查看资源内容）：", InlineKeyboardMarkup(kb))

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [[InlineKeyboardButton("资源", callback_data="admin_res_menu")], [InlineKeyboardButton("付款方式", callback_data="admin_pay_menu")], [InlineKeyboardButton("查看用户购买记录", callback_data="admin_all_orders")],[InlineKeyboardButton("充值/扣款记录", callback_data="admin_bal_logs")], [InlineKeyboardButton("用户手动上分", callback_data="admin_add_bal")], [InlineKeyboardButton("群发通告", callback_data="admin_broadcast")], [InlineKeyboardButton("注册用户列表", callback_data="admin_user_list")], [InlineKeyboardButton("返回主菜单", callback_data="back_main")]]
    await safe_edit_or_send(update, context, "<b>管理员控制面板</b>", InlineKeyboardMarkup(kb))

async def admin_res_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [[InlineKeyboardButton("1. 添加资源", callback_data="admin_add_res")], [InlineKeyboardButton("2. 更新资源", callback_data="admin_upd_res")], [InlineKeyboardButton("3. 删除资源", callback_data="admin_del_res")], [InlineKeyboardButton("4. 查看当前资源", callback_data="admin_list_res")], [InlineKeyboardButton("返回管理面板", callback_data="admin_panel")]]
    await safe_edit_or_send(update, context, "<b>资源管理</b>", InlineKeyboardMarkup(kb))

async def admin_list_res(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT code, price, description FROM resources ORDER BY rowid DESC LIMIT 30").fetchall()
    if not rows:
        text = "当前没有任何已上架资源。"
    else:
        lines = ["<b>当前已上架资源列表（最近30条）：</b>\n"]
        for r in rows:
            lines.append(f"- <code>{esc(r['code'])}</code> | 价格:{r['price']:.2f} | {esc(r['description'].replace(chr(10), ' ')[:15])}")
        text = "\n".join(lines)
    await safe_edit_or_send(update, context, text, InlineKeyboardMarkup([[InlineKeyboardButton("返回资源管理", callback_data="admin_res_menu")]]))

async def admin_res_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    context.user_data["res_mode"] = "add"
    await safe_edit_or_send(update, context, "1/5 请输入新资源的 <b>编号</b>：", get_back_to_main_keyboard())
    return ADMIN_RES_CODE

async def admin_res_upd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    context.user_data["res_mode"] = "update"
    await safe_edit_or_send(update, context, "1/5 请输入要更新的 <b>现有资源编号</b>：", get_back_to_main_keyboard())
    return ADMIN_RES_CODE

async def admin_get_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    if len(code) > 40:
        await update.message.reply_text("编号过长（最多40字符），请重新输入：")
        return ADMIN_RES_CODE
    mode = context.user_data.get("res_mode", "add")
    existing = get_resource(code)
    if mode == "add" and existing:
        await update.message.reply_text(f"编号 <code>{esc(code)}</code> 已存在！请换一个新编号，或返回使用「2. 更新资源」：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_RES_CODE
    if mode == "update" and not existing:
        await update.message.reply_text(f"未找到编号 <code>{esc(code)}</code>！请重新输入已存在的编号：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_RES_CODE
    context.user_data["code"] = code
    await update.message.reply_text("2/5 请输入 <b>价格</b>（纯数字）：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ADMIN_RES_PRICE

async def admin_get_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip())
        if price < 0:
            raise ValueError
        context.user_data["price"] = price
        await update.message.reply_text("3/5 请发送 <b>预览图片</b>：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_RES_IMAGE
    except ValueError:
        await update.message.reply_text("请输入有效的非负数字：")
        return ADMIN_RES_PRICE

async def admin_get_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("请发送图片：")
        return ADMIN_RES_IMAGE
    context.user_data["img"] = update.message.photo[-1].file_id
    await update.message.reply_text("4/5 请输入 <b>公开简介</b>：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ADMIN_RES_DESC

async def admin_get_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["desc"] = update.message.text
    await update.message.reply_text("5/5 请输入 <b>发货内容</b>：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ADMIN_RES_CONTENT

async def admin_get_content(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = context.user_data["code"]
    action_text = "添加" if context.user_data.get("res_mode", "add") == "add" else "更新"
    with closing(get_db()) as conn, conn:
        conn.execute("REPLACE INTO resources VALUES (?, ?, ?, ?, ?)", (code, context.user_data["price"], context.user_data["img"], context.user_data["desc"], update.message.text))
    await update.message.reply_text(f"资源 <code>{esc(code)}</code> {action_text}成功！", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("返回资源管理", callback_data="admin_res_menu")]]), parse_mode=ParseMode.HTML)
    return ConversationHandler.END

async def admin_del_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(update, context, "请输入要删除的 <b>资源编号</b>：", get_back_to_main_keyboard())
    return ADMIN_DEL_CODE

async def admin_del_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    with closing(get_db()) as conn, conn:
        ok = conn.execute("DELETE FROM resources WHERE code = ?", (code,)).rowcount
    msg = f"已删除资源 <code>{esc(code)}</code>" if ok else f"未找到资源 <code>{esc(code)}</code>"
    await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("返回资源管理", callback_data="admin_res_menu")]]), parse_mode=ParseMode.HTML)
    return ConversationHandler.END

async def admin_pay_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    kb = [[InlineKeyboardButton("1. 添加付款方式", callback_data="admin_pay_add")], [InlineKeyboardButton("2. 更新付款方式", callback_data="admin_pay_upd")], [InlineKeyboardButton("3. 删除付款方式", callback_data="admin_pay_del")], [InlineKeyboardButton("返回管理面板", callback_data="admin_panel")]]
    await safe_edit_or_send(update, context, "<b>付款方式管理</b>", InlineKeyboardMarkup(kb))

async def admin_pay_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    context.user_data["pay_mode"] = "add"
    await safe_edit_or_send(update, context, "1/3 请输入付款方式 <b>名字</b>（例如 TNG、USDT、ZFB）：", get_back_to_main_keyboard())
    return ADMIN_PAY_NAME

async def admin_pay_upd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    context.user_data["pay_mode"] = "update"
    await safe_edit_or_send(update, context, "1/3 请输入要更新的付款方式 <b>现有名字</b>：", get_back_to_main_keyboard())
    return ADMIN_PAY_NAME

async def admin_pay_get_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) > 25:
        await update.message.reply_text("名字过长（最多25字），请重新输入：")
        return ADMIN_PAY_NAME
    mode = context.user_data.get("pay_mode", "add")
    existing = get_payment(name)
    if mode == "add" and existing:
        await update.message.reply_text(f"付款方式 <b>{esc(name)}</b> 已存在！请换一个名字，或返回使用「2. 更新付款方式」：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_PAY_NAME
    if mode == "update" and not existing:
        await update.message.reply_text(f"未找到名为 <b>{esc(name)}</b> 的付款方式！请重新输入已存在的名字：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_PAY_NAME
    context.user_data["pay_name"] = name
    await update.message.reply_text("2/3 请输入 <b>号码</b>（收款账号、钱包地址或说明）：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ADMIN_PAY_NUMBER

async def admin_pay_get_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["pay_number"] = update.message.text.strip()
    await update.message.reply_text("3/3 请发送 <b>收款二维码照片</b>（不需要照片请直接发送文字：<code>跳过</code>）：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ADMIN_PAY_IMAGE

async def admin_pay_get_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.photo:
        img_id = update.message.photo[-1].file_id
    elif update.message.text and update.message.text.strip() == "跳过":
        img_id = None
    else:
        await update.message.reply_text("请发送图片，或者回复「<code>跳过</code>」不设置图片：", parse_mode=ParseMode.HTML)
        return ADMIN_PAY_IMAGE
    name, num_info = context.user_data["pay_name"], context.user_data["pay_number"]
    action_text = "添加" if context.user_data.get("pay_mode", "add") == "add" else "更新"
    with closing(get_db()) as conn, conn:
        conn.execute("REPLACE INTO payments VALUES (?, ?, ?)", (name, num_info, img_id))
    await update.message.reply_text(f"付款方式 <b>{esc(name)}</b> {action_text}成功！", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("返回付款管理", callback_data="admin_pay_menu")]]), parse_mode=ParseMode.HTML)
    return ConversationHandler.END

async def admin_pay_del_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(update, context, "请输入要删除的付款方式 <b>名字</b>（区分大小写）：", get_back_to_main_keyboard())
    return ADMIN_PAY_DEL

async def admin_pay_del_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    with closing(get_db()) as conn, conn:
        ok = conn.execute("DELETE FROM payments WHERE name = ?", (name,)).rowcount
    msg = f"已删除付款方式 <b>{esc(name)}</b>" if ok else f"未找到名为 <b>{esc(name)}</b> 的付款方式"
    await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("返回付款管理", callback_data="admin_pay_menu")]]), parse_mode=ParseMode.HTML)
    return ConversationHandler.END

async def admin_all_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT p.id, p.user_id, u.username, p.code, p.price, p.buy_time FROM purchases p LEFT JOIN users u ON p.user_id = u.user_id ORDER BY p.id DESC LIMIT 30").fetchall()
    if not rows:
        text = "当前暂无任何用户购买记录。"
    else:
        lines = ["<b>最近 30 条用户购买记录：</b>\n"]
        for r in rows:
            uname = esc(r["username"]) if r["username"] else "无用户名"
            lines.append(f"#{r['id']} | 用户: {uname} (<code>{r['user_id']}</code>)\n   资源: <code>{esc(r['code'])}</code> | 金额: {r['price']:.2f} | 时间: {r['buy_time']}")
        text = "\n".join(lines)
    await safe_edit_or_send(update, context, text, InlineKeyboardMarkup([[InlineKeyboardButton("返回管理面板", callback_data="admin_panel")]]))

async def admin_user_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        users = conn.execute("SELECT user_id, username, balance FROM users ORDER BY rowid DESC LIMIT 30").fetchall()
    if not users:
        await safe_edit_or_send(update, context, "暂无注册用户。", get_back_to_main_keyboard())
        return
    lines, kb = ["<b>最新注册用户（点击按钮查看主页，长按复制ID上分）：</b>\n"], []
    for u in users:
        uname = esc(u["username"]) if u["username"] else "未设置"
        lines.append(f"- {uname} | ID: <code>{u['user_id']}</code> | 余额: <code>{u['balance']:.2f}</code>")
        kb.append([InlineKeyboardButton(f"{u['username'] or '用户'} | ID:{u['user_id']} | 余额:{u['balance']:.1f}", url=f"tg://user?id={u['user_id']}")])
    kb.append([InlineKeyboardButton("返回后台", callback_data="admin_panel")])
    await safe_edit_or_send(update, context, "\n".join(lines), InlineKeyboardMarkup(kb))

async def admin_bal_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(update, context, "请输入要充值的 <b>用户 ID</b>：", get_back_to_main_keyboard())
    return ADMIN_ADD_BAL_UID

async def admin_bal_uid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        context.user_data["uid"] = int(update.message.text.strip())
        await update.message.reply_text("请输入增加的 <b>金额</b>（负数可扣款）：", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        return ADMIN_ADD_BAL_AMOUNT
    except ValueError:
        await update.message.reply_text("ID 必须是纯数字：")
        return ADMIN_ADD_BAL_UID

async def admin_bal_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amt, uid = float(update.message.text.strip()), context.user_data["uid"]
        register_or_get_user(uid, "Unknown")
        bal = update_balance(uid, amt)
        with closing(get_db()) as conn, conn:
            conn.execute("INSERT INTO balance_logs (user_id, amount, after_balance, log_time) VALUES (?, ?, ?, ?)", (uid, amt, bal, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        await update.message.reply_text(f"用户 <code>{uid}</code> 当前余额：<code>{bal:.2f}</code>", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
        try:
            await context.bot.send_message(chat_id=uid, text=f"<b>余额变动通知</b>：<code>{amt:+.2f}</code>\n<b>当前余额</b>：<code>{bal:.2f}</code>", parse_mode=ParseMode.HTML)
        except TelegramError:
            pass
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("请输入纯数字：")
        return ADMIN_ADD_BAL_AMOUNT


async def admin_broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return ConversationHandler.END
    q = update.callback_query
    await q.answer()
    await safe_edit_or_send(update, context, "请发送要群发的 <b>文字</b> 或 <b>带文字图片</b>：", get_back_to_main_keyboard())
    return ADMIN_BROADCAST

async def admin_broadcast_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with closing(get_db()) as conn:
        users = conn.execute("SELECT user_id FROM users").fetchall()
    status_msg = await update.message.reply_text(f"开始群发，共 {len(users)} 位用户...")
    ok, fail = 0, 0
    photo_id = update.message.photo[-1].file_id if update.message.photo else None
    raw_text = update.message.caption if photo_id else update.message.text
    formatted_text = f"<b>系统通告</b>\n\n{esc(raw_text or '')}"
    for row in users:
        try:
            if photo_id:
                await context.bot.send_photo(chat_id=row["user_id"], photo=photo_id, caption=formatted_text, parse_mode=ParseMode.HTML)
            else:
                await context.bot.send_message(chat_id=row["user_id"], text=formatted_text, parse_mode=ParseMode.HTML)
            ok += 1
            await asyncio.sleep(0.05)
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after)
            fail += 1
        except (Forbidden, TelegramError):
            fail += 1
    await status_msg.edit_text(f"群发完毕！成功：<code>{ok}</code>，失败：<code>{fail}</code>", reply_markup=get_back_to_main_keyboard(), parse_mode=ParseMode.HTML)
    return ConversationHandler.END


async def admin_balance_logs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not check_admin(update):
        return
    q = update.callback_query
    await q.answer()
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT b.id, b.user_id, u.username, b.amount, b.after_balance, b.log_time FROM balance_logs b LEFT JOIN users u ON b.user_id = u.user_id ORDER BY b.id DESC LIMIT 30").fetchall()
    if not rows:
        text = "当前暂无任何充值或扣款记录。"
    else:
        lines = ["<b>最近 30 条充值/扣款记录：</b>\n"]
        for r in rows:
            uname = esc(r["username"]) if r["username"] else "无用户名"
            lines.append(f"#{r['id']} | 用户: {uname} (<code>{r['user_id']}</code>)\n   变动: <code>{r['amount']:+.2f}</code> | 余额: {r['after_balance']:.2f} | 时间: {r['log_time']}")
        text = "\n".join(lines)
    await safe_edit_or_send(update, context, text, InlineKeyboardMarkup([[InlineKeyboardButton("返回管理面板", callback_data="admin_panel")]]))


def main():

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(menu_buy_manual_start, pattern="^menu_buy_manual$"), CallbackQueryHandler(admin_res_add_start, pattern="^admin_add_res$"), CallbackQueryHandler(admin_res_upd_start, pattern="^admin_upd_res$"), CallbackQueryHandler(admin_del_start, pattern="^admin_del_res$"), CallbackQueryHandler(admin_bal_start, pattern="^admin_add_bal$"), CallbackQueryHandler(admin_broadcast_start, pattern="^admin_broadcast$"), CallbackQueryHandler(admin_pay_add_start, pattern="^admin_pay_add$"), CallbackQueryHandler(admin_pay_upd_start, pattern="^admin_pay_upd$"), CallbackQueryHandler(admin_pay_del_start, pattern="^admin_pay_del$")],
        states={WAIT_RESOURCE_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_resource_code)], ADMIN_RES_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_code)], ADMIN_RES_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_price)], ADMIN_RES_IMAGE: [MessageHandler(filters.PHOTO, admin_get_image)], ADMIN_RES_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_desc)], ADMIN_RES_CONTENT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_content)], ADMIN_DEL_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_del_execute)], ADMIN_ADD_BAL_UID: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_uid)], ADMIN_ADD_BAL_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_bal_amount)], ADMIN_BROADCAST: [MessageHandler((filters.TEXT | filters.PHOTO) & ~filters.COMMAND, admin_broadcast_send)], ADMIN_PAY_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_get_name)], ADMIN_PAY_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_get_number)], ADMIN_PAY_IMAGE: [MessageHandler((filters.PHOTO | filters.TEXT) & ~filters.COMMAND, admin_pay_get_image)], ADMIN_PAY_DEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_pay_del_execute)]},
        fallbacks=[CallbackQueryHandler(start, pattern="^back_main$"), CommandHandler("start", start)],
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
    app.add_handler(CallbackQueryHandler(admin_all_orders, pattern="^admin_all_orders$"))
    app.add_handler(CallbackQueryHandler(admin_balance_logs, pattern="^admin_bal_logs$"))
    app.add_handler(CallbackQueryHandler(admin_user_list, pattern="^admin_user_list$"))
    app.add_handler(CallbackQueryHandler(menu_my_orders, pattern="^menu_my_orders$"))
    logger.info("机器人已启动...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

