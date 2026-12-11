
import asyncio
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
import yt_dlp

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message, CallbackQuery, FSInputFile,
    InlineKeyboardMarkup, InlineKeyboardButton,
    InputMediaPhoto, InputMediaVideo
)

# ================ SOZLAMALAR ================

BOT_TOKEN = os.getenv("BOT_TOKEN")
JAMENDO_CLIENT_ID = os.getenv("JAMENDO_CLIENT_ID")

MAX_FILE_SIZE = 45 * 1024 * 1024
MAX_MEDIA = 10
MAX_CONCURRENT = 3

dp = Dispatcher()
semaphore = asyncio.Semaphore(MAX_CONCURRENT)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Qidirilgan musiqa natijalari
music_results = {}


# ================ INSTAGRAM ================

def valid_instagram_url(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        return (
            parsed.scheme in ("https", "http")
            and host in (
                "instagram.com",
                "www.instagram.com",
                "m.instagram.com",
                "instagr.am",
                "www.instagr.am"
            )
        )
    except Exception:
        return False


def download_instagram(url, folder):
    options = {
        "outtmpl": str(Path(folder) / "%(autonumber)03d.%(ext)s"),
        "format": "best",
        "noplaylist": False,
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
        "max_filesize": MAX_FILE_SIZE,
        "restrictfilenames": True,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    allowed = {".mp4", ".m4v", ".mov", ".jpg", ".jpeg", ".png"}

    files = sorted(
        p for p in Path(folder).iterdir()
        if p.is_file() and p.suffix.lower() in allowed
    )

    if not files:
        raise ValueError("Media topilmadi.")

    if len(files) > MAX_MEDIA:
        files = files[:MAX_MEDIA]

    for file in files:
        if file.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("Fayl hajmi juda katta.")

    return files


async def send_instagram_media(message, files):
    media = []

    for file in files:
        item = FSInputFile(file)

        if file.suffix.lower() in (".jpg", ".jpeg", ".png"):
            media.append(InputMediaPhoto(media=item))
        else:
            media.append(InputMediaVideo(media=item))

    if len(media) == 1:
        item = media[0]

        if isinstance(item, InputMediaPhoto):
            await message.answer_photo(item.media)
        else:
            await message.answer_video(item.media)

    else:
        # Telegram media group: 2-10 ta fayl
        for start in range(0, len(media), 10):
            batch = media[start:start + 10]

            if len(batch) == 1:
                item = batch[0]
                if isinstance(item, InputMediaPhoto):
                    await message.answer_photo(item.media)
                else:
                    await message.answer_video(item.media)
            else:
                await message.answer_media_group(media=batch)


# ================ JAMENDO MUSIC ================

async def search_music(query):
    url = "https://api.jamendo.com/v3.0/tracks/"

    params = {
        "client_id": JAMENDO_CLIENT_ID,
        "format": "json",
        "search": query,
        "limit": 8,
        "audioformat": "mp32",
        "audiodlformat": "mp32",
        "include": "musicinfo",
        "type": "single albumtrack",
    }

    timeout = aiohttp.ClientTimeout(total=25)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

    if data.get("headers", {}).get("status") != "success":
        raise ValueError("Musiqa katalogidan javob olinmadi.")

    return data.get("results", [])


def music_keyboard(tracks):
    rows = []

    for index, track in enumerate(tracks):
        title = track.get("name", "Noma'lum")
        artist = track.get("artist_name", "Noma'lum")

        rows.append([
            InlineKeyboardButton(
                text=f"🎵 {title[:24]} — {artist[:18]}",
                callback_data=f"music:{index}"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def download_music(track, folder):
    download_url = track.get("audiodownload")

    if not track.get("audiodownload_allowed") or not download_url:
        raise ValueError("Bu trekni yuklab olishga ruxsat berilmagan.")

    path = Path(folder) / "music.mp3"

    timeout = aiohttp.ClientTimeout(total=120)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(download_url) as response:
            response.raise_for_status()

            content_type = response.headers.get("Content-Type", "")

            if "text/html" in content_type.lower():
                raise ValueError("Audio fayl olinmadi.")

            total = 0

            with open(path, "wb") as output:
                async for chunk in response.content.iter_chunked(65536):
                    total += len(chunk)

                    if total > MAX_FILE_SIZE:
                        raise ValueError("Audio fayl juda katta.")

                    output.write(chunk)

    if not path.exists() or path.stat().st_size == 0:
        raise ValueError("Audio fayl bo'sh.")

    return path


# ================ START ================

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "👋 Assalomu alaykum!\n\n"
        "🤖 Universal Downloader botiga xush kelibsiz!\n\n"
        "📸 INSTAGRAM:\n"
        "• Reels\n"
        "• Video\n"
        "• Foto\n"
        "• Carousel\n\n"
        "🎵 MUSIC:\n"
        "• Qo'shiq nomini yozing\n"
        "• Ijrochi nomini yozing\n"
        "• Musiqani qidiring va yuklang\n\n"
        "👇 Havola yoki qo'shiq nomini yuboring."
    )


# ================ INSTAGRAM HANDLER ================

@dp.message(F.text)
async def handle_text(message: Message):
    text = message.text.strip()

    if text.startswith("/"):
        return

    if valid_instagram_url(text):
        status = await message.answer("⏳ Instagram media yuklanmoqda...")

        async with semaphore:
            folder = tempfile.mkdtemp(prefix="insta_")

            try:
                files = await asyncio.to_thread(
                    download_instagram, text, folder
                )

                await status.edit_text("📤 Fayllar yuborilmoqda...")

                await send_instagram_media(message, files)

                await status.delete()

            except Exception as error:
                logger.exception("Instagram error: %s", error)

                await status.edit_text(
                    "❌ Yuklab olish amalga oshmadi.\n\n"
                    "Havolani tekshiring. Profil yopiq yoki "
                    "Instagram yuklashni cheklagan bo'lishi mumkin."
                )

            finally:
                shutil.rmtree(folder, ignore_errors=True)

        return

    # Instagram bo'lmasa, musiqa qidiramiz
    if not JAMENDO_CLIENT_ID:
        await message.answer(
            "⚠️ Musiqa qidirish uchun JAMENDO_CLIENT_ID sozlanmagan."
        )
        return

    status = await message.answer("🔎 Musiqa qidirilmoqda...")

    try:
        tracks = await search_music(text)

        if not tracks:
            await status.edit_text("😔 Hech qanday musiqa topilmadi.")
            return

        user_id = message.from_user.id
        music_results[user_id] = tracks

        await status.edit_text(
            "🎵 Topilgan musiqalar:\n\n"
            "Kerakli qo'shiqni tanlang:",
            reply_markup=music_keyboard(tracks)
        )

    except Exception as error:
        logger.exception("Music search error: %s", error)

        await status.edit_text(
            "❌ Musiqa qidirishda xatolik yuz berdi."
        )


# ================ MUSIC CALLBACK ================

@dp.callback_query(F.data.startswith("music:"))
async def choose_music(callback: CallbackQuery):
    user_id = callback.from_user.id

    tracks = music_results.get(user_id, [])

    try:
        index = int(callback.data.split(":")[1])
        track = tracks[index]
    except (ValueError, IndexError):
        await callback.answer("Natija eskirgan. Qayta qidiring.")
        return

    title = track.get("name", "Noma'lum")
    artist = track.get("artist_name", "Noma'lum")

    allowed = (
        track.get("audiodownload_allowed")
        and track.get("audiodownload")
    )

    if not allowed:
        await callback.answer(
            "Bu trekni yuklab olishga ruxsat yo'q.",
            show_alert=True
        )
        return

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎧 Telegram audio",
                    callback_data=f"get:{index}:audio"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📥 MP3 fayl",
                    callback_data=f"get:{index}:file"
                )
            ]
        ]
    )

    await callback.message.answer(
        f"🎵 {title}\n"
        f"👤 Ijrochi: {artist}\n\n"
        "Qaysi ko'rinishda olmoqchisiz?",
        reply_markup=keyboard
    )

    await callback.answer()


# ================ MUSIC DOWNLOAD ================

@dp.callback_query(F.data.startswith("get:"))
async def get_music(callback: CallbackQuery, bot: Bot):
    user_id = callback.from_user.id

    try:
        _, index_text, mode = callback.data.split(":")
        track = music_results[user_id][int(index_text)]
    except (ValueError, IndexError, KeyError):
        await callback.answer("Natija topilmadi. Qayta qidiring.")
        return

    await callback.answer("Yuklanmoqda...")

    status = await callback.message.answer("⏳ Audio yuklanmoqda...")
    folder = tempfile.mkdtemp(prefix="music_")

    try:
        async with semaphore:
            path = await download_music(track, folder)

            title = track.get("name", "Music")
            artist = track.get("artist_name", "Unknown")

            caption = f"🎵 {title}\n👤 {artist}"

            if mode == "audio":
                await bot.send_audio(
                    chat_id=callback.message.chat.id,
                    audio=FSInputFile(path),
                    title=title[:64],
                    performer=artist[:64],
                    caption=caption
                )
            else:
                await bot.send_document(
                    chat_id=callback.message.chat.id,
                    document=FSInputFile(
                        path, filename="music.mp3"
                    ),
                    caption=caption
                )

        await status.delete()

    except Exception as error:
        logger.exception("Music download error: %s", error)

        await status.edit_text(
            "❌ Audio yuklab olinmadi. Keyinroq urinib ko'ring."
        )

    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ================ MAIN ================

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN kiritilmagan!")

    if not JAMENDO_CLIENT_ID:
        logger.warning("JAMENDO_CLIENT_ID kiritilmagan!")

    bot = Bot(token=BOT_TOKEN)

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
ADMIN_IDS = {6582295962}

def is_admin(user_id):
    return user_id in ADMIN_IDS
export JAMENDO_CLIENT_ID="08ea1ba7"
