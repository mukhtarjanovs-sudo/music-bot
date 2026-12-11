import asyncio
import os
import re
import secrets
import shutil
import tempfile
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from shazamio import Shazam
import yt_dlp

TOKEN = os.getenv("BOT_TOKEN", "YANGI_TOKENINGIZNI_BU_YERGA_QOYING")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()
IG_COOKIES = os.getenv("IG_COOKIES", "").strip()

TMP_ROOT = "/tmp" if os.path.isdir("/tmp") else "."
YT_COOKIE_PATH = os.path.join(TMP_ROOT, "yt_cookies.txt")
IG_COOKIE_PATH = os.path.join(TMP_ROOT, "ig_cookies.txt")

if YT_COOKIES:
    with open(YT_COOKIE_PATH, "w", encoding="utf-8") as f:
        f.write(YT_COOKIES + "\n")

if IG_COOKIES:
    with open(IG_COOKIE_PATH, "w", encoding="utf-8") as f:
        f.write(IG_COOKIES + "\n")

bot = Bot(token=TOKEN)
dp = Dispatcher()

SEARCH_CACHE: dict[str, list[dict]] = {}
MAX_CACHE = 300

IG_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:instagram\.com|instagr\.am)/(?:reel|reels|p|tv|share)/[^\s]+",
    re.IGNORECASE,
)


def fmt_duration(sec) -> str:
    if not sec:
        return "0:00"
    sec = int(sec)
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _base_ydl_opts(is_instagram: bool = False) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
    }
    if is_instagram:
        if IG_COOKIES and os.path.exists(IG_COOKIE_PATH):
            opts["cookiefile"] = IG_COOKIE_PATH
    else:
        if YT_COOKIES and os.path.exists(YT_COOKIE_PATH):
            opts["cookiefile"] = YT_COOKIE_PATH
    return opts


def _extract_entries(search_prefix: str, query: str, limit: int) -> list[dict]:
    opts = {
        **_base_ydl_opts(is_instagram=False),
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


def _find_downloaded_file(tmp_dir: str, info: dict) -> str:
    req_dls = info.get("requested_downloads") or []
    if req_dls and req_dls[0].get("filepath") and os.path.exists(req_dls[0]["filepath"]):
        return req_dls[0]["filepath"]
    files = [
        os.path.join(tmp_dir, name)
        for name in os.listdir(tmp_dir)
        if not name.endswith(".part")
    ]
    if files:
        return files[0]
    raise FileNotFoundError("Fayl saqlanmadi.")


def _download_target(target_url: str) -> tuple[str, str, str, str, int]:
    tmp_dir = tempfile.mkdtemp(prefix="dl_")
    opts = {
        **_base_ydl_opts(is_instagram=False),
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": os.path.join(tmp_dir, "%(id)s.%(ext)s"),
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target_url, download=True)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
            file_path = _find_downloaded_file(tmp_dir, info)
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


def download_instagram_video(url: str) -> tuple[str, str, str]:
    tmp_dir = tempfile.mkdtemp(prefix="ig_")
    opts = {
        **_base_ydl_opts(is_instagram=True),
        "format": "best[ext=mp4]/best",
        "outtmpl": os.path.join(tmp_dir, "%(id)s.%(ext)s"),
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
            file_path = _find_downloaded_file(tmp_dir, info)
            caption = (info.get("title") or info.get("description") or "").strip()
            if len(caption) > 300:
                caption = caption[:297] + "..."
            return tmp_dir, file_path, caption
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


async def recognize_song_file(file_path: str) -> tuple[str, str] | None:
    async with Shazam() as shazam:
        out = await shazam.recognize(file_path)
    track = out.get("track") if isinstance(out, dict) else getattr(out, "track", None)
    if not track:
        return None
    title = track.get("title") if isinstance(track, dict) else getattr(track, "title", None)
    artist = track.get("subtitle") if isinstance(track, dict) else getattr(track, "subtitle", None)
    if not title and not artist:
        return None
    return (artist or "").strip(), (title or "").strip()


async def send_song_results(target_msg: types.Message, status_msg: types.Message, query: str, header_prefix: str = ""):
    results = await asyncio.to_thread(search_songs, query, 10)
    if not results:
        await status_msg.edit_text(f"{header_prefix}Hech narsa topilmadi. Boshqacha yozib ko‘ring.")
        return

    search_id = secrets.token_hex(4)
    if len(SEARCH_CACHE) >= MAX_CACHE:
        SEARCH_CACHE.pop(next(iter(SEARCH_CACHE)))
    SEARCH_CACHE[search_id] = results

    lines = [f"{header_prefix}🎧 Natijalar: «{query}»\n"]
    kb = InlineKeyboardBuilder()
    for idx, item in enumerate(results, start=1):
        dur = fmt_duration(item["duration"])
        lines.append(f"{idx}. {item['title']} ({dur})")
        kb.button(text=str(idx), callback_data=f"pick:{search_id}:{idx - 1}")

    kb.adjust(5)
    await status_msg.edit_text("\n".join(lines), reply_markup=kb.as_markup())


@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    await message.answer(
        "🎵 Salom! Men universal musiqa va video botman:\n"
        "1. Qo‘shiq nomini yozing — barcha variantlarni chiqaraman.\n"
        "2. Ovozli xabar yoki audio tashlang — qo‘shiq va xonandani topib beraman.\n"
        "3. Instagram Reels/video linkini yuboring — videoni yuklab beraman."
    )


@dp.message(Command("help"))
async def help_cmd(message: types.Message):
    await message.answer(
        "• Matn: qo‘shiq yoki ijrochi nomini yozing.\n"
        "• Ovozli xabar / audio: qo‘shiqni tinglatib yuboring, nomini va o‘zini topib beraman.\n"
        "• Instagram link: Reels yoki post havolasini tashlang."
    )


@dp.message(F.voice | F.audio)
async def handle_voice_or_audio(message: types.Message):
    media = message.voice or message.audio
    if not media:
        return

    status_msg = await message.answer("🎧 Qo‘shiq aniqlanmoqda (Shazam)...")
    tmp_dir = tempfile.mkdtemp(prefix="shz_")
    ext = "ogg" if message.voice else "mp3"
    local_path = os.path.join(tmp_dir, f"sample.{ext}")

    try:
        await bot.download(media, destination=local_path)
        found = await recognize_song_file(local_path)
        if not found:
            await status_msg.edit_text(
                "Afsuski, bu ovozdagi qo‘shiqni aniqlay olmadim. Musiqa aniqroq eshitiladigan 5–12 soniyalik ovozli xabar yuborib ko‘ring."
            )
            return

        artist, title = found
        query = f"{artist} - {title}".strip(" -")
        await send_song_results(
            message,
            status_msg,
            query,
            header_prefix=f"✅ Topildi: {query}\n\n",
        )
    except Exception as e:
        await status_msg.edit_text(f"Ovozni aniqlashda xatolik: {e}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@dp.message(F.text)
async def handle_text(message: types.Message):
    text = message.text.strip()
    if not text or text.startswith("/"):
        return

    ig_match = IG_URL_RE.search(text)
    if ig_match:
        ig_url = ig_match.group(0)
        status_msg = await message.answer("⏳ Instagram videosi yuklanmoqda...")
        tmp_dir = None
        try:
            tmp_dir, file_path, caption = await asyncio.to_thread(download_instagram_video, ig_url)
            size_mb = os.path.getsize(file_path) / (1024 * 1024)
            if size_mb > 49.5:
                await status_msg.edit_text(
                    f"Video hajmi juda katta ({size_mb:.1f} MB). Telegram botlar 50 MB gacha video yubora oladi."
                )
                return

            video = types.FSInputFile(file_path)
            await message.answer_video(video=video, caption=caption or None)
            await status_msg.delete()
        except Exception as e:
            await status_msg.edit_text(f"Instagram yuklashda xatolik: {e}")
        finally:
            if tmp_dir and os.path.exists(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)
        return

    wait_msg = await message.answer("🔍 Qidirilmoqda...")
    try:
        await send_song_results(message, wait_msg, text)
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
