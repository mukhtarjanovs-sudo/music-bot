import asyncio
import os
import secrets
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
import yt_dlp

# Yangi bot ochganingizdan keyin tokenni shu yerga qo'ying:
TOKEN = os.getenv("BOT_TOKEN", "YANGI_TOKENINGIZNI_BU_YERGA_QOYING")

bot = Bot(token=TOKEN)
dp = Dispatcher()

SEARCH_CACHE: dict[str, list[dict]] = {}
MAX_CACHE = 300


def fmt_duration(sec) -> str:
    if not sec:
        return "0:00"
    sec = int(sec)
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def search_songs(query: str, limit: int = 10) -> list[dict]:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        entries = info.get("entries") or []
        results = []
        for e in entries:
            url = e.get("url") or e.get("webpage_url")
            if not url:
                continue
            if not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={url}"
            results.append({
                "title": e.get("title") or "Noma'lum qo‘shiq",
                "uploader": e.get("uploader") or e.get("channel") or "",
                "duration": e.get("duration") or 0,
                "url": url,
            })
        return results


def download_by_url(url: str) -> tuple[str, str, str, int]:
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": "%(id)s_%(epoch)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        title = info.get("title") or "Musiqa"
        performer = info.get("artist") or info.get("uploader") or ""
        duration = int(info.get("duration") or 0)
        return filename, title, performer, duration


@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    await message.answer(
        "🎵 Salom! Menga qo‘shiq yoki ijrochi nomini yozing — barcha mos variantlarni ro‘yxat qilib chiqaraman."
    )


@dp.message(Command("help"))
async def help_cmd(message: types.Message):
    await message.answer(
        "Qo‘shiq nomini yozib yuboring (masalan: Ey yor). Chiqqan 1–10 raqamli tugmalardan birini bosing — bot musiqani yuklab yuboradi."
    )


@dp.message(F.text)
async def handle_search(message: types.Message):
    query = message.text.strip()
    if not query or query.startswith("/"):
        return

    wait_msg = await message.answer("🔍 Qidirilmoqda...")
    try:
        results = await asyncio.to_thread(search_songs, query, 10)
        if not results:
            await wait_msg.edit_text("Hech narsa topilmadi. Boshqacha yozib ko‘ring.")
            return

        search_id = secrets.token_hex(4)
        if len(SEARCH_CACHE) >= MAX_CACHE:
            SEARCH_CACHE.pop(next(iter(SEARCH_CACHE)))
        SEARCH_CACHE[search_id] = results

        lines = [f"🎧 Natijalar: «{query}»\n"]
        kb = InlineKeyboardBuilder()
        for idx, item in enumerate(results, start=1):
            dur = fmt_duration(item["duration"])
            lines.append(f"{idx}. {item['title']} ({dur})")
            kb.button(text=str(idx), callback_data=f"pick:{search_id}:{idx - 1}")

        kb.adjust(5)
        await wait_msg.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    except Exception as e:
        await wait_msg.edit_text(f"Qidiruvda xatolik: {e}")


@dp.callback_query(F.data.startswith("pick:"))
async def handle_pick(call: types.CallbackQuery):
    parts = call.data.split(":")
    if len(parts) != 3:
        await call.answer("Noto‘g‘ri tugma.", show_alert=True)
        return

    _, search_id, idx_str = parts
    results = SEARCH_CACHE.get(search_id)
    if not results:
        await call.answer("Ro‘yxat eskirgan. Qo‘shiq nomini qaytadan yozing.", show_alert=True)
        return

    idx = int(idx_str)
    if idx < 0 or idx >= len(results):
        await call.answer("Topilmadi.", show_alert=True)
        return

    item = results[idx]
    await call.answer("⏳ Yuklanmoqda...")
    status_msg = await call.message.answer(f"⏳ Yuklanmoqda: {item['title']}...")

    file_path = None
    try:
        file_path, title, performer, duration = await asyncio.to_thread(download_by_url, item["url"])
        audio = types.FSInputFile(file_path)
        await call.message.answer_audio(
            audio=audio,
            title=title,
            performer=performer or None,
            duration=duration or None,
        )
        await status_msg.delete()
    except Exception as e:
        await status_msg.edit_text(f"Yuklashda xatolik: {e}")
    finally:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)


async def main():
    print("Bot ishga tushdi!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
