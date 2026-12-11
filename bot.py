import asyncio
import os
import secrets
import shutil
import tempfile
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
import yt_dlp

TOKEN = os.getenv("BOT_TOKEN", "YANGI_TOKENINGIZNI_BU_YERGA_QOYING")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()
COOKIE_PATH = "/tmp/yt_cookies.txt" if os.path.isdir("/tmp") else "yt_cookies.txt"

if YT_COOKIES:
    with open(COOKIE_PATH, "w", encoding="utf-8") as f:
        f.write(YT_COOKIES + "\n")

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


def _base_ydl_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
    }
    if YT_COOKIES and os.path.exists(COOKIE_PATH):
        opts["cookiefile"] = COOKIE_PATH
    return opts


def _extract_entries(search_prefix: str, query: str, limit: int) -> list[dict]:
    opts = {
        **_base_ydl_opts(),
        "extract_flat": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"{search_prefix}{limit}:{query}", download=False)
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


def search_songs(query: str, limit: int = 10) -> list[dict]:
    try:
        results = _extract_entries("ytsearch", query, limit)
        if results:
            return results
    except Exception:
        pass
    return _extract_entries("scsearch", query, limit)


def _download_target(target_url: str) -> tuple[str, str, str, str, int]:
    tmp_dir = tempfile.mkdtemp(prefix="dl_")
    opts = {
        **_base_ydl_opts(),
        "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio",
        "outtmpl": os.path.join(tmp_dir, "%(id)s.%(ext)s"),
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target_url, download=True)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]

            file_path = None
            req_dls = info.get("requested_downloads") or []
            if req_dls and req_dls[0].get("filepath") and os.path.exists(req_dls[0]["filepath"]):
                file_path = req_dls[0]["filepath"]
            else:
                files = [
                    os.path.join(tmp_dir, name)
                    for name in os.listdir(tmp_dir)
                    if not name.endswith(".part")
                ]
                if files:
                    file_path = files[0]

            if not file_path or not os.path.exists(file_path):
                raise FileNotFoundError("Audio fayl saqlanmadi.")

            title = info.get("title") or "Musiqa"
            performer = info.get("artist") or info.get("uploader") or ""
            duration = int(info.get("duration") or 0)
            return tmp_dir, file_path, title, performer, duration
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def download_by_url(url: str, title_hint: str = "") -> tuple[str, str, str, str, int]:
    try:
        return _download_target(url)
    except Exception as yt_err:
        is_youtube = "youtube.com" in url or "youtu.be" in url
        if is_youtube and title_hint:
            try:
                return _download_target(f"scsearch1:{title_hint}")
            except Exception:
                pass
        raise yt_err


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

    tmp_dir = None
    try:
        tmp_dir, file_path, title, performer, duration = await asyncio.to_thread(
            download_by_url, item["url"], item["title"]
        )
        size_mb = os.path.getsize(file_path) / (1024 * 1024)
        if size_mb > 49.5:
            await status_msg.edit_text(
                f"Fayl hajmi juda katta ({size_mb:.1f} MB). Telegram botlar 50 MB gacha audio yubora oladi."
            )
            return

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
        if tmp_dir and os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)


async def main():
    print("Bot ishga tushdi!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
