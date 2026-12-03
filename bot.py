import io
import os
import json
import asyncio
import pandas as pd
import yfinance as yf
import mplfinance as mpf
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from telegram.constants import ParseMode

BOT_TOKEN = os.getenv("BOT_TOKEN")
ALERTS_FILE = "alerts.json"

mc = mpf.make_marketcolors(up='#26a69a', down='#ef5350', inherit=True)
s = mpf.make_mpf_style(base_mpf_style='nightclouds', marketcolors=mc, gridstyle='-', y_on_right=False)

INTERVALS = ["1d", "1wk", "1mo"]
PERIODS = ["1mo", "3mo", "6mo", "1y", "2y", "5y"]

# Alerts laden
def load_alerts():
    if os.path.exists(ALERTS_FILE):
        try:
            with open(ALERTS_FILE, "r") as f:
                data = json.load(f)
                return {int(k): v for k, v in data.items()}
        except:
            return {}
    return {}

def save_alerts():
    with open(ALERTS_FILE, "w") as f:
        json.dump(alerts, f)

alerts = load_alerts()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Welkom!\n"
        "/chart AAPL\n"
        "/alert AAPL 180\n"
        "/alerts\n"
        "/delalert AAPL"
    )

async def chart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Gebruik: /chart TICKER")
        return
    ticker = context.args[0].upper()
    await send_chart(update.message, ticker, "1d", "6mo")

async def alert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2:
        await update.message.reply_text("Gebruik: /alert TICKER PRIJS\nVoorbeeld: /alert AAPL 180")
        return
    ticker = context.args[0].upper()
    try:
        target = float(context.args[1].replace(",", "."))
    except:
        await update.message.reply_text("Ongeldige prijs.")
        return

    chat_id = update.effective_chat.id
    if chat_id not in alerts:
        alerts[chat_id] = []

    try:
        info = yf.Ticker(ticker).fast_info
        current = info.last_price
        above = target > current if current else True
    except:
        above = True

    alerts[chat_id].append({"ticker": ticker, "price": target, "above": above})
    save_alerts()
    direction = "boven" if above else "onder"
    await update.message.reply_text(f"Alert gezet: {ticker} {direction} {target}")

async def alerts_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_alerts = alerts.get(chat_id, [])
    if not user_alerts:
        await update.message.reply_text("Geen actieve alerts.")
        return
    text = "Jouw alerts:\n"
    for a in user_alerts:
        direction = "boven" if a["above"] else "onder"
        text += f"• {a['ticker']} {direction} {a['price']}\n"
    await update.message.reply_text(text)

async def delalert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Gebruik: /delalert TICKER")
        return
    ticker = context.args[0].upper()
    chat_id = update.effective_chat.id
    if chat_id in alerts:
        alerts[chat_id] = [a for a in alerts[chat_id] if a["ticker"] != ticker]
        save_alerts()
    await update.message.reply_text(f"Alerts voor {ticker} verwijderd.")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("set_"):
        return
    try:
        _, ticker, interval, period = query.data.split("_")
        await send_chart(query.message, ticker, interval, period, edit_query=query)
    except Exception as e:
        print("Button error:", e)

def make_keyboard(ticker, interval, period):
    row1 = []
    for iv in INTERVALS:
        text = f"[{iv.upper()}]" if iv == interval else iv.upper()
        row1.append(InlineKeyboardButton(text, callback_data=f"set_{ticker}_{iv}_{period}"))
    rows = [row1]
    row = []
    for p in PERIODS:
        text = f"[{p.upper()}]" if p == period else p.upper()
        row.append(InlineKeyboardButton(text, callback_data=f"set_{ticker}_{interval}_{p}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)

async def send_chart(message, ticker, interval, period, edit_query=None):
    try:
        data = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=True)
        if data.empty:
            await message.reply_text(f"Geen data voor {ticker}")
            return

        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        data = data[['Open', 'High', 'Low', 'Close']].apply(pd.to_numeric, errors='coerce').dropna()

        if len(data) < 2:
            await message.reply_text("Te weinig data")
            return

        info = yf.Ticker(ticker).fast_info
        current = info.last_price or data['Close'].iloc[-1]
        prev = info.previous_close or data['Close'].iloc[-2]
        change = current - prev
        pct = (change / prev * 100) if prev else 0
        sign = "+" if change >= 0 else ""

        buf = io.BytesIO()
        mpf.plot(data, type='candle', style=s, title=f"{ticker} • {interval} • {period}",
                 ylabel='Prijs', volume=False, figsize=(12, 8),
                 savefig=dict(fname=buf, dpi=130, bbox_inches='tight'))
        buf.seek(0)

        caption = (f"<b>{ticker}</b>\n"
                   f"Prijs: <b>{current:.2f}</b>\n"
                   f"Verandering: {sign}{change:.2f} ({sign}{pct:.2f}%)\n"
                   f"{interval} | {period}")

        keyboard = make_keyboard(ticker, interval, period)

        if edit_query:
            media = InputMediaPhoto(buf, caption=caption, parse_mode=ParseMode.HTML)
            await edit_query.edit_message_media(media=media, reply_markup=keyboard)
        else:
            await message.reply_photo(photo=buf, caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)

    except Exception as e:
        print("Chart error:", e)
        if not edit_query:
            await message.reply_text("Er ging iets mis bij het maken van de chart.")

async def check_alerts(application: Application):
    await asyncio.sleep(30)
    while True:
        try:
            for chat_id, user_alerts in list(alerts.items()):
                to_remove = []
                for alert in user_alerts:
                    try:
                        info = yf.Ticker(alert["ticker"]).fast_info
                        current = info.last_price
                        if current is None:
                            continue
                        triggered = (alert["above"] and current >= alert["price"]) or (not alert["above"] and current <= alert["price"])
                        if triggered:
                            direction = "boven" if alert["above"] else "onder"
                            await application.bot.send_message(
                                chat_id=chat_id,
                                text=f"🚨 {alert['ticker']} is {direction} {alert['price']} (nu {current:.2f})"
                            )
                            to_remove.append(alert)
                    except Exception as e:
                        print(f"Check error {alert['ticker']}: {e}")
                for a in to_remove:
                    user_alerts.remove(a)
                if to_remove:
                    save_alerts()
        except Exception as e:
            print("Alert loop error:", e)
        await asyncio.sleep(300)

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("chart", chart_command))
    app.add_handler(CommandHandler("alert", alert_command))
    app.add_handler(CommandHandler("alerts", alerts_command))
    app.add_handler(CommandHandler("delalert", delalert_command))
    app.add_handler(CallbackQueryHandler(button_handler))

    loop = asyncio.get_event_loop()
    loop.create_task(check_alerts(app))

    print("Bot is gestart...")
    app.run_polling()

if __name__ == "__main__":
    main()
Belangrijk
Alerts worden opgeslagen in alerts.json.
Op Railway is het bestandssysteem tijdelijk. Bij een nieuwe deploy verdwijnt het bestand soms.
Op een Raspberry Pi blijft het permanent staan.
Upload deze versie en test het.




