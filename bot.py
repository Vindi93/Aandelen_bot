import io
import os
import pandas as pd
import yfinance as yf
import mplfinance as mpf
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from telegram.constants import ParseMode

BOT_TOKEN = os.getenv("BOT_TOKEN")

mc = mpf.make_marketcolors(up='#26a69a', down='#ef5350', inherit=True)
s = mpf.make_mpf_style(base_mpf_style='nightclouds', marketcolors=mc, gridstyle='-', y_on_right=False)

INTERVALS = ["1d", "1wk", "1mo"]
PERIODS = ["1mo", "3mo", "6mo", "1y", "2y", "5y"]

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Welkom!\n\nGebruik: /chart TICKER\n"
        "Voorbeeld: /chart AAPL of /chart ASML.AS"
    )

async def chart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Gebruik: /chart TICKER")
        return
    ticker = context.args[0].upper()
    interval = context.args[1].lower() if len(context.args) > 1 else "1d"
    period = context.args[2].lower() if len(context.args) > 2 else "6mo"
    
    context.user_data["command_message_id"] = update.message.message_id
    context.user_data["command_chat_id"] = update.message.chat_id
    
    await generate_chart(update, ticker, interval, period, edit=False, context=context)

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        if query.data.startswith("set_"):
            parts = query.data.split("_")
            if len(parts) == 4:
                ticker = parts[1]
                interval = parts[2]
                period = parts[3]
                await generate_chart(query, ticker, interval, period, edit=True)
    except Exception as e:
        print(f"Button error: {e}")

def make_keyboard(ticker: str, current_interval: str, current_period: str):
    interval_row = []
    for iv in INTERVALS:
        label = f"[{iv.upper()}]" if iv == current_interval else iv.upper()
        interval_row.append(InlineKeyboardButton(label, callback_data=f"set_{ticker}_{iv}_{current_period}"))

    period_rows = []
    row = []
    for p in PERIODS:
        label = f"[{p.upper()}]" if p == current_period else p.upper()
        row.append(InlineKeyboardButton(label, callback_data=f"set_{ticker}_{current_interval}_{p}"))
        if len(row) == 3:
            period_rows.append(row)
            row = []
    if row:
        period_rows.append(row)

    return InlineKeyboardMarkup([interval_row] + period_rows)

async def generate_chart(update_or_query, ticker: str, interval: str, period: str, edit: bool = False, context=None):
    if interval not in INTERVALS:
        interval = "1d"
    if period not in PERIODS:
        period = "6mo"

    status_message = None
    message = update_or_query.message

    if not edit:
        status_message = await message.reply_text("Chart wordt gegenereerd...")

    try:
        data = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=True)

        if data.empty or len(data) < 2:
            raise ValueError("Geen data")

        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)

        data = data[['Open', 'High', 'Low', 'Close']].apply(pd.to_numeric, errors='coerce').dropna()
        if len(data) < 2:
            raise ValueError("Te weinig data")

        info = yf.Ticker(ticker).info
        current = info.get("regularMarketPrice") or float(data["Close"].iloc[-1])
        prev = info.get("previousClose") or float(data["Close"].iloc[-2])
        change = current - prev
        pct = (change / prev * 100) if prev else 0
        sign = "+" if change >= 0 else ""

        buf = io.BytesIO()
        mpf.plot(
            data, type="candle", style=s,
            title=f"{ticker}  •  {interval}  •  {period}",
            ylabel="Prijs", volume=False,
            figsize=(12, 8),
            savefig=dict(fname=buf, format="png", dpi=140, bbox_inches="tight")
        )
        buf.seek(0)

        caption = (
            f"<b>{ticker}</b>\n"
            f"Prijs: <b>{current:.2f}</b>\n"
            f"Verandering: {sign}{change:.2f} ({sign}{pct:.2f}%)\n"
            f"Candles: {interval} | Periode: {period}"
        )

        reply_markup = make_keyboard(ticker, interval, period)

        if edit:
            try:
                media = InputMediaPhoto(media=buf, caption=caption, parse_mode=ParseMode.HTML)
                await update_or_query.edit_message_media(media=media, reply_markup=reply_markup)
            except Exception as edit_err:
                print(f"Edit failed, sending new message: {edit_err}")
                await update_or_query.message.reply_photo(
                    photo=buf,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=reply_markup
                )
        else:
            await message.reply_photo(
                photo=buf,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup
            )

        # Verwijder statusbericht
        if status_message:
            try:
                await status_message.delete()
            except:
                pass

        # Verwijder origineel commando
        if context and "command_message_id" in context.user_data:
            try:
                await context.bot.delete_message(
                    chat_id=context.user_data["command_chat_id"],
                    message_id=context.user_data["command_message_id"]
                )
            except:
                pass
            context.user_data.pop("command_message_id", None)
            context.user_data.pop("command_chat_id", None)

    except Exception as e:
        print(f"Chart error: {e}")
        if "Message is not modified" in str(e):
            if status_message:
                try:
                    await status_message.delete()
                except:
                    pass
            return

        if not edit:
            await message.reply_text(f"Kon geen chart laden voor {ticker}")
        if status_message:
            try:
                await status_message.delete()
            except:
                pass

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN ontbreekt!")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("chart", chart_command))
    app.add_handler(CallbackQueryHandler(button_handler))
    print("Bot is gestart...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()