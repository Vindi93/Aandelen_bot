import io
import os
import json
import asyncio
import pandas as pd
import yfinance as yf
import mplfinance as mpf
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters
from telegram.constants import ParseMode

BOT_TOKEN = os.getenv("BOT_TOKEN")
ALERTS_FILE = "alerts.json"

mc = mpf.make_marketcolors(up='#26a69a', down='#ef5350', inherit=True)
s = mpf.make_mpf_style(base_mpf_style='nightclouds', marketcolors=mc, gridstyle='-', y_on_right=False)

INTERVALS = ["1d", "1wk", "1mo"]
PERIODS = ["1mo", "3mo", "6mo", "1y", "2y", "5y"]

def load_alerts():
    try:
        if os.path.exists(ALERTS_FILE):
            with open(ALERTS_FILE, "r") as f:
                data = json.load(f)
                return {int(k): v for k, v in data.items()}
    except:
        pass
    return {}

def save_alerts():
    try:
        with open(ALERTS_FILE, "w") as f:
            json.dump({str(k): v for k, v in alerts.items()}, f)
    except Exception as e:
        print("Save error:", e)

alerts = load_alerts()
waiting_for_restore = set()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Welkom!\n"
        "/chart AAPL\n"
        "/alert AAPL 180\n"
        "/alerts\n"
        "/delalert AAPL\n"
        "/backup\n"
        "/restore"
    )

async def chart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Gebruik: /chart TICKER")
        return
    ticker = context.args[0].upper()
    await send_chart(update.message, ticker, "1d", "6mo")

async def alert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2:
        await update.message.reply_text("Gebruik: /alert TICKER PRIJS")
        return
    ticker = context.args[0].upper()
    try:
        target = float(context.args[1].replace(",", "."))
    except:
        await update.message.reply_text("Ongeldige prijs")
        return

    chat_id = update.effective_chat.id
    if chat_id not in alerts:
        alerts[chat_id] = []

    above = True
    try:
        current = yf.Ticker(ticker).fast_info.last_price
        if current:
            above = target > current
    except:
        pass

    alerts[chat_id].append({"ticker": ticker, "price": target, "above": above})
    save_alerts()
    direction = "boven" if above else "onder"
    await update.message.reply_text(f"Alert: {ticker} {direction} {target}")

async def alerts_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    lst = alerts.get(chat_id, [])
    if not lst:
        await update.message.reply_text("Geen alerts")
        return
    text = "Alerts:\n" + "\n".join([f"• {a['ticker']} {'boven' if a['above'] else 'onder'} {a['price']}" for a in lst])
    await update.message.reply_text(text)

async def delalert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("/delalert TICKER")
        return
    ticker = context.args[0].upper()
    chat_id = update.effective_chat.id
    if chat_id in alerts:
        alerts[chat_id] = [a for a in alerts[chat_id] if a["ticker"] != ticker]
        save_alerts()
    await update.message.reply_text(f"{ticker} alerts verwijderd")

async def backup_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    data = alerts.get(chat_id, [])
    if not data:
        await update.message.reply_text("Geen alerts om te backuppen.")
        return
    backup_text = json.dumps(data)
    await update.message.reply_text(
        f"Backup van je alerts:\n\n`{backup_text}`\n\n"
        "Kopieer deze tekst. Na een update typ je /restore en plak je hem.",
        parse_mode=ParseMode.MARKDOWN
    )

async def restore_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    waiting_for_restore.add(chat_id)
    await update.message.reply_text("Plak nu de backup-tekst (de JSON).")

async def handle_restore_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id not in waiting_for_restore:
        return
    waiting_for_restore.discard(chat_id)
    try:
        data = json.loads(update.message.text)
        if isinstance(data, list):
            alerts[chat_id] = data
            save_alerts()
            await update.message.reply_text(f"Restore gelukt! {len(data)} alerts teruggezet.")
        else:
            await update.message.reply_text("Ongeldige backup.")
    except Exception as e:
        await update.message.reply_text("Kon de backup niet lezen. Controleer de tekst.")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data.startswith("set_"):
        try:
            _, ticker, interval, period = query.data.split("_")
            await send_chart(query.message, ticker, interval, period, edit_query=query)
        except Exception as e:
            print(e)

def make_keyboard(ticker, interval, period):
    row1 = [InlineKeyboardButton(f"[{iv.upper()}]" if iv == interval else iv.upper(),
                                 callback_data=f"set_{ticker}_{iv}_{period}") for iv in INTERVALS]
    rows = [row1]
    row = []
    for p in PERIODS:
        row.append(InlineKeyboardButton(f"[{p.upper()}]" if p == period else p.upper(),
                                        callback_data=f"set_{ticker}_{interval}_{p}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)

async def send_chart(message, ticker, interval, period, edit_query=None):
    try:
        data = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=True)
        if data.empty or len(data) < 2:
            await message.reply_text("Geen data")
            return
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        data = data[['Open','High','Low','Close']].apply(pd.to_numeric, errors='coerce').dropna()

        info = yf.Ticker(ticker).fast_info
        current = getattr(info, 'last_price', None) or data['Close'].iloc[-1]
        prev = getattr(info, 'previous_close', None) or data['Close'].iloc[-2]
        change = current - prev
        pct = (change / prev * 100) if prev else 0
        sign = "+" if change >= 0 else ""

        buf = io.BytesIO()
        mpf.plot(data, type='candle', style=s, title=f"{ticker} • {interval} • {period}",
                 volume=False, figsize=(12,8), savefig=dict(fname=buf, dpi=130, bbox_inches='tight'))
        buf.seek(0)

        caption = f"<b>{ticker}</b>\nPrijs: <b>{current:.2f}</b>\n{sign}{change:.2f} ({sign}{pct:.2f}%)\n{interval} | {period}"
        kb = make_keyboard(ticker, interval, period)

        if edit_query:
            await edit_query.edit_message_media(InputMediaPhoto(buf, caption=caption, parse_mode=ParseMode.HTML), reply_markup=kb)
        else:
            await message.reply_photo(buf, caption=caption, parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception as e:
        print("Chart error:", e)
        if not edit_query:
            await message.reply_text("Chart mislukt")

async def alert_checker(app):
    await asyncio.sleep(60)
    while True:
        try:
            changed = False
            for chat_id, lst in list(alerts.items()):
                for alert in lst[:]:
                    try:
                        price = yf.Ticker(alert["ticker"]).fast_info.last_price
                        if price is None:
                            continue
                        hit = (alert["above"] and price >= alert["price"]) or (not alert["above"] and price <= alert["price"])
                        if hit:
                            d = "boven" if alert["above"] else "onder"
                            await app.bot.send_message(chat_id, f"🚨 {alert['ticker']} {d} {alert['price']} (nu {price:.2f})")
                            lst.remove(alert)
                            changed = True
                    except:
                        pass
            if changed:
                save_alerts()
        except Exception as e:
            print("Checker error:", e)
        await asyncio.sleep(300)

def main():
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("chart", chart_command))
    application.add_handler(CommandHandler("alert", alert_command))
    application.add_handler(CommandHandler("alerts", alerts_command))
    application.add_handler(CommandHandler("delalert", delalert_command))
    application.add_handler(CommandHandler("backup", backup_command))
    application.add_handler(CommandHandler("restore", restore_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_restore_message))
    application.add_handler(CallbackQueryHandler(button_handler))

    async def post_init(app):
        asyncio.create_task(alert_checker(app))
    application.post_init = post_init

    print("Bot starting...")
    application.run_polling()

if __name__ == "__main__":
    main()
