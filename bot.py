
import asyncio
import os
import yaml
import logging
import time
import requests
import mimetypes

from openai import OpenAI
from crisp_api import Crisp
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, Defaults, MessageHandler, filters, ContextTypes, CallbackQueryHandler

import handler
from navigation import staff_portal_after
from support import MANUAL_PAUSE_SECONDS, active_staff_topic, follow_staff_topic, pause_automation

# Enable logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
# set higher logging level for httpx to avoid all GET and POST requests being logged
logging.getLogger("httpx").setLevel(logging.WARNING)

config = {}
client = None
openai = None
IMGBB_API_URL = 'https://api.imgbb.com/1/upload'


def initialize(settings):
    """Create clients once, only when starting the service."""
    global config, client, openai
    config = settings
    crisp = config["crisp"]
    client = Crisp()
    client.set_tier("plugin")
    client.authenticate(crisp["id"], crisp["key"])
    client.plugin.get_connect_account()
    client.website.get_website(crisp["website"])

    openai = None
    api_key = (config.get("openai") or {}).get("apiKey")
    if api_key:
        try:
            ai = OpenAI(api_key=api_key, base_url="https://api.openai.com/v1", timeout=15, max_retries=0)
            ai.models.list()
            openai = ai
        except Exception as error:
            logging.warning("模型初始化失败，保留本地规则回复 type=%s", type(error).__name__)
    handler.configure(config, client, openai, changeButton)


def changeButton(session_id, enabled):
    minutes = MANUAL_PAUSE_SECONDS // 60
    rows = [[
        InlineKeyboardButton(f"人工接手 {minutes} 分钟", callback_data=f"{session_id},pause"),
        InlineKeyboardButton("恢复自动回复", callback_data=f"{session_id},resume"),
    ]]
    if openai is not None:
        rows.append([InlineKeyboardButton(
            "关闭 AI 兜底" if enabled else "打开 AI 兜底",
            callback_data=f"{session_id},{enabled}",
        )])
    return InlineKeyboardMarkup(rows)


def _start_staff_reply(session_id, session, text):
    previous = active_staff_topic(session, time.monotonic())
    topic = follow_staff_topic(text, previous)
    portal = staff_portal_after(session, text, time.monotonic())
    handler.suppress_pending(session_id)
    pause_automation(session)
    # Keep password screening active even while the operator's send is pending.
    # Other new instructions (e.g. transfer completed) require a successful send.
    if "人工密码核实" in (previous, topic):
        session["staffTopic"] = "人工密码核实"
    return session["manualRevision"], topic, portal


def _finish_staff_reply(session, revision, topic, portal):
    if session.get("manualRevision") == revision and "manualUntil" in session:
        session["staffTopic"] = topic
        if portal:
            session["staffPortal"] = portal


async def onReply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if msg.chat_id != config["bot"]["groupId"]:
        return
    session_id = get_target_session_id(context, msg.message_thread_id)
    if not session_id:
        return
    session = context.bot_data[session_id]
    instruction = _start_staff_reply(session_id, session, msg.text)
    try:
        await asyncio.to_thread(send_text_to_client, session_id, msg.text)
        _finish_staff_reply(session, *instruction)
    except Exception:
        await msg.reply_text("未确认送达，请在 Crisp 检查后再决定是否重发。")


async def handleImage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message

    if msg.chat_id != config['bot']['groupId']:
        return

    if msg.photo:
        file_id = msg.photo[-1].file_id
        filename = f'{file_id}.jpg'
        mime_type = 'image/jpeg'
    elif msg.document and (msg.document.mime_type or '').startswith('image/'):
        file_id = msg.document.file_id
        filename = msg.document.file_name or 'image'
        mime_type = msg.document.mime_type
    else:
        await msg.reply_text("请发送图片文件。")
        return

    try:
        # 查找对应的 Crisp 会话 ID
        session_id = get_target_session_id(context, msg.message_thread_id)
        if not session_id:
            await msg.reply_text("未找到对应的 Crisp 会话，无法发送给客户。")
            return

        session = context.bot_data[session_id]
        instruction = _start_staff_reply(session_id, session, msg.caption)
        # 获取文件下载 URL
        file = await context.bot.get_file(file_id)
        file_url = file.file_path

        # 上传图片到已配置的图床
        uploaded_url = await asyncio.to_thread(upload_image, file_url, filename, mime_type)

        # 将图片作为 Crisp 文件消息推送给客户
        await asyncio.to_thread(send_image_to_client, session_id, uploaded_url, filename, mime_type)
        if msg.caption:
            await asyncio.to_thread(send_text_to_client, session_id, msg.caption)
            _finish_staff_reply(session, *instruction)
        await msg.reply_text("图片已成功发送给客户！")

    except Exception as e:
        await msg.reply_text("图片上传失败，请稍后重试。")
        logging.error(f"图片上传错误: {e}")

def upload_image(file_url, filename='image.jpg', mime_type=None):
    if (config.get("imgbb") or {}).get("apiKey"):
        return upload_image_to_imgbb(file_url, filename, mime_type)
    if (config.get("easyimages") or {}).get("apiUrl") and (config.get("easyimages") or {}).get("apiToken"):
        return upload_image_to_easyimages(file_url, filename, mime_type)
    raise ValueError("未配置图片上传服务，请配置 imgbb.apiKey 或 easyimages.apiUrl/apiToken")

def download_telegram_image(file_url):
    response = requests.get(file_url, timeout=30)
    response.raise_for_status()
    return response.content

def normalize_image_upload_meta(filename, mime_type):
    filename = filename or 'image.jpg'
    mime_type = mime_type or mimetypes.guess_type(filename)[0] or 'image/jpeg'
    return filename, mime_type

def upload_image_to_imgbb(file_url, filename='image.jpg', mime_type=None):
    try:
        filename, mime_type = normalize_image_upload_meta(filename, mime_type)
        image_data = download_telegram_image(file_url)

        files = {
            'image': (filename, image_data, mime_type),
        }
        res = requests.post(
            IMGBB_API_URL,
            params={'key': (config.get("imgbb") or {}).get("apiKey")},
            files=files,
            timeout=60,
        )
        res.raise_for_status()
        res_data = res.json()

        image_url = res_data.get('data', {}).get('url')
        if res_data.get('success') is True and image_url:
            return image_url
        raise Exception(f"ImgBB upload failed: {res_data}")
    except Exception as e:
        logging.error(f"Error uploading image to ImgBB: {e}")
        raise

def upload_image_to_easyimages(file_url, filename='image.jpg', mime_type=None):
    try:
        filename, mime_type = normalize_image_upload_meta(filename, mime_type)
        image_data = download_telegram_image(file_url)

        files = {
            'image': (filename, image_data, mime_type),
        }
        data = {
            'token': (config.get("easyimages") or {}).get("apiToken"),
        }
        res = requests.post((config.get("easyimages") or {}).get("apiUrl"), data=data, files=files, timeout=60)
        res.raise_for_status()
        res_data = res.json()

        if res_data.get("result") == "success":
            return res_data["url"]
        else:
            raise Exception(f"Image upload failed: {res_data}")
    except Exception as e:
        logging.error(f"Error uploading image: {e}")
        raise

def get_target_session_id(context, thread_id):
    for session_id, session_data in context.bot_data.items():
        if session_data.get('topicId') == thread_id:
            return session_id
    return None

def send_text_to_client(session_id, content):
    try:
        query = {
            "type": "text",
            "content": content,
            "from": "operator",
            "origin": "chat",
            "user": {
                "nickname": "人工客服",
                "avatar": "https://bpic.51yuansu.com/pic3/cover/03/47/92/65e3b3b1eb909_800.jpg"
            }
        }
        client.website.send_message_in_conversation(
            config['crisp']['website'],
            session_id,
            query
        )
        logging.info(f"文本已成功发送至 Crisp 会话 {session_id}")
    except Exception as e:
        logging.error(f"发送文本到 Crisp 失败: {e}")
        raise

def send_image_to_client(session_id, image_url, filename='image.jpg', mime_type=None):
    try:
        filename, mime_type = normalize_image_upload_meta(filename, mime_type)
        query = {
            "type": "file",
            "content": {
                "name": filename,
                "url": image_url,
                "type": mime_type,
            },
            "from": "operator",
            "origin": "chat",
            "user": {
                "nickname": "人工客服",
                "avatar": "https://bpic.51yuansu.com/pic3/cover/03/47/92/65e3b3b1eb909_800.jpg"
            }
        }
        client.website.send_message_in_conversation(
            config['crisp']['website'],
            session_id,
            query
        )
        logging.info(f"图片已成功发送至 Crisp 会话 {session_id}")
    except Exception as e:
        logging.error(f"发送图片到 Crisp 失败: {e}")
        raise

async def onChange(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    msg = query.message
    session_id, _, action = (query.data or "").partition(",")
    session = context.bot_data.get(session_id)
    if (not session or not msg or msg.chat_id != config["bot"]["groupId"]
            or msg.message_id != session["messageId"]):
        await query.answer("该会话按钮已失效")
        return
    if action == "pause":
        handler.suppress_pending(session_id)
        pause_automation(session)
        await query.answer(f"已暂停自动回复 {MANUAL_PAUSE_SECONDS // 60} 分钟")
    elif action == "resume":
        handler.suppress_pending(session_id)
        session.pop("manualUntil", None)
        session.pop("staffTopic", None)
        session.pop("staffPortal", None)
        session.pop("loginNotice", None)
        session.pop("handoffReceipt", None)
        await query.answer("已恢复自动回复")
    elif action in {"True", "False"} and openai is not None:
        # Replaying the same button must not undo the first click.
        session["enableAI"] = action == "False"
        await query.answer()
        await query.edit_message_reply_markup(changeButton(session_id, session["enableAI"]))
    else:
        await query.answer("该操作不可用")


def main():
    if os.getenv("RUNNER_NAME") is not None:
        return
    try:
        with open("config.yml", encoding="utf-8") as file:
            initialize(yaml.safe_load(file))
    except FileNotFoundError:
        raise SystemExit("没有找到 config.yml，请复制 config.yml.example 并重命名为 config.yml")
    except Exception as error:
        raise SystemExit(f"无法初始化客服，请检查配置和 Crisp 连接（{type(error).__name__}）") from None

    try:
        app = (
            Application.builder()
            .token(config['bot']['token'])
            .defaults(Defaults(parse_mode='HTML'))
            .post_stop(handler.shutdown)
            .build()
        )
        app.add_handler(MessageHandler(filters.TEXT, onReply))
        app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, handleImage))
        app.add_handler(CallbackQueryHandler(onChange))
        app.job_queue.run_once(handler.exec,5,name='RTM')
        app.run_polling(drop_pending_updates=True)
    except Exception as error:
        logging.warning('无法启动 Telegram Bot，请确认 Bot Token 是否正确，或者是否能连接 Telegram 服务器')
        exit(1)


if __name__ == "__main__":
    main()
