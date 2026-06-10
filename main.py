import logging
import os
import re
import json
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)
import google.generativeai as genai

# ─── SOZLAMALAR ───────────────────────────────────────────────────────────────
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "5852724831"))

# Gemini sozlash
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel("gemini-1.5-flash")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ─── MA'LUMOTLAR (xotirada saqlanadi) ─────────────────────────────────────────
# { "test_id": { "answers": "ABCD...", "subject": "matematika", "count": 4, "created": "...", "results": [] } }
active_tests: dict = {}

# ─── USTOZ HAQIDA ─────────────────────────────────────────────────────────────
ABOUT_TEXT = """
👨‍🏫 *Reyimboyev Dilshod*

📚 *Mutaxassislik:* Matematika va Fizika
⭐ *Tajriba:* 5 yil
🎂 *Yosh:* 26

🏫 *Ish joyi:* Intellectual Progress School (xususiy maktab)

📞 *Telefon:* +998 77-960-11-02
📱 *Telegram:* @dilshodshuhratovich

💡 _Matematika va fizikani chuqur o'rganmoqchimisiz? Bog'laning!_
"""

COURSES_TEXT = """
📖 *Kurslar*

➊ *Matematika kursi*
   • Maktab dasturi (5-11 sinf)
   • Olimpiada matematikasi
   • DTM/SAT tayyorlov

➋ *Fizika kursi*
   • Maktab dasturi (7-11 sinf)
   • Olimpiada fizikasi
   • DTM tayyorlov

📞 Batafsil ma'lumot uchun:
👉 @dilshodshuhratovich
👉 +998 77-960-11-02
"""

HELP_TEXT = """
🤖 *Bot imkoniyatlari:*

👤 /about — Ustoz haqida
📚 /courses — Kurslar haqida
📊 /results — Faol testlar
❓ /help — Yordam

*Test topshirish:*
Javoblarni istalgan formatda yuboring, bot o'zi tushunadi:
• `ABCDBA`
• `1-a 2-b 3-c`
• `3*abcdef`
• `1a2b3c4d`

*Savollaringiz bo'lsa — to'g'ridan-to'g'ri yozing, AI javob beradi!* 🧠
"""

# ─── YORDAMCHI FUNKSIYALAR ────────────────────────────────────────────────────

def parse_answers_with_ai_sync(text: str) -> dict | None:
    """Gemini yordamida javoblarni har qanday formatdan parse qiladi."""
    prompt = f"""
Quyidagi matndagi test javoblarini tahlil qil.
Matn: "{text}"

Agar bu test javobi bo'lsa, quyidagi JSON formatda qaytар:
{{
  "is_test": true,
  "test_id": "agar test raqami/kodi bo'lsa (masalan 3* yoki test1 yoki yo'q bo'lsa null)",
  "answers": "FAQAT javob harflari ketma-ket (A,B,C,D yoki a,b,c,d), masalan: ABCDB"
}}

Agar test javobi bo'lmasa:
{{"is_test": false}}

Misollar:
- "ABCDBA" → {{"is_test": true, "test_id": null, "answers": "ABCDBA"}}
- "3*ababdc" → {{"is_test": true, "test_id": "3", "answers": "ABABDC"}}
- "1-a 2-c 3-d" → {{"is_test": true, "test_id": null, "answers": "ACD"}}
- "1a2b3c4d" → {{"is_test": true, "test_id": null, "answers": "ABCD"}}
- "salom qalaysiz" → {{"is_test": false}}

FAQAT JSON qaytар, boshqa hech narsa yozma.
"""
    try:
        response = model.generate_content(prompt)
        raw = response.text.strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        return json.loads(raw)
    except Exception as e:
        logger.error(f"AI parse xatosi: {e}")
        return None


async def ask_gemini(question: str) -> str:
    """Gemini dan savol-javob."""
    try:
        prompt = f"""Sen matematika va fizika bo'yicha tajribali o'qituvchisan.
O'zbek tilida qisqa va aniq javob ber.
Savol: {question}"""
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        logger.error(f"Gemini xatosi: {e}")
        return "Uzr, hozir javob bera olmadim. Keyinroq urinib ko'ring."


def check_answers(user_answers: str, correct_answers: str) -> dict:
    """Javoblarni tekshirish va natija hisoblash."""
    user = user_answers.upper()
    correct = correct_answers.upper()
    total = len(correct)
    right = 0
    details = []

    for i in range(min(len(user), len(correct))):
        is_right = user[i] == correct[i]
        if is_right:
            right += 1
        details.append({
            "num": i + 1,
            "user": user[i] if i < len(user) else "?",
            "correct": correct[i],
            "ok": is_right
        })

    # Javob berilmagan savollar
    for i in range(len(user), len(correct)):
        details.append({
            "num": i + 1,
            "user": "—",
            "correct": correct[i],
            "ok": False
        })

    percent = round((right / total) * 100) if total > 0 else 0
    return {"right": right, "total": total, "percent": percent, "details": details}


def get_grade(percent: int) -> str:
    if percent >= 90:
        return "🏆 A'lo (5)"
    elif percent >= 70:
        return "✅ Yaxshi (4)"
    elif percent >= 50:
        return "⚠️ Qoniqarli (3)"
    else:
        return "❌ Qoniqarsiz (2)"


def format_result(result: dict, name: str, test_id: str) -> str:
    details_text = ""
    for d in result["details"]:
        icon = "✅" if d["ok"] else "❌"
        details_text += f"{icon} {d['num']}-savol: Siz={d['user']} | To'g'ri={d['correct']}\n"

    grade = get_grade(result["percent"])
    return f"""
📊 *Test natijasi*
👤 O'quvchi: {name}
🔢 Test: #{test_id}
━━━━━━━━━━━━━━━━
{details_text}
━━━━━━━━━━━━━━━━
✔️ To'g'ri: {result['right']}/{result['total']}
📈 Foiz: {result['percent']}%
🎓 Baho: {grade}
"""


# ─── COMMAND HANDLERS ─────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("👨‍🏫 Ustoz haqida", callback_data="about"),
         InlineKeyboardButton("📚 Kurslar", callback_data="courses")],
        [InlineKeyboardButton("📊 Natijalar", callback_data="results"),
         InlineKeyboardButton("❓ Yordam", callback_data="help")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🎓 *Dilshod Ustoz boti*\n\n"
        "Salom! Men matematika va fizika testlarini tekshiraman,\n"
        "savollaringizga AI yordamida javob beraman.\n\n"
        "Quyidagi menyudan tanlang 👇",
        parse_mode="Markdown",
        reply_markup=reply_markup
    )


async def about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(ABOUT_TEXT, parse_mode="Markdown")


async def courses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(COURSES_TEXT, parse_mode="Markdown")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")


async def results_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not active_tests:
        await update.message.reply_text("📭 Hozircha faol test yo'q.")
        return

    text = "📊 *Faol testlar:*\n\n"
    for tid, tdata in active_tests.items():
        text += f"🔢 Test #{tid} — {len(tdata.get('results', []))} ta natija\n"
    await update.message.reply_text(text, parse_mode="Markdown")


# ─── ADMIN BUYRUQLARI ─────────────────────────────────────────────────────────

async def set_test(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin test kalitini kiritadi: /settest 3 ABCDBAC"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Bu buyruq faqat admin uchun!")
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "📝 *Foydalanish:*\n`/settest [test_raqami] [javoblar]`\n\n"
            "Misol: `/settest 3 ABCDBAC`",
            parse_mode="Markdown"
        )
        return

    test_id = context.args[0]
    answers = context.args[1].upper()
    subject = " ".join(context.args[2:]) if len(context.args) > 2 else "Umumiy"

    active_tests[test_id] = {
        "answers": answers,
        "subject": subject,
        "count": len(answers),
        "created": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "results": []
    }

    await update.message.reply_text(
        f"✅ *Test #{test_id} saqlandi!*\n\n"
        f"📚 Fan: {subject}\n"
        f"🔢 Savollar soni: {len(answers)}\n"
        f"🗝 Kalit: `{answers}`",
        parse_mode="Markdown"
    )


async def get_test_results(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin test natijalarini ko'radi: /testresults 3"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Bu buyruq faqat admin uchun!")
        return

    if not context.args:
        await update.message.reply_text(
            "📝 *Foydalanish:*\n`/testresults [test_raqami]`",
            parse_mode="Markdown"
        )
        return

    test_id = context.args[0]
    if test_id not in active_tests:
        await update.message.reply_text(f"❌ Test #{test_id} topilmadi!")
        return

    test = active_tests[test_id]
    results = test.get("results", [])

    if not results:
        await update.message.reply_text(f"📭 Test #{test_id} uchun hali natija yo'q.")
        return

    text = f"📊 *Test #{test_id} natijalari:*\n\n"
    for i, r in enumerate(results, 1):
        text += f"{i}. {r['name']} — {r['right']}/{r['total']} ({r['percent']}%) {get_grade(r['percent'])}\n"

    await update.message.reply_text(text, parse_mode="Markdown")


async def delete_test(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin testni o'chiradi: /deletetest 3"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Bu buyruq faqat admin uchun!")
        return

    if not context.args:
        await update.message.reply_text("📝 Foydalanish: `/deletetest [test_raqami]`", parse_mode="Markdown")
        return

    test_id = context.args[0]
    if test_id in active_tests:
        del active_tests[test_id]
        await update.message.reply_text(f"🗑 Test #{test_id} o'chirildi.")
    else:
        await update.message.reply_text(f"❌ Test #{test_id} topilmadi!")


async def list_tests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin barcha testlarni ko'radi."""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Bu buyruq faqat admin uchun!")
        return

    if not active_tests:
        await update.message.reply_text("📭 Hozircha hech qanday test yo'q.")
        return

    text = "📋 *Barcha faol testlar:*\n\n"
    for tid, tdata in active_tests.items():
        text += (
            f"🔢 *Test #{tid}*\n"
            f"   📚 Fan: {tdata['subject']}\n"
            f"   🔑 Kalit: `{tdata['answers']}`\n"
            f"   📊 Natijalar: {len(tdata.get('results', []))} ta\n"
            f"   🕐 Yaratilgan: {tdata['created']}\n\n"
        )
    await update.message.reply_text(text, parse_mode="Markdown")


# ─── ASOSIY XABAR HANDLER ─────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    text = update.message.text.strip()
    user = update.effective_user
    user_name = user.full_name or user.username or "O'quvchi"
    chat_type = update.message.chat.type

    # Guruhda faqat mention yoki javob yozilganda ishlaydi (yoki test javobi)
    bot_username = context.bot.username
    is_mentioned = f"@{bot_username}" in text
    is_reply_to_bot = (
        update.message.reply_to_message and
        update.message.reply_to_message.from_user.id == context.bot.id
    )

    # Guruhda bo'lsa
    if chat_type in ["group", "supergroup"]:
        if is_mentioned:
            text = text.replace(f"@{bot_username}", "").strip()
        elif not is_reply_to_bot:
            # Guruhda mention/reply bo'lmasa — faqat test javobini tekshir
            parsed = parse_answers_with_ai_sync(text)
            if not parsed or not parsed.get("is_test"):
                return  # guruhda oddiy xabarga javob berma

    # ── TEST JAVOBINI TEKSHIRISH ──
    parsed = parse_answers_with_ai_sync(text)

    if parsed and parsed.get("is_test"):
        test_id = parsed.get("test_id")
        user_answers = parsed.get("answers", "").upper()

        # Test ID aniqlanmagan bo'lsa — oxirgi yaratilgan testni olish
        if not test_id or test_id not in active_tests:
            if active_tests:
                test_id = list(active_tests.keys())[-1]
            else:
                await update.message.reply_text(
                    "⚠️ Hozirda faol test yo'q.\n"
                    "Ustoz test kalitini kiritgach, javob yuboring."
                )
                return

        if test_id not in active_tests:
            await update.message.reply_text(f"❌ Test #{test_id} topilmadi!")
            return

        test = active_tests[test_id]
        correct = test["answers"]
        result = check_answers(user_answers, correct)

        # Natijani saqlash
        active_tests[test_id]["results"].append({
            "name": user_name,
            "user_id": user.id,
            "answers": user_answers,
            "right": result["right"],
            "total": result["total"],
            "percent": result["percent"],
            "time": datetime.now().strftime("%d.%m.%Y %H:%M")
        })

        result_text = format_result(result, user_name, test_id)
        await update.message.reply_text(result_text, parse_mode="Markdown")

        # Adminga ham xabar yuborish
        try:
            admin_text = (
                f"📬 *Yangi natija keldi!*\n\n"
                f"👤 {user_name} (@{user.username or '—'})\n"
                f"🔢 Test #{test_id}\n"
                f"✔️ {result['right']}/{result['total']} — {result['percent']}%\n"
                f"{get_grade(result['percent'])}"
            )
            await context.bot.send_message(ADMIN_ID, admin_text, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Admin xabar yuborishda xato: {e}")
        return

    # ── AI SAVOL-JAVOB ──
    thinking_msg = await update.message.reply_text("🤔 O'ylamoqda...")
    answer = await ask_gemini(text)
    await thinking_msg.delete()
    await update.message.reply_text(answer)


# ─── INLINE TUGMALAR ──────────────────────────────────────────────────────────

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "about":
        await query.message.reply_text(ABOUT_TEXT, parse_mode="Markdown")
    elif query.data == "courses":
        await query.message.reply_text(COURSES_TEXT, parse_mode="Markdown")
    elif query.data == "results":
        if not active_tests:
            await query.message.reply_text("📭 Hozircha faol test yo'q.")
        else:
            text = "📊 *Faol testlar:*\n\n"
            for tid, tdata in active_tests.items():
                text += f"🔢 Test #{tid} — {len(tdata.get('results', []))} ta natija\n"
            await query.message.reply_text(text, parse_mode="Markdown")
    elif query.data == "help":
        await query.message.reply_text(HELP_TEXT, parse_mode="Markdown")


# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Buyruqlar
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("about", about))
    app.add_handler(CommandHandler("courses", courses))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("results", results_cmd))

    # Admin buyruqlari
    app.add_handler(CommandHandler("settest", set_test))
    app.add_handler(CommandHandler("testresults", get_test_results))
    app.add_handler(CommandHandler("deletetest", delete_test))
    app.add_handler(CommandHandler("listtests", list_tests))

    # Inline tugmalar
    app.add_handler(CallbackQueryHandler(button_callback))

    # Xabarlar
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot ishga tushdi! ✅")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
