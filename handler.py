
import asyncio
import logging
import os
import re
import time
from datetime import date, datetime
from html import escape
from weakref import WeakValueDictionary

import json
import base64
import socketio
import requests
import yaml
from telegram.ext import ContextTypes

from batching import MessageBatcher
from dialogue import context_summary, duplicate_operator_event, observe_paused_turn, remember_turn
from navigation import active_staff_portal, live_links, profile_site, record_operator, source_site
from support import (
    BOT_NICKNAME, MANUAL_PAUSE_SECONDS, REPEAT_SECONDS, Reply, compact, context_topic,
    is_image, is_operator_reply, pause_automation, payment_context_at, record_handoff, route,
)
from turns import (
    EMAIL_PATTERN, MULTI_MISS_REPLY, BatchPlan, contains_secret, is_repeat, plan_batch, plan_turn,
    private_account, record_reply, skip_model as _skip_model, urgent_request,
)

def configure(settings, crisp_client, ai_client, buttons):
    global config, client, openai, changeButton, groupId, websiteId, payload, batcher
    config, client, openai, changeButton = settings, crisp_client, ai_client, buttons
    groupId = config["bot"]["groupId"]
    websiteId = config["crisp"]["website"]
    payload = (config.get("openai") or {}).get("payload") or ""
    delay = float((config.get("conversation") or {}).get("mergeDelaySeconds", 2))
    batcher = MessageBatcher(deliver_batch, delay=delay)


SESSION_LOCKS = WeakValueDictionary()
batcher = None
USER_LOOKUP_WARNED = set()
USER_LOOKUP_EMPTY_WARNED = False
USER_LOOKUP_EXAMPLE_WARNED = False
USER_LOOKUP_EXAMPLE_CACHE = None
EXAMPLE_CONFIG_CACHE = None
PENDING_SESSION_EMAILS = {}
PENDING_HANDOFFS = {}
# Shared across topic creation so a redelivered staff event cannot pause the
# same conversation twice when it first arrived before the topic existed.
OPERATOR_EVENTS = {}
DB_TIMEOUTS = {
    "connect_timeout": 3,
    "read_timeout": 5,
    "write_timeout": 5,
}

META_ALIASES = {
    "plan": ["Plan", "plan", "plan_name", "套餐", "使用套餐"],
    "expired_at": ["ExpiredAt", "expired_at", "ExpireAt", "expire_at", "ExpireTime", "ExpiredTime", "expired", "expire", "到期时间"],
    "remaining_traffic": ["RemainingTraffic", "remaining_traffic", "RemainTraffic", "remain_traffic", "transfer_remaining", "剩余流量"],
    "used_traffic": ["UsedTraffic", "used_traffic", "usedTraffic", "traffic_used", "已用流量"],
    "total_traffic": ["AllTraffic", "TotalTraffic", "transfer_enable", "transferEnable", "total_traffic", "总流量"],
    "upload": ["u", "upload", "UploadTraffic", "upload_traffic"],
    "download": ["d", "download", "DownloadTraffic", "download_traffic"],
    "last_used_at": ["LastUsedAt", "last_used_at", "last_use_at", "lastUseAt", "t", "上次使用时间", "最后使用时间"],
    "last_login_at": ["LastLoginAt", "last_login_at", "lastLoginAt", "上次登录时间"],
}

V2BOARD_ACTIVITY_TABLES = ("v2_stat_user", "stat_user", "v2_user_traffic_log", "user_traffic_log")
METRON_ACTIVITY_TABLES = ("user_traffic_log", "user_subscribe_log", "alive_ip")
ACTIVITY_TIME_COLUMNS = ("log_time", "request_time", "datetime", "record_at", "created_at", "updated_at", "date")
CRISP_API_BASE_URL = "https://api.crisp.chat/v1"
DEFAULT_RENEWAL_REMINDER_MESSAGE = (
    "亲，系统检测到您的 {site} 账号{reason}，当前可能无法正常使用。"
    "请登录 {website} 购买或续费套餐。购买后请回到客户端更新订阅并重新连接。"
)

def getKey(content: str):
    reply = route(content, config["autoreply"])
    return reply.content is not None, reply.content

def get_meta_value(data, aliases):
    if not isinstance(data, dict):
        return None
    lower_map = {str(key).lower(): value for key, value in data.items()}
    for key in aliases:
        if key in data:
            return data[key]
        value = lower_map.get(str(key).lower())
        if value is not None:
            return value
    return None

def get_config_value(source, key, default=None):
    value = source.get(key)
    if value not in (None, ""):
        return value

    env_name = source.get(f"{key}Env")
    if env_name:
        return os.getenv(str(env_name), default)

    return default

def get_first_config_value(source, keys, default=None):
    for key in keys:
        value = get_config_value(source, key)
        if value not in (None, ""):
            return value
    return default

def mask_email(email):
    if not email or "@" not in email:
        return email or ""
    name, domain = email.split("@", 1)
    if len(name) <= 2:
        masked_name = name[:1] + "*"
    else:
        masked_name = name[:2] + "*" * min(len(name) - 2, 6)
    return f"{masked_name}@{domain}"

def normalize_email(value):
    if value in (None, ""):
        return ""
    match = EMAIL_PATTERN.search(str(value))
    return match.group(0).strip().lower() if match else str(value).strip().lower()

def extract_email_from_value(value):
    if value in (None, ""):
        return ""
    if isinstance(value, str):
        match = EMAIL_PATTERN.search(value)
        return normalize_email(match.group(0)) if match else ""
    if isinstance(value, dict):
        for key in ("email", "mail", "content", "text", "nickname"):
            email = extract_email_from_value(value.get(key))
            if email:
                return email
        for item in value.values():
            email = extract_email_from_value(item)
            if email:
                return email
    if isinstance(value, (list, tuple)):
        for item in value:
            email = extract_email_from_value(item)
            if email:
                return email
    return ""

def extract_email_from_message(data):
    if not isinstance(data, dict):
        return ""
    for key in ("email", "data", "content", "user", "visitor", "profile", "verifications", "participants"):
        if key == "content" and is_image(data):
            # Attachment names and signed URLs do not identify the subscriber.
            continue
        email = extract_email_from_value(data.get(key))
        if email:
            return email
    return ""

def get_email_lookup_values(email):
    normalized_email = normalize_email(email)
    if not normalized_email:
        return "", ""
    return normalized_email, f"%{normalized_email}%"

def quote_identifier(identifier):
    identifier = str(identifier or "")
    if not re.fullmatch(r"[A-Za-z0-9_]+", identifier):
        raise ValueError(f"不安全的数据库标识符: {identifier}")
    return f"`{identifier}`"

def build_activity_tables(site_config, default_tables, table_prefix=""):
    configured_tables = site_config.get("activityTables")
    if configured_tables:
        return configured_tables

    tables = []
    for table in default_tables:
        candidates = [table]
        if table_prefix and not table.startswith(table_prefix):
            candidates.insert(0, f"{table_prefix}{table}")
        for candidate in candidates:
            if candidate not in tables:
                tables.append(candidate)
    return tables

def load_example_config():
    global EXAMPLE_CONFIG_CACHE
    if EXAMPLE_CONFIG_CACHE is not None:
        return EXAMPLE_CONFIG_CACHE

    EXAMPLE_CONFIG_CACHE = {}
    example_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yml.example")
    if not os.path.exists(example_path):
        return EXAMPLE_CONFIG_CACHE

    try:
        with open(example_path, "r") as file:
            EXAMPLE_CONFIG_CACHE = yaml.safe_load(file) or {}
    except Exception as error:
        logging.warning("读取 config.yml.example 配置失败: %s", error)
    return EXAMPLE_CONFIG_CACHE

def load_example_user_lookup():
    global USER_LOOKUP_EXAMPLE_CACHE
    if USER_LOOKUP_EXAMPLE_CACHE is not None:
        return USER_LOOKUP_EXAMPLE_CACHE

    USER_LOOKUP_EXAMPLE_CACHE = {}
    lookup_config = load_example_config().get("userLookup") or {}
    if isinstance(lookup_config, dict):
        USER_LOOKUP_EXAMPLE_CACHE = lookup_config
    return USER_LOOKUP_EXAMPLE_CACHE

def get_lookup_sites():
    global USER_LOOKUP_EMPTY_WARNED, USER_LOOKUP_EXAMPLE_WARNED
    lookup_config = config.get("userLookup", {})
    if lookup_config.get("enabled", True) is False:
        return []

    sites = lookup_config.get("sites") or []
    if sites:
        return sites

    example_lookup_config = load_example_user_lookup()
    if example_lookup_config.get("enabled", True) is not False:
        example_sites = example_lookup_config.get("sites") or []
        if example_sites:
            if not USER_LOOKUP_EXAMPLE_WARNED:
                logging.warning("config.yml 未配置 userLookup.sites，已使用 config.yml.example 中的用户查询配置")
                USER_LOOKUP_EXAMPLE_WARNED = True
            return example_sites

    legacy_config = config.get("v2board", {})
    legacy_db = legacy_config.get("database", {})
    if legacy_db:
        return [{
            "name": legacy_config.get("name", "V2Board"),
            "type": "v2board",
            "tablePrefix": legacy_config.get("tablePrefix", "v2_"),
            **legacy_db,
        }]
    if not USER_LOOKUP_EMPTY_WARNED:
        logging.warning("未配置 userLookup.sites，无法按邮箱查询网站套餐/到期/流量信息")
        USER_LOOKUP_EMPTY_WARNED = True
    return []

def get_site_db_config(site_config):
    database = get_first_config_value(site_config, ("database", "db", "dbname"))
    user = get_first_config_value(site_config, ("user", "username"))
    password = get_first_config_value(site_config, ("password", "pass"), "")
    if not database or not user:
        logging.warning(
            "用户查询站点配置不完整 site=%s：缺少 database/db 或 user/username",
            site_config.get("name", site_config.get("host", "unknown")),
        )
        return None

    return {
        "host": get_first_config_value(site_config, ("host", "hostname"), "127.0.0.1"),
        "port": int(get_first_config_value(site_config, ("port",), 3306)),
        "user": user,
        "password": password,
        "database": database,
        "charset": get_first_config_value(site_config, ("charset",), "utf8mb4"),
    }

def get_site_website_url(site_config):
    return get_first_config_value(
        site_config,
        ("websiteUrl", "websiteURL", "siteUrl", "url", "frontendUrl", "homepage"),
        "",
    )

def table_exists(cursor, table):
    cursor.execute("SHOW TABLES LIKE %s", (table,))
    return cursor.fetchone() is not None

def get_table_columns(cursor, table):
    cursor.execute(f"SHOW COLUMNS FROM {quote_identifier(table)}")
    return {row["Field"]: row for row in cursor.fetchall()}

def first_existing_column(columns, candidates):
    return next((column for column in candidates if column in columns), None)

def query_last_activity(cursor, user_id, activity_tables):
    for activity_table in activity_tables:
        if not table_exists(cursor, activity_table):
            continue

        columns = get_table_columns(cursor, activity_table)
        user_column = first_existing_column(columns, ("user_id", "userid"))
        time_column = first_existing_column(columns, ACTIVITY_TIME_COLUMNS)
        if not user_column or not time_column:
            continue

        cursor.execute(
            f"""
            SELECT MAX({quote_identifier(time_column)}) AS last_used_at
            FROM {quote_identifier(activity_table)}
            WHERE {quote_identifier(user_column)} = %s
            """,
            (user_id,),
        )
        row = cursor.fetchone() or {}
        if row.get("last_used_at") not in (None, ""):
            return row.get("last_used_at")
    return None

def query_v2board_user(cursor, site_config, email):
    normalized_email, fuzzy_email = get_email_lookup_values(email)
    if not normalized_email:
        return {}

    table_prefix = site_config.get("tablePrefix", "v2_")
    user_table_raw = f"{table_prefix or ''}{site_config.get('userTable', 'user')}"
    plan_table_raw = f"{table_prefix or ''}{site_config.get('planTable', 'plan')}"
    user_table = quote_identifier(user_table_raw)
    columns = get_table_columns(cursor, user_table_raw)

    optional_columns = {
        "id": first_existing_column(columns, ("id",)),
        "email": first_existing_column(columns, ("email",)),
        "expired_at": first_existing_column(columns, ("expired_at", "expire_at")),
        "transfer_enable": first_existing_column(columns, ("transfer_enable",)),
        "upload": first_existing_column(columns, ("u", "upload")),
        "download": first_existing_column(columns, ("d", "download")),
        "last_used_at": first_existing_column(columns, ("t", "last_used_at", "last_login_at")),
        "plan_id": first_existing_column(columns, ("plan_id",)),
    }
    if not optional_columns["email"]:
        return {}

    select_parts = [
        f"u.{quote_identifier(column)} AS {quote_identifier(alias)}"
        for alias, column in optional_columns.items()
        if column and alias != "plan_id"
    ]
    join_sql = ""
    if optional_columns["plan_id"] and table_exists(cursor, plan_table_raw):
        plan_columns = get_table_columns(cursor, plan_table_raw)
        plan_id_column = first_existing_column(plan_columns, ("id",))
        plan_name_column = first_existing_column(plan_columns, ("name", "title"))
        if plan_id_column and plan_name_column:
            select_parts.append(f"p.{quote_identifier(plan_name_column)} AS `plan`")
            join_sql = f"LEFT JOIN {quote_identifier(plan_table_raw)} AS p ON p.{quote_identifier(plan_id_column)} = u.{quote_identifier(optional_columns['plan_id'])}"

    query_sql = f"""
        SELECT {", ".join(select_parts)}
        FROM {user_table} AS u
        {join_sql}
        WHERE LOWER(TRIM(u.{quote_identifier(optional_columns["email"])})) = %s
        LIMIT 1
        """
    cursor.execute(query_sql, (normalized_email,))
    row = cursor.fetchone() or {}
    if not row and fuzzy_email:
        cursor.execute(
            query_sql.replace(
                f"LOWER(TRIM(u.{quote_identifier(optional_columns['email'])})) = %s",
                f"u.{quote_identifier(optional_columns['email'])} LIKE %s",
            ),
            (fuzzy_email,),
        )
        row = cursor.fetchone() or {}
    if not row:
        logging.info(
            "用户查询未匹配 site=%s type=v2board email=%s",
            site_config.get("name", site_config.get("host", "unknown")),
            mask_email(email),
        )
        return {}
    logging.info(
        "用户查询命中 site=%s type=v2board email=%s",
        site_config.get("name", site_config.get("host", "unknown")),
        mask_email(row.get("email") or normalized_email),
    )

    activity_tables = build_activity_tables(site_config, V2BOARD_ACTIVITY_TABLES, table_prefix)
    last_used_at = query_last_activity(cursor, row.get("id"), activity_tables) if row.get("id") else None

    return {
        "site": site_config.get("name"),
        "website_url": get_site_website_url(site_config),
        "email": row.get("email") or normalized_email,
        "plan": row.get("plan"),
        "expired_at": row.get("expired_at"),
        "total_traffic": row.get("transfer_enable"),
        "used_traffic": (row.get("upload") or 0) + (row.get("download") or 0),
        "last_used_at": last_used_at or row.get("last_used_at"),
    }

def query_metron_user(cursor, site_config, email):
    normalized_email, fuzzy_email = get_email_lookup_values(email)
    if not normalized_email:
        return {}

    user_table_raw = site_config.get("userTable", "user")
    user_table = quote_identifier(user_table_raw)
    columns = get_table_columns(cursor, user_table_raw)

    optional_columns = {
        "id": first_existing_column(columns, ("id",)),
        "email": first_existing_column(columns, ("email",)),
        "plan": first_existing_column(columns, ("plan", "class")),
        "expired_at": first_existing_column(columns, ("class_expire", "expire_in", "expired_at")),
        "account_expired_at": first_existing_column(columns, ("expire_in", "expired_at")),
        "transfer_enable": first_existing_column(columns, ("transfer_enable",)),
        "upload": first_existing_column(columns, ("u", "upload")),
        "download": first_existing_column(columns, ("d", "download")),
        "last_used_at": first_existing_column(columns, ("t", "last_check_in_time", "last_login_at")),
    }
    if not optional_columns["email"]:
        return {}

    select_parts = [
        f"{quote_identifier(column)} AS {quote_identifier(alias)}"
        for alias, column in optional_columns.items()
        if column
    ]
    query_sql = f"""
        SELECT {", ".join(select_parts)}
        FROM {user_table}
        WHERE LOWER(TRIM({quote_identifier(optional_columns["email"])})) = %s
        LIMIT 1
        """
    cursor.execute(query_sql, (normalized_email,))
    row = cursor.fetchone() or {}
    if not row and fuzzy_email:
        cursor.execute(
            query_sql.replace(
                f"LOWER(TRIM({quote_identifier(optional_columns['email'])})) = %s",
                f"{quote_identifier(optional_columns['email'])} LIKE %s",
            ),
            (fuzzy_email,),
        )
        row = cursor.fetchone() or {}
    if not row:
        logging.info(
            "用户查询未匹配 site=%s type=metron email=%s",
            site_config.get("name", site_config.get("host", "unknown")),
            mask_email(email),
        )
        return {}
    logging.info(
        "用户查询命中 site=%s type=metron email=%s",
        site_config.get("name", site_config.get("host", "unknown")),
        mask_email(row.get("email") or normalized_email),
    )

    last_used_at = query_last_activity(
        cursor,
        row.get("id"),
        build_activity_tables(site_config, METRON_ACTIVITY_TABLES),
    ) if row.get("id") else None

    return {
        "site": site_config.get("name"),
        "website_url": get_site_website_url(site_config),
        "email": row.get("email") or normalized_email,
        "plan": row.get("plan"),
        "expired_at": row.get("expired_at"),
        "account_expired_at": row.get("account_expired_at"),
        "total_traffic": row.get("transfer_enable"),
        "used_traffic": (row.get("upload") or 0) + (row.get("download") or 0),
        "last_used_at": last_used_at or row.get("last_used_at"),
    }

def query_user_profile_for_site(email, site_config):
    site_name = site_config.get("name", site_config.get("host", "unknown"))
    db_type = str(site_config.get("type", "v2board")).lower()
    db_config = get_site_db_config(site_config)
    if not db_config:
        return {}

    try:
        import pymysql
        connection = pymysql.connect(
            **db_config,
            cursorclass=pymysql.cursors.DictCursor,
            **DB_TIMEOUTS,
        )
        with connection:
            with connection.cursor() as cursor:
                if db_type in ("metron", "mysql", "sspanel", "sspanel-uim"):
                    return query_metron_user(cursor, site_config, email)
                return query_v2board_user(cursor, site_config, email)
    except ImportError:
        if "pymysql" not in USER_LOOKUP_WARNED:
            logging.warning("未安装 PyMySQL，无法查询用户数据库；请执行 pip install -r requirements.txt")
            USER_LOOKUP_WARNED.add("pymysql")
    except Exception as error:
        logging.warning("查询用户数据库失败 site=%s type=%s: %s", site_name, db_type, error)
    return {}

def query_user_profiles_across_sites(email):
    if not email:
        logging.info("Crisp 会话没有邮箱，跳过网站套餐/到期/流量查询")
        return []

    profiles = []
    sites = get_lookup_sites()
    if not sites:
        return []

    for site_config in sites:
        profile = query_user_profile_for_site(email, site_config)
        if profile:
            profiles.append(profile)
    if not profiles:
        logging.info("所有已配置站点均未查到用户 email=%s", mask_email(email))
    return profiles

def get_crisp_conversation(session_id):
    try:
        if hasattr(client.website, "get_conversation"):
            return client.website.get_conversation(websiteId, session_id) or {}
    except Exception as error:
        logging.warning("通过 Crisp SDK 获取会话失败 session=%s: %s", session_id, error)

    crisp_config = config.get("crisp", {})
    try:
        response = requests.get(
            f"{CRISP_API_BASE_URL}/website/{websiteId}/conversation/{session_id}",
            auth=(crisp_config.get("id", ""), crisp_config.get("key", "")),
            headers={"X-Crisp-Tier": "plugin"},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        return payload.get("data") or {}
    except Exception as error:
        logging.warning("通过 Crisp REST 获取会话失败 session=%s: %s", session_id, error)
    return {}

def find_first_value(source, keys):
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if value not in (None, ""):
            return value
    for value in source.values():
        if isinstance(value, dict):
            nested_value = find_first_value(value, keys)
            if nested_value not in (None, ""):
                return nested_value
    return None

def first_mapping(source, keys):
    if not isinstance(source, dict):
        return {}
    for key in keys:
        value = source.get(key)
        if isinstance(value, dict):
            return value
    for value in source.values():
        if isinstance(value, dict):
            nested_value = first_mapping(value, keys)
            if nested_value:
                return nested_value
    return {}

def compact_join(values, separator=" / "):
    return separator.join(str(value) for value in values if value not in (None, ""))

def build_visitor_location(conversation, metas):
    sources = [conversation, metas]
    ip = next((find_first_value(source, ("ip", "ip_address", "remote_ip")) for source in sources if find_first_value(source, ("ip", "ip_address", "remote_ip"))), None)
    isp = next((find_first_value(source, ("isp", "as_name", "organization", "org")) for source in sources if find_first_value(source, ("isp", "as_name", "organization", "org"))), None)
    asn = next((find_first_value(source, ("asn", "as_number")) for source in sources if find_first_value(source, ("asn", "as_number"))), None)

    geolocation = {}
    for source in sources:
        geolocation = first_mapping(source, ("geolocation", "geo", "location"))
        if geolocation:
            break

    country = find_first_value(geolocation, ("country", "country_code", "country_name"))
    region = find_first_value(geolocation, ("region", "region_code", "region_name", "province"))
    city = find_first_value(geolocation, ("city", "city_name"))
    location = compact_join((country, region, city))

    if not ip and not location and not isp and not asn:
        return None

    details = []
    if location:
        details.append(location)
    if ip:
        details.append(str(ip))
    network = compact_join((isp, asn), " ")
    if network:
        details.append(network)
    return " | ".join(details)

def parse_traffic_bytes(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"([\d.]+)\s*([kmgtp]?i?b|bytes?)?", text, re.IGNORECASE)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "b").lower()
    unit = unit.replace("bytes", "b").replace("byte", "b")
    multipliers = {
        "b": 1,
        "kb": 1024,
        "kib": 1024,
        "mb": 1024 ** 2,
        "mib": 1024 ** 2,
        "gb": 1024 ** 3,
        "gib": 1024 ** 3,
        "tb": 1024 ** 4,
        "tib": 1024 ** 4,
        "pb": 1024 ** 5,
        "pib": 1024 ** 5,
    }
    return number * multipliers.get(unit, 1)

def format_traffic(value):
    traffic_bytes = parse_traffic_bytes(value)
    if traffic_bytes is None:
        return str(value) if value not in (None, "") else None
    if traffic_bytes < 0:
        traffic_bytes = 0
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    unit_index = 0
    while traffic_bytes >= 1024 and unit_index < len(units) - 1:
        traffic_bytes /= 1024
        unit_index += 1
    if unit_index == 0:
        return f"{int(traffic_bytes)} {units[unit_index]}"
    return f"{traffic_bytes:.2f} {units[unit_index]}"

def format_time(value, zero_text="从未使用"):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or str(value).strip().isdigit():
        parsed = parse_datetime_value(value)
        return parsed.strftime("%Y-%m-%d %H:%M:%S") if parsed and parsed != datetime.min else zero_text
    return str(value)

def parse_datetime_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.astimezone().replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, 23, 59, 59)

    text = str(value).strip()
    if not text:
        return None
    if text.startswith("0000-00-00"):
        return datetime.min

    try:
        if text.isdigit() or isinstance(value, (int, float)):
            timestamp = int(value)
            if timestamp <= 0:
                return datetime.min
            if timestamp >= 10 ** 12:
                timestamp = timestamp // 1000
            return datetime.fromtimestamp(timestamp)

        text = text.replace("/", "-")
        if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
            return datetime.strptime(text, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
    except (ValueError, OverflowError, OSError):
        return None

def build_user_profile_from_crisp_data(data):
    total_traffic = get_meta_value(data, META_ALIASES["total_traffic"])
    used_traffic = get_meta_value(data, META_ALIASES["used_traffic"])
    upload = get_meta_value(data, META_ALIASES["upload"])
    download = get_meta_value(data, META_ALIASES["download"])

    if used_traffic is None and (upload is not None or download is not None):
        used_traffic = (parse_traffic_bytes(upload) or 0) + (parse_traffic_bytes(download) or 0)

    return {
        "plan": get_meta_value(data, META_ALIASES["plan"]),
        "expired_at": get_meta_value(data, META_ALIASES["expired_at"]),
        "remaining_traffic": get_meta_value(data, META_ALIASES["remaining_traffic"]),
        "used_traffic": used_traffic,
        "total_traffic": total_traffic,
        "last_used_at": get_meta_value(data, META_ALIASES["last_used_at"]),
        "last_login_at": get_meta_value(data, META_ALIASES["last_login_at"]),
    }

def merge_missing_profile_values(primary, fallback):
    merged = dict(primary)
    for key, value in fallback.items():
        if merged.get(key) in (None, "") and value not in (None, ""):
            merged[key] = value
    return merged

def get_remaining_traffic(profile):
    remaining_traffic = profile.get("remaining_traffic")
    if remaining_traffic not in (None, ""):
        return format_traffic(remaining_traffic)

    total_traffic = parse_traffic_bytes(profile.get("total_traffic"))
    used_traffic = parse_traffic_bytes(profile.get("used_traffic"))
    if total_traffic is None or used_traffic is None:
        return None
    return format_traffic(total_traffic - used_traffic)

def get_remaining_traffic_bytes(profile):
    remaining_traffic = parse_traffic_bytes(profile.get("remaining_traffic"))
    if remaining_traffic is not None:
        return remaining_traffic

    total_traffic = parse_traffic_bytes(profile.get("total_traffic"))
    used_traffic = parse_traffic_bytes(profile.get("used_traffic"))
    if total_traffic is None or used_traffic is None:
        return None
    return total_traffic - used_traffic

def get_account_expiry(profile):
    # In SSPanel, a missing account date leaves the account's status unknown.
    return profile.get("account_expired_at", profile.get("expired_at"))

def get_profile_renewal_issues(profile):
    issues = []
    expired_at = parse_datetime_value(get_account_expiry(profile))
    if expired_at is not None and datetime.min < expired_at <= datetime.now():
        issues.append("套餐已过期")

    remaining_traffic = get_remaining_traffic_bytes(profile)
    # An unprovisioned account with 0/0 bytes hasn't consumed a traffic allowance.
    if remaining_traffic is not None and remaining_traffic <= 0 and parse_traffic_bytes(profile.get("total_traffic")) != 0:
        issues.append("流量已用完")
    return issues

def append_profile_lines(flow, profile, include_site=True):
    site = profile.get("site")
    plan = profile.get("plan")
    expired_at = format_time(get_account_expiry(profile), zero_text="未设置")
    remaining_traffic = get_remaining_traffic(profile)
    last_used_at = format_time(profile.get("last_used_at") or profile.get("last_login_at"), zero_text="从未使用")

    if include_site and site:
        flow.append(f"🌐<b>所属网站</b>：{escape(str(site))}")
    if plan not in (None, ""):
        flow.append(f"🪪<b>使用套餐</b>：{escape(str(plan))}")
    if expired_at:
        flow.append(f"⏰<b>到期时间</b>：{expired_at}")
    if remaining_traffic:
        flow.append(f"📊<b>剩余流量</b>：{remaining_traffic}")
    if last_used_at:
        flow.append(f"🕒<b>上次使用</b>：{last_used_at}")

def get_renewal_reminder_config():
    reminder_config = config.get("renewalReminder")
    if isinstance(reminder_config, dict):
        return reminder_config
    example_reminder_config = load_example_config().get("renewalReminder") or {}
    if isinstance(example_reminder_config, dict):
        return example_reminder_config
    return {}

def get_renewal_website(profile):
    reminder_config = get_renewal_reminder_config()
    return profile.get("website_url") or reminder_config.get("defaultWebsiteUrl") or "对应网站"

def build_renewal_reminder_message(profile, issues):
    reminder_config = get_renewal_reminder_config()
    template = reminder_config.get("message") or DEFAULT_RENEWAL_REMINDER_MESSAGE
    params = {
        "site": profile.get("site") or "当前网站",
        "reason": "、".join(issues),
        "website": get_renewal_website(profile),
        "email": profile.get("email") or "",
        "plan": profile.get("plan") or "",
        "expired_at": format_time(get_account_expiry(profile), zero_text="未设置") or "",
        "remaining_traffic": get_remaining_traffic(profile) or "",
    }
    try:
        return template.format(**params)
    except Exception as error:
        logging.warning("续费提醒文案格式化失败，已使用默认文案: %s", error)
        return DEFAULT_RENEWAL_REMINDER_MESSAGE.format(**params)

def send_text_to_client(session_id, content, nickname=BOT_NICKNAME):
    query = {
        "type": "text",
        "content": content,
        "from": "operator",
        "origin": "chat",
        "user": {
            "nickname": nickname,
            "avatar": "https://img.ixintu.com/download/jpg/20210125/8bff784c4e309db867d43785efde1daf_512_512.jpg"
        }
    }
    client.website.send_message_in_conversation(websiteId, session_id, query)

def renewal_reminder(session, session_info):
    """Prepare one reminder. Only record its cooldown after Crisp accepts it."""
    reminder_config = get_renewal_reminder_config()
    email = session_info.get("contact_email")
    if not email or email != session_info.get("email") or reminder_config.get("enabled", True) is False:
        return None
    profiles = [
        profile for profile in session_info.get("db_profiles", [])
        if str(profile.get("email") or "").strip().lower() == email
    ]
    # The same email can belong to multiple independent sites. Don't guess a payment URL.
    if len(profiles) != 1:
        return None
    profile = profiles[0]
    expires_at = parse_datetime_value(get_account_expiry(profile))
    if expires_at is not None and expires_at > datetime.now():
        return None
    issues = get_profile_renewal_issues(profile)
    if not issues:
        return None
    reminder_key = "|".join([email, profile.get("site") or "", ",".join(issues)])
    cooldown_seconds = int(reminder_config.get("cooldownSeconds", 86400))
    previous = session.get("renewalReminderSentAt", {}).get(reminder_key)
    if previous and time.time() - previous < cooldown_seconds:
        return None
    return reminder_key, build_renewal_reminder_message(profile, issues)

def build_session_info(sessionId, fallback_email=None):
    metas = client.website.get_conversation_metas(websiteId, sessionId)
    conversation = get_crisp_conversation(sessionId)
    visitor_location = build_visitor_location(conversation, metas)
    contact_email = normalize_email(
        metas.get("email") or (conversation.get("meta") or {}).get("email") or conversation.get("email")
    )
    # A conversation preview can include a pasted login or secret. Only use
    # contact fields and the fallback already screened for this message.
    email = contact_email or normalize_email(fallback_email)
    data = metas.get("data") or {}
    crisp_profile = build_user_profile_from_crisp_data(data)
    db_profiles = query_user_profiles_across_sites(email)

    flow = ['📠<b>Crisp消息推送</b>','']
    if len(email) > 0:
        flow.append(f'📧<b>电子邮箱</b>：{escape(email)}')
    if visitor_location:
        flow.append(f'📍<b>客户位置</b>：{escape(visitor_location)}')

    if db_profiles:
        for index, db_profile in enumerate(db_profiles):
            if index > 0:
                flow.append("")
            append_profile_lines(flow, merge_missing_profile_values(db_profile, crisp_profile), include_site=True)
    else:
        append_profile_lines(flow, crisp_profile, include_site=False)

    if len(flow) > 2:
        message = '\n'.join(flow)
    else:
        message = '无额外信息'
    return {
        "message": message,
        "email": email,
        "contact_email": contact_email,
        "db_profiles": db_profiles,
        "site": source_site(metas, conversation.get("meta"), conversation),
    }


_page_retry_after = 0


def _conversation_site(session_id):
    """Optional Crisp pages scope. Never log or save visited URLs."""
    global _page_retry_after
    credentials = config.get("crisp") or {}
    if (not credentials.get("id") or not credentials.get("key") or time.monotonic() < _page_retry_after
            or not re.fullmatch(r"session_[a-zA-Z0-9_-]+", session_id)):
        return None
    try:
        response = requests.get(
            f"{CRISP_API_BASE_URL}/website/{websiteId}/conversation/{session_id}/pages/1",
            auth=(credentials["id"], credentials["key"]), headers={"X-Crisp-Tier": "plugin"},
            timeout=(2, 3), allow_redirects=False,
        )
        if response.status_code in (401, 403, 429):
            _page_retry_after = time.monotonic() + 600
            logging.warning("Crisp 来源页暂不可用 HTTP %s，10 分钟内跳过查询", response.status_code)
        if response.status_code not in (200, 206):
            return None
        pages = response.json().get("data")
        if not isinstance(pages, list):
            return None
        # Use the latest page only. A previous brand can belong to a migration.
        latest = max((p for p in pages if isinstance(p, dict)), key=lambda p: p.get("timestamp") or 0, default=None)
        return source_site(latest)
    except (requests.RequestException, TypeError, ValueError, AttributeError):
        logging.warning("Crisp 来源页读取失败，改用会话已有信息")
        return None


def _resolve_entry(request, session_id, info, events):
    site = request.site or source_site(*reversed(events)) or info.get("site")
    if not site and not request.ambiguous:
        site = _conversation_site(session_id) or profile_site(info)
    return request.render(site, lookup=live_links)


def getMetas(sessionId, fallback_email=None):
    return build_session_info(sessionId, fallback_email)["message"]


async def createSession(data, decision=None):
    bot = callbackContext.bot
    botData = callbackContext.bot_data
    sessionId = data["session_id"]
    session = botData.get(sessionId)
    pending_email = PENDING_SESSION_EMAILS.pop(sessionId, "")
    # Do not let an Apple ID or a credential pasted in chat replace the
    # subscriber email, even for the next message or a newly created topic.
    private_message = decision and private_account(data["content"], decision)
    message_email = pending_email if private_message else extract_email_from_message(data) or pending_email
    if session is not None and message_email:
        session["email"] = message_email

    lookup_email = message_email or (session or {}).get("email")
    if private_message:
        lookup_email = None
    try:
        session_info = await asyncio.to_thread(build_session_info, sessionId, lookup_email)
    except Exception as error:
        logging.warning("无法获取会话资料 type=%s", type(error).__name__)
        session_info = {
            "message": "暂时无法获取会话资料，请人工核实。",
            "email": "", "contact_email": "", "db_profiles": [],
        }
    metas = session_info["message"]
    if session is None:
        enableAI = False if openai is None else True
        nickname = str((data.get("user") or {}).get("nickname") or "").strip()
        topic = await bot.create_forum_topic(groupId, nickname[:120] or "访客")
        msg = await bot.send_message(
            groupId,
            metas,
            message_thread_id=topic.message_thread_id,
            reply_markup=changeButton(sessionId,enableAI)
            )
        botData[sessionId] = {
            'topicId': topic.message_thread_id,
            'messageId': msg.message_id,
            'enableAI': enableAI,
            'email': message_email
        }
        session = botData[sessionId]
        session.update(PENDING_HANDOFFS.pop(sessionId, {}))
    else:
        try:
            await bot.edit_message_text(
                metas,
                groupId,
                session['messageId'],
                reply_markup=changeButton(sessionId, session.get('enableAI', False))
            )
        except Exception as error:
            logging.debug("会话资料未更新 type=%s", type(error).__name__)
    return session_info

def decide_reply(content, session):
    return plan_turn([content], session, config.get("autoreply") or {}, time.monotonic())


def suppress_pending(session_id):
    """A manual takeover, even a short one, invalidates all queued auto replies."""
    if batcher is not None:
        for item in batcher.pending(session_id):
            item["_hold"] = True
            item["_before_takeover"] = True
        batcher.release(session_id)


def _held(events, session):
    return any(item.get("_hold") for item in events) or session.get("manualUntil", 0) > time.monotonic()


def _staff_notice(flow, reason, summary):
    flow.append(f"👤 <b>待人工处理</b>　{reason}")
    if summary:
        flow.append("排查进度　" + escape(summary))


async def _ask_model(content, summary):
    instructions = (payload + "\n只回答当前客服问题。不要索取或提供密码、验证码、订阅链接或账号。"
                    "不确定或需要核实账号、付款、退款时只输出 [HANDOFF]。不要声称已执行任何后台操作。")
    if summary:
        instructions += "\n同一会话近期排查信息（仅作参考，用户可能已更换话题）\n" + summary
    response = await asyncio.to_thread(
        openai.chat.completions.create,
        model=(config.get("openai") or {}).get("model") or "gpt-3.5-turbo",
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": content},
        ],
    )
    answer = response.choices[0].message.content
    if (not isinstance(answer, str) or not answer.strip() or len(answer) > 1200
            or re.search(r"\[handoff\]|@|://|www\.|(?:账号|密码|验证码|密钥)[:=]|"
                         r"(?:提供|告诉|发给|输入|发送).{0,8}(?:密码|验证码|密钥|订阅链接)|"
                         r"(?:已(?:经)?(?:为您|帮您|帮你|给你)?(?:完成|成功)?(?:退款|退回|转移|重置|开通|核实)|"
                         r"(?:退款|转移|重置|开通)(?:已完成|成功|好了))",
                         compact(answer))):
        return None
    return answer.strip()


async def _model_reply(session, content, summary):
    if openai is None or not session.get("enableAI"):
        return None, "未匹配到可靠答复，模型未启用"
    try:
        answer = await _ask_model(content, summary)
    except Exception as error:
        logging.warning("模型未能回答 type=%s", type(error).__name__)
        return None, "模型请求失败，未自动回复"
    if not session.get("enableAI"):
        return None, "已关闭模型，未自动回复"
    if not answer:
        return None, "模型未给出可直接发送的答复"
    return Reply("AI", answer), None


async def auto_reply(session_id, session, content, decision, session_info, flow, events, entry=None):
    """Return the delivery state, separately from whether Telegram was notified."""
    now = time.monotonic()
    revision = session.get("manualRevision", 0)
    if _held(events, session):
        if session.get("manualUntil", 0) > now and not any(item.get("_before_takeover") for item in events):
            observe_paused_turn(session, content)
        flow.append("👤 人工跟进中，自动回复已暂停。")
        return "pending"
    if entry:
        decision = await asyncio.to_thread(_resolve_entry, entry, session_id, session_info, events)
        if revision != session.get("manualRevision", 0) or _held(events, session):
            flow.append("👤 人工已介入，取消待发入口。")
            return "pending"
        now = time.monotonic()
    summary = context_summary(session, now)
    if decision.silent:
        if decision.handoff:
            record_handoff(session, None, now, decision=decision)
            reason = {"登录安全复查": "客户再次反馈登录风险，未重复发送安全提示",
                      "登录复查": "客户在提交截图后追问登录问题，请查看原图",
                      "催办": "客户催问已有请求，请查看前文",
                      "进度核实": "客户追问处理进度或已补充资料",
                      "跟进核实": "客户反馈此前问题仍未解决",
                      "仍未解决": "客户反馈此前问题仍未解决"}.get(decision.topic, "客户请求人工")
            _staff_notice(flow, f"{reason}，自动回复暂停 {MANUAL_PAUSE_SECONDS // 60} 分钟。请在 Crisp 核实。", summary)
            return "handoff"
        remember_turn(session, content, decision, now)
        if decision.topic in {"确认或致谢", "确认或补充"} and any(c.isalnum() for c in content):
            return "handled"
        if decision.topic == "资料补充":
            _staff_notice(flow, "客户补充了信息，未重复提问。", context_summary(session, now))
        elif decision.topic == "情绪反馈":
            _staff_notice(flow, "客户表达不满并表示不再使用，请结合上文判断是否需要跟进。", summary)
        elif decision.topic == "待核实":
            _staff_notice(flow, "客户更正或补充了问题，请结合上文判断。", summary)
        else:
            _staff_notice(flow, "请在 Crisp 核实原消息。", summary)
        return "pending"

    paid_at = payment_context_at(content, now, session.get("lastPaymentAt"))
    if paid_at is None:
        session.pop("lastPaymentAt", None)
    else:
        session["lastPaymentAt"] = paid_at

    reminder = renewal_reminder(session, session_info) if decision.check_renewal and paid_at is None else None
    missed = session.get("lastMissAt")
    following_miss = missed is not None and 0 <= now - missed < REPEAT_SECONDS
    reason = None
    if reminder:
        decision = Reply("续费提醒", reminder[1])
    elif decision.content is None:
        skip = _skip_model(content)
        if skip:
            _staff_notice(flow, skip + "，请结合上文回复。", summary)
            return "pending"
        decision, reason = await _model_reply(session, content, summary)
    elif following_miss and decision.topic in {"问候", "在线咨询"}:
        reason = "客户在未获答复后再次询问"

    if revision != session.get("manualRevision", 0) or _held(events, session):
        flow.append("👤 人工已介入，取消待发回复。")
        return "pending"
    now = time.monotonic()
    if decision and decision.topic == "AI" and is_repeat(session, decision, now):
        reason = "模型重复了近期的答复，已拦截"
    if reason:
        if not following_miss:
            session["lastMissAt"] = now
            _staff_notice(flow, reason + "，请结合上文回复。", summary)
            return "pending"
        flow.append("👤 连续未解决，" + reason + "。")
        decision = MULTI_MISS_REPLY
    if is_repeat(session, decision, now):
        session.pop("lastMissAt", None)
        remember_turn(session, content, decision, now, repeat=True)
        flow.append("💬 近期已回复相同内容，未重复发送。")
        return "handled"

    try:
        await asyncio.to_thread(send_text_to_client, session_id, decision.content)
    except Exception:
        if decision.handoff and revision == session.get("manualRevision", 0):
            pause_automation(session)
        raise
    if reminder:
        session.setdefault("renewalReminderSentAt", {})[reminder[0]] = time.time()
    flow.extend(["", f"💡<b>自动回复</b>（{escape(decision.topic)}）：{escape(decision.content)}"])
    if revision == session.get("manualRevision", 0):
        sent = time.monotonic()
        session.pop("lastMissAt", None)
        remember_turn(session, content, decision, sent)
        record_reply(session, decision, sent)
        if decision.handoff:
            summary = context_summary(session, sent, handoff_text=content) or summary
            record_handoff(session, None, sent, decision=decision)
            _staff_notice(flow, f"请人工跟进，自动回复暂停 {MANUAL_PAUSE_SECONDS // 60} 分钟。", summary)
    return "handoff" if decision.handoff else "answered"


def event_key(data):
    # Both fields are supplied for real Crisp messages. Do not guess from text alone.
    if data.get("timestamp") is not None and data.get("fingerprint") is not None:
        return (data["timestamp"], data["fingerprint"])
    return None


def record_delivery(session, key, state):
    if key is None:
        return
    events = session.setdefault("recentEvents", {})
    events[key] = state
    if len(events) > 64:
        del events[next(iter(events))]


def _state_for(session_id):
    session = callbackContext.bot_data.get(session_id)
    if session is not None:
        return session
    return PENDING_HANDOFFS.get(session_id, {})


async def _notify_text(session, parts, flow, hidden):
    """Escape each message before adding markup. Long batches stay in one thread."""
    bot = callbackContext.bot
    count = len(parts)
    heading = "📠<b>消息推送</b>" + (f"（合并 {count} 条）" if count > 1 else "")
    if hidden:
        body = "🔒 消息可能含密码、验证码或私密链接，内容已隐藏，请在 Crisp 核实。"
    else:
        body = "\n".join(parts)
    # Leave room for the heading and reply, and never split an HTML entity.
    chunks = [escape(body[i:i + 1600]) for i in range(0, len(body), 1600)] or [""]
    chunks[0] = heading + "\n\n🧾<b>消息内容</b>：" + chunks[0]
    if flow:
        note = "\n".join(flow)
        if len(chunks[-1]) + len(note) > 3400:
            chunks.append(note)
        else:
            chunks[-1] += "\n" + note
    for chunk in chunks:
        await bot.send_message(groupId, chunk, message_thread_id=session["topicId"],
                               disable_web_page_preview=True)


async def _mark_read(session_id, events):
    fingerprints = [event["fingerprint"] for event in events if event.get("fingerprint") is not None]
    if not fingerprints:
        return
    try:
        await asyncio.to_thread(
            client.website.mark_messages_read_in_conversation, websiteId, session_id,
            {"from": "user", "origin": "chat", "fingerprints": fingerprints},
        )
    except Exception as error:
        logging.warning("消息已转发，标记已读失败 type=%s", type(error).__name__)


async def sendMessage(data, session_info=None, decision=None, *, events=None, plan=None):
    session_id = data["session_id"]
    session = callbackContext.bot_data[session_id]
    bot = callbackContext.bot
    events = events or [data]
    outcome = "pending"
    if data["type"] == "text":
        parts = [event["content"] for event in events]
        flow = []
        if plan is None:
            plan = BatchPlan(decision) if decision else plan_batch(
                parts, session, config.get("autoreply") or {}, time.monotonic()
            )
        decision = plan.decision
        hidden = decision.topic == "敏感资料"
        prior = session.get("recentEvents", {}).get(event_key(events[0]))
        if prior:
            outcome = prior
            hidden = hidden or prior == "redacted"
            if prior == "answered":
                flow.append("💬 已回复客户，本次仅补发 Telegram 通知。")
            elif prior == "handled":
                flow.append("💬 仅补发 Telegram 通知。")
            else:
                _staff_notice(flow, "请人工跟进，本次仅补发 Telegram 通知。", "")
        else:
            try:
                if not _held(events, session):
                    plan.apply_boundary(session, parts, time.monotonic())
                outcome = await auto_reply(session_id, session, plan.content(parts), decision,
                                           session_info or {}, flow, events, plan.entry)
            except Exception as error:
                logging.warning("自动回复异常 type=%s", type(error).__name__)
                _staff_notice(flow, "未确认答复送达，请在 Crisp 检查会话。", context_summary(session, time.monotonic()))
            # Reserve every fingerprint before notifying Telegram. A retry may be
            # an individual member of the original batch, including a secret.
            for event in events:
                record_delivery(session, event_key(event), "redacted" if hidden else outcome)
        await _notify_text(session, parts, flow, hidden)
    elif is_image(data):
        session["lastImageAt"] = time.monotonic()
        content = data.get("content")
        # Keep photo forwarding limited to the existing file + image MIME format.
        if (data["type"] == "file" and isinstance(content, dict)
                and str(content.get("type", "")).startswith("image/") and content.get("url")):
            try:
                await bot.send_photo(groupId, content["url"], message_thread_id=session["topicId"],
                                     caption="📷 客户截图，请结合上文查看。")
            except Exception as error:
                logging.warning("图片转发失败 type=%s", type(error).__name__)
                await bot.send_message(groupId, "📎 待人工处理，图片转发失败，请在 Crisp 查看原图。",
                                       message_thread_id=session["topicId"])
        else:
            await bot.send_message(groupId, "📷 客户截图，请在 Crisp 中查看原图。",
                                   message_thread_id=session["topicId"])
    else:
        await bot.send_message(groupId, "📎 待人工处理，请在 Crisp 中查看客户附件。",
                               message_thread_id=session["topicId"])
    for event in events:
        record_delivery(session, event_key(event), "forwarded")
    if outcome in {"answered", "handled"} and not _held(events, session):
        await _mark_read(session_id, events)


async def deliver_batch(events):
    """Single lookup and one reply per burst, serialized with profile updates."""
    session_id = events[0]["session_id"]
    async with SESSION_LOCKS.setdefault(session_id, asyncio.Lock()):
        session = _state_for(session_id)
        seen = session.get("recentEvents", {})
        events = [item for item in events if seen.get(event_key(item)) != "forwarded"]
        if not events:
            return
        data = events[0]
        plan = None
        if data["type"] == "text":
            parts = [item["content"] for item in events]
            redact = any(item.get("_redact") or seen.get(event_key(item)) == "redacted" for item in events)
            plan = plan_batch(parts, session, config.get("autoreply") or {}, time.monotonic(), redact=redact)
            data = dict(data, content=plan.content(parts))
        staff_before = session.get("staffTopic")
        session_info = await createSession(data, plan.decision if plan else None)
        current = callbackContext.bot_data[session_id]
        if plan and plan.decision.topic != "敏感资料" and current.get("staffTopic") != staff_before:
            plan = plan_batch(parts, current, config.get("autoreply") or {}, time.monotonic())
        await sendMessage(data, session_info, events=events, plan=plan)


sio = socketio.AsyncClient(reconnection_attempts=5, logger=True)
# Def Event Handlers
@sio.on("connect")
async def connect():
    await sio.emit("authentication", {
        "tier": "plugin",
        "username": config["crisp"]["id"],
        "password": config["crisp"]["key"],
        "events": [
            "message:send",
            "message:received",
            "session:set_email",
            "session:update_verify",
            "session:set_data"
        ]})
@sio.on("unauthorized")
async def unauthorized(data):
    print('Unauthorized: ', data)
@sio.event
async def connect_error():
    print("The connection failed!")
@sio.event
async def disconnect():
    print("Disconnected from server.")
@sio.on("message:send")
async def messageForward(data):
    if data["website_id"] != websiteId or data.get("from", "user") != "user":
        return
    session_id = data["session_id"]
    session = _state_for(session_id)
    status = session.get("recentEvents", {}).get(event_key(data))
    if status == "forwarded":
        return
    paused = session.get("manualUntil", 0) > time.monotonic()
    decision = decide_reply(data["content"], session) if data["type"] == "text" else None
    redact = decision is not None and decision.topic == "敏感资料"
    urgent = not status and decision is not None and urgent_request(decision)
    if urgent:
        # Do not invalidate the original request on a duplicate RTM delivery.
        pending = batcher.pending(session_id)
        key = event_key(data)
        if key is None or all(event_key(item) != key for item in pending):
            # An urgent request splits the queue. Check for credentials split
            # across that boundary before forwarding either half.
            earlier_text = [e for e in pending if e["type"] == "text" and not e.get("_hold")]
            if (decision.topic == "人工" and earlier_text
                    and contains_secret([e["content"] for e in earlier_text] + [data["content"]])):
                redact = True
                for earlier in earlier_text:
                    earlier["_redact"] = True
            for earlier in pending:
                earlier["_hold"] = True
    immediate = paused or urgent or bool(status) or data["type"] != "text"
    await batcher.submit(dict(data, _hold=paused, _redact=redact), immediate=immediate)


@sio.on("message:received")
async def operatorReply(data):
    if data.get("website_id") != websiteId or not is_operator_reply(data):
        return
    session_id = data.get("session_id")
    if not session_id or duplicate_operator_event(OPERATOR_EVENTS, data):
        return
    suppress_pending(session_id)
    session = callbackContext.bot_data.get(session_id)
    text = data.get("content") if data.get("type") == "text" else None
    now = time.monotonic()
    if session is None:
        # The operator may respond before we finish creating the Telegram topic.
        # A pending instruction (e.g. register before transferring a plan)
        # can outlive the ten-minute pause, even without a Telegram topic.
        for key, pending in list(PENDING_HANDOFFS.items()):
            deadline = pending["manualUntil"]
            if (deadline <= now and context_topic(now, None, 0, deadline, pending["staffTopic"]) is None
                    and not active_staff_portal(pending, now)):
                del PENDING_HANDOFFS[key]
        session = PENDING_HANDOFFS.setdefault(session_id, {})
    record_operator(session, text, now)

@sio.on("session:set_data")
async def sessionDataForward(data):
    if data.get("website_id") != websiteId:
        return

    sessionId = data.get("session_id")
    if not sessionId:
        return

    async with SESSION_LOCKS.setdefault(sessionId, asyncio.Lock()):
        await refresh_session(sessionId, data)


async def refresh_session(sessionId, data):
    bot = callbackContext.bot
    botData = callbackContext.bot_data
    session = botData.get(sessionId)
    if session is None:
        event_email = extract_email_from_message(data)
        if event_email:
            PENDING_SESSION_EMAILS[sessionId] = event_email
        return

    event_email = extract_email_from_message(data)
    if event_email:
        session["email"] = event_email

    try:
        session_info = await asyncio.to_thread(build_session_info, sessionId, event_email or session.get("email"))
        metas = session_info["message"]
        await bot.edit_message_text(
            metas,
            groupId,
            session["messageId"],
            reply_markup=changeButton(sessionId, session.get("enableAI", False))
        )
    except Exception as error:
        logging.warning("刷新 Telegram 会话信息失败 session=%s: %s", sessionId, error)

@sio.on("session:set_email")
async def sessionEmailForward(data):
    await sessionDataForward(data)

@sio.on("session:update_verify")
async def sessionVerifyForward(data):
    await sessionDataForward(data)

# Meow!
def getCrispConnectEndpoints():
    url = "https://api.crisp.chat/v1/plugin/connect/endpoints"

    authtier = base64.b64encode(
        (config["crisp"]["id"] + ":" + config["crisp"]["key"]).encode("utf-8")
    ).decode("utf-8")
    payload = ""
    headers = {"X-Crisp-Tier": "plugin", "Authorization": "Basic " + authtier}
    response = requests.request("GET", url, headers=headers, data=payload, timeout=10)
    response.raise_for_status()
    endPoint = json.loads(response.text).get("data").get("socket").get("app")
    return endPoint

# Connecting to Crisp RTM(WSS) Server
async def exec(context: ContextTypes.DEFAULT_TYPE):
    global callbackContext
    callbackContext = context
    # await sendAllUnread()
    if sio.connected:
        return
    await sio.connect(
        getCrispConnectEndpoints(),
        transports="websocket",
        wait_timeout=10,
    )


async def shutdown(application):
    if sio.connected:
        try:
            await asyncio.wait_for(sio.disconnect(), timeout=5)
        except asyncio.TimeoutError:
            logging.warning("Crisp Socket.IO 连接未能在 5 秒内断开，继续停止服务")
        except Exception as error:
            logging.warning("停止 Crisp Socket.IO 连接时出错，继续停止服务: %s", error)
    if batcher is not None:
        await batcher.close()
