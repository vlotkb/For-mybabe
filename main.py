import logging
import re
import os
import time
import random
import asyncio
from io import BytesIO
from pathlib import Path

from dotenv import load_dotenv
import cloudscraper
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN غير موجود في المتغيرات البيئية")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

TEMP_DIR = Path("/tmp/bot_temp")
TEMP_DIR.mkdir(exist_ok=True)

PROXY_LIST_URLS = [
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
]

proxy_list = []
last_proxy_refresh = 0

def refresh_proxies():
    """يجلب البروكسيات فقط عند الحاجة"""
    global proxy_list, last_proxy_refresh
    try:
        scraper_temp = cloudscraper.create_scraper()
        for url in PROXY_LIST_URLS:
            try:
                resp = scraper_temp.get(url, timeout=12)
                if resp.status_code == 200:
                    lines = resp.text.strip().splitlines()
                    proxy_list.extend([line.strip() for line in lines if line.strip() and ":" in line])
            except Exception:
                continue
        proxy_list = list(set(proxy_list))
        random.shuffle(proxy_list)
        last_proxy_refresh = time.time()
        logger.info(f"تم جلب {len(proxy_list)} بروكسي")
    except Exception as e:
        logger.error(f"Proxy refresh error: {e}")

def get_random_proxy():
    global last_proxy_refresh
    # يجلب البروكسيات فقط لو القائمة فاضية أو قديمة
    if not proxy_list or (time.time() - last_proxy_refresh > 3600):
        refresh_proxies()
    if not proxy_list:
        return None
    proxy = random.choice(proxy_list)
    return {
        "http": f"http://{proxy}",
        "https": f"http://{proxy}"
    }

def cleanup_temp_files():
    try:
        if TEMP_DIR.exists():
            for file in TEMP_DIR.glob("*"):
                try:
                    if file.is_file():
                        file.unlink()
                except Exception:
                    pass
    except Exception:
        pass

def extract_username(text: str) -> str | None:
    text = text.strip()
    if re.match(r'^@?[a-zA-Z0-9._]+$', text):
        return text.lstrip('@')
    patterns = [
        r'(?:https?://)?(?:www\.)?instagram\.com/([a-zA-Z0-9._]+)/?',
        r'(?:https?://)?(?:www\.)?instagram\.com/([a-zA-Z0-9._]+)\?',
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None

def try_get_pic(username: str, use_proxy: bool = True) -> str | None:
    try:
        proxies = get_random_proxy() if use_proxy else None
        scraper = cloudscraper.create_scraper(
            browser={'browser': 'chrome', 'platform': 'windows', 'desktop': True}
        )
        
        url = f"https://www.instagram.com/{username}/"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        
        response = scraper.get(url, headers=headers, proxies=proxies, timeout=15)
        
        if response.status_code != 200:
            return None
        
        html = response.text
        patterns = [
            r'"profile_pic_url_hd":"([^"]+)"',
            r'"profile_pic_url":"([^"]+)"',
            r'og:image" content="([^"]+)"',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html)
            if match:
                pic_url = match.group(1).replace('\\u0026', '&').replace('\\/', '/')
                if any(x in pic_url for x in ["instagram", "fbcdn", "cdninstagram"]):
                    return pic_url
        
        meta_match = re.search(r'<meta property="og:image" content="([^"]+)"', html)
        if meta_match:
            return meta_match.group(1)
            
    except Exception:
        pass
    return None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أرسل يوزرنيم أو رابط حساب إنستقرام.\n"
        "البوت يجيب صورة البروفايل بأعلى جودة."
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    username = extract_username(text)
    
    if not username:
        await update.message.reply_text("أرسل يوزرنيم أو رابط صحيح.")
        return
    
    # يبدأ الطلبات فقط بعد ما المستخدم يرسل يوزر أو رابط
    waiting = await update.message.reply_text(
        f"جاري جلب صورة @{username}...\n⏳ الوقت المتبقي: 90 ثانية"
    )
    
    start_time = time.time()
    max_time = 90
    pic_url = None
    last_update = 0
    
    while time.time() - start_time < max_time and not pic_url:
        elapsed = int(time.time() - start_time)
        remaining = max_time - elapsed
        
        if elapsed - last_update >= 10:
            try:
                await waiting.edit_text(
                    f"جاري جلب صورة @{username}...\n"
                    f"⏳ الوقت المتبقي: {remaining} ثانية\n"
                    f"🔄 جاري المحاولة..."
                )
                last_update = elapsed
            except Exception:
                pass
        
        use_proxy = (elapsed % 20) < 10
        pic_url = try_get_pic(username, use_proxy=use_proxy)
        
        if not pic_url:
            await asyncio.sleep(2)
    
    if not pic_url:
        await waiting.edit_text(
            f"ما قدرت أجيب صورة @{username} بعد 90 ثانية.\n"
            "جرب مرة ثانية بعد شوي."
        )
        return
    
    try:
        img_response = cloudscraper.create_scraper().get(pic_url, timeout=20)
        img_response.raise_for_status()
        
        bio = BytesIO(img_response.content)
        bio.name = f"{username}_hd.jpg"
        
        await update.message.reply_photo(photo=bio, caption=f"@{username}")
        await waiting.delete()
        cleanup_temp_files()
        
    except Exception as e:
        logger.error(f"Download error: {e}")
        await waiting.edit_text("لقيت الرابط لكن فشل تحميل الصورة.")
        cleanup_temp_files()

async def clean_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cleanup_temp_files()
    await update.message.reply_text("تم تنظيف الملفات المؤقتة.")

def main():
    cleanup_temp_files()
    # ما يجلب بروكسيات عند البدء، فقط لما المستخدم يرسل طلب
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("clean", clean_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("البوت بدأ يعمل... (ما يرسل طلبات إلا لما ترسل يوزر أو رابط)")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
