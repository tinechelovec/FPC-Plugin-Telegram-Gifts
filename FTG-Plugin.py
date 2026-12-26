from __future__ import annotations

import asyncio
import base64
import copy
import getpass
import html
import hashlib
import inspect
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from contextlib import suppress
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from telebot.apihelper import ApiTelegramException
from telebot.types import InlineKeyboardButton as B
from telebot.types import InlineKeyboardMarkup as K
import tg_bot.CBT as CBT

def _dependency_version_key(value: Any) -> Tuple[int, int, int, int]:
    numbers = [int(item) for item in re.findall('\\d+', str(value or ''))[:4]]
    numbers.extend([0] * (4 - len(numbers)))
    return tuple(numbers[:4])

def _ensure_pyrofork_installed() -> Dict[str, Any]:
    requirements = {'pyrofork': ((2, 3, 69, 0), (3, 0, 0, 0)), 'tgcrypto-pyrofork': ((1, 2, 6, 0), (2, 0, 0, 0)), 'PySocks': ((1, 7, 1, 0), (2, 0, 0, 0))}
    found: Dict[str, Optional[str]] = {}
    outdated: List[str] = []
    for distribution, (minimum, maximum) in requirements.items():
        try:
            version = importlib_metadata.version(distribution)
        except importlib_metadata.PackageNotFoundError:
            version = None
        found[distribution] = version
        key = _dependency_version_key(version)
        if version is None or key < minimum or key >= maximum:
            outdated.append(distribution)
    if not outdated:
        return {'ok': True, 'changed': False, 'versions': found}
    if str(os.getenv('FTG_PYROFORK_AUTO_INSTALL', '1')).strip().lower() in {'0', 'false', 'no', 'off'}:
        return {'ok': False, 'changed': False, 'disabled': True, 'missing': outdated, 'versions': found}
    commands: List[List[str]] = []
    if found.get('pyrofork') is None:
        try:
            ordinary_pyrogram = importlib_metadata.version('Pyrogram')
        except importlib_metadata.PackageNotFoundError:
            ordinary_pyrogram = None
        if ordinary_pyrogram:
            commands.append([sys.executable, '-m', 'pip', 'uninstall', '-y', 'Pyrogram'])
    commands.append([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--upgrade', '--retries', '2', '--timeout', '20', 'pyrofork>=2.3.69,<3.0', 'tgcrypto-pyrofork>=1.2.6,<2.0', 'PySocks>=1.7.1,<2.0'])
    outputs: List[str] = []
    try:
        for command in commands:
            process = subprocess.run(command, capture_output=True, text=True, timeout=240, check=False)
            detail = (process.stdout or process.stderr or '').strip().splitlines()
            outputs.append(detail[-1][:300] if detail else f'exit={process.returncode}')
            if process.returncode != 0:
                raise RuntimeError(outputs[-1])
        return {'ok': True, 'changed': True, 'missing': outdated, 'details': outputs}
    except Exception as exc:
        return {'ok': False, 'changed': False, 'missing': outdated, 'error': str(exc)[:300], 'details': outputs}
_PYROFORK_BOOTSTRAP = _ensure_pyrofork_installed()
try:
    import socks
    from pyrogram import Client, raw
    from pyrogram.errors import FloodWait, PeerFlood, PhoneCodeExpired, PhoneCodeInvalid, PhoneNumberInvalid, PhoneNumberUnoccupied, SessionPasswordNeeded
    PYROFORK_AVAILABLE = hasattr(Client, 'send_gift')
    PYROFORK_ERROR = '' if PYROFORK_AVAILABLE else 'Установлен обычный pyrogram без Telegram Gifts API.'
except Exception as exc:

    class _MissingFloodWait(Exception):
        pass

    class _MissingPeerFlood(Exception):
        pass

    class _MissingPhoneCodeExpired(Exception):
        pass

    class _MissingPhoneCodeInvalid(Exception):
        pass

    class _MissingPhoneNumberInvalid(Exception):
        pass

    class _MissingPhoneNumberUnoccupied(Exception):
        pass

    class _MissingSessionPasswordNeeded(Exception):
        pass
    socks = None
    Client = None
    raw = None
    FloodWait = _MissingFloodWait
    PeerFlood = _MissingPeerFlood
    PhoneCodeExpired = _MissingPhoneCodeExpired
    PhoneCodeInvalid = _MissingPhoneCodeInvalid
    PhoneNumberInvalid = _MissingPhoneNumberInvalid
    PhoneNumberUnoccupied = _MissingPhoneNumberUnoccupied
    SessionPasswordNeeded = _MissingSessionPasswordNeeded
    PYROFORK_AVAILABLE = False
    PYROFORK_ERROR = f'{type(exc).__name__}: {exc}'
NAME = 'FTG-Plugin'
VERSION = '1.1.6'
DESCRIPTION = 'Автоматическая продажа Telegram Gifts через Pyrofork.'
CREDITS = '@tinechelovec'
UUID = '71df8a6e-7912-4c03-a0ac-42688b53601a'
SETTINGS_PAGE = False
CREATOR_URL = 'https://t.me/tinechelovec'
GROUP_URL = 'https://t.me/dev_thc_chat'
CHANNEL_URL = 'https://t.me/by_thc'
GITHUB_URL = 'https://github.com/tinechelovec/FPC-Plugin-Telegram-Gifts'
INSTRUCTION_URL = 'https://teletype.media/@tinechelovec/FTG-Plugin'
ALT_INSTRUCTION_URL = 'https://github.com/tinechelovec/FPC-Plugin-Telegram-Gifts/blob/main/instructions.md'
UPDATE_RAW_URLS = ('https://raw.githubusercontent.com/tinechelovec/FPC-Plugin-Telegram-Gifts/main/FTG-Plugin.py', 'https://raw.githubusercontent.com/tinechelovec/FPC-Plugin-Telegram-Gifts/master/FTG-Plugin.py')
PLUGIN_DIR = Path('storage/plugins/FTG-Plugin')
SESSIONS_DIR = PLUGIN_DIR / 'sessions'
SETTINGS_FILE = PLUGIN_DIR / 'settings.json'
SETTINGS_BACKUP = PLUGIN_DIR / 'settings.json.bak'
CATALOG_FILE = PLUGIN_DIR / 'gifts.json'
ORDERS_FILE = PLUGIN_DIR / 'orders.json'
LOG_FILE = PLUGIN_DIR / 'log.txt'
for directory in (PLUGIN_DIR, SESSIONS_DIR):
    directory.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger(NAME)
logger.setLevel(logging.INFO)
for handler in list(logger.handlers):
    logger.removeHandler(handler)
    with suppress(Exception):
        handler.close()

class _FTGLogFilter(logging.Filter):

    def filter(self, record: logging.LogRecord) -> bool:
        if not str(record.msg).startswith('[FTG-Plugin]'):
            record.msg = f'[FTG-Plugin] {record.msg}'
        return True
logger.addFilter(_FTGLogFilter())
try:
    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8')
    file_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    logger.addHandler(file_handler)
except Exception:
    try:
        file_handler = logging.FileHandler(LOG_FILE, encoding='utf-8')
        file_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
        logger.addHandler(file_handler)
    except Exception:
        pass
logger.propagate = True
if _PYROFORK_BOOTSTRAP.get('changed'):
    logger.info('Pyrofork и зависимости автоматически установлены/обновлены: %s', _PYROFORK_BOOTSTRAP.get('details'))
elif not _PYROFORK_BOOTSTRAP.get('ok'):
    logger.error('Автоустановка Pyrofork не выполнена: %s', _PYROFORK_BOOTSTRAP.get('error') or _PYROFORK_BOOTSTRAP.get('missing'))
DEFAULT_TEMPLATES: Dict[str, str] = {'purchase_created': '✅ Спасибо за покупку!\n🎁 Подарок: {gift_title}\n📦 Количество: {qty}\n\nПришлите Telegram-ник получателя в формате @username.', 'choice_required': '✅ Спасибо за покупку!\n🎁 Лот «{lot_title}» позволяет выбрать подарок.\n\n{choice_options}\n\nОтправьте номер нужного варианта одним сообщением.', 'choice_saved': '✅ Выбран вариант {choice_number}: {gift_title}.', 'anonymous_required': '🥷 Выберите способ отправки подарка:\n1. Анонимно - получатель не увидит имя отправителя.\n2. Не анонимно - получатель увидит имя отправителя.\n\nОтправьте 1 или 2 одним сообщением.', 'anonymous_saved': '✅ Способ отправки выбран: {anonymous_label}.', 'order_username_suggested': 'В заказе указан получатель @{username}.\nОформить {gift_title} × {qty} на этот ник?\n🥷 Отправка: {anonymous_label}\n\nЕсли да, отправьте +. Чтобы изменить получателя, пришлите другой @username.', 'username_valid': 'Проверьте данные заказа #{order_id}:\n🎁 {gift_title} × {qty}\n👤 Получатель: @{username}\n🥷 Отправка: {anonymous_label}\n\nЕсли всё верно, отправьте +. Чтобы изменить получателя, пришлите другой @username.', 'sending': '🚚 Отправляю {gift_title} × {qty} пользователю @{username}…', 'sent': '🎉 Готово! Отправлено: {gift_title} × {qty} пользователю @{username}.\n\nПодтвердите выполнение заказа и, если всё хорошо, оставьте отзыв: {order_url}', 'partial': '⚠️ Отправлено только {sent_qty} из {qty}. Автоматическая выдача остановлена. Не подтверждайте заказ до ответа продавца.', 'failed': '⚠️ Подарок не отправлен. Причина: {reason}. Ожидайте ответа продавца.', 'uncertain': '⚠️ Telegram не подтвердил результат операции. Повторная отправка отключена, чтобы не выдать подарок дважды. Продавец проверит операцию вручную.', 'closed': 'Спасибо за подтверждение заказа #{order_id}!'}
DEFAULT_SETTINGS: Dict[str, Any] = {'schema': 5, 'owner_chat_id': None, 'plugin_enabled': True, 'accounts': [], 'category_ids': [3064, 2418], 'mappings': [], 'lot_cache': [], 'anonymous_mode': 'on', 'signature_mode': 'off', 'signature_text': '', 'require_plus': True, 'auto_refund': False, 'auto_switch': True, 'precheck_balance': True, 'min_total_stars': 0, 'auto_deactivate_on_flood': False, 'queue_mode': 1, 'username_from_order': True, 'notify_lots_disabled': True, 'notify_errors': True, 'notify_new_gifts': True, 'notify_order_issues': True, 'min_send_delay': 0.5, 'per_recipient_delay': 1.5, 'send_jitter': 0.15, 'burst_window': 10.0, 'burst_max': 10, 'flood_extra_sleep': 1.0, 'spamblock_pause': 21600, 'network_pause': 30, 'balance_cache_seconds': 10, 'catalog_refresh_seconds': 300, 'max_gifts_per_order': 50, 'templates': copy.deepcopy(DEFAULT_TEMPLATES)}
_IO_LOCK = threading.RLock()
_CONFIG_LOCK = threading.RLock()
_ORDERS_LOCK = threading.RLock()
_FSM_LOCK = threading.RLock()
_JOB_LOCK = threading.RLock()
_CONFIG: Dict[str, Any] = {}
_ORDERS: Dict[str, Dict[str, Any]] = {}
_FSM: Dict[int, Dict[str, Any]] = {}
_LOT_UI: Dict[int, Dict[str, Any]] = {}
_ACTIVE_JOBS: Dict[str, Future] = {}
_PROCESSING_ORDERS: set[str] = set()
_NOTIFICATION_TS: Dict[str, float] = {}
_CARDINAL: Any = None
_STOP_EVENT = threading.Event()
_DELIVERY_LOCK = threading.RLock()
_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix='FTG')

def _atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)

def _load_json(path: Path, default: Any, backup: Optional[Path]=None) -> Any:
    with _IO_LOCK:
        for candidate in (path, backup):
            if not candidate or not candidate.exists():
                continue
            try:
                with candidate.open('r', encoding='utf-8') as handle:
                    return json.load(handle)
            except Exception:
                logger.exception('Не удалось прочитать %s', candidate)
        return copy.deepcopy(default)

def _save_json(path: Path, payload: Any, backup: Optional[Path]=None) -> None:
    with _IO_LOCK:
        if backup and path.exists():
            with suppress(Exception):
                shutil.copy2(path, backup)
        _atomic_json(path, payload)

def _merge_settings(raw_settings: Any) -> Dict[str, Any]:
    result = copy.deepcopy(DEFAULT_SETTINGS)
    if isinstance(raw_settings, dict):
        for key in result:
            if key in raw_settings:
                result[key] = raw_settings[key]
        if 'anonymous_mode' not in raw_settings and isinstance(raw_settings.get('anonymous_gifts'), bool):
            result['anonymous_mode'] = 'on' if raw_settings['anonymous_gifts'] else 'off'
    raw_accounts = result.get('accounts')
    result['accounts'] = [x for x in raw_accounts if isinstance(x, dict)][:5] if isinstance(raw_accounts, list) else []
    normalized_mappings: List[Dict[str, Any]] = []
    raw_mappings = result.get('mappings') if isinstance(result.get('mappings'), list) else []
    for raw_mapping in raw_mappings:
        if not isinstance(raw_mapping, dict) or not str(raw_mapping.get('lot_id', '')).isdigit():
            continue
        mapping = dict(raw_mapping)
        mapping['lot_id'] = int(mapping['lot_id'])
        mode = str(mapping.get('mode') or 'single').lower()
        if mode not in {'single', 'combo', 'choice'}:
            mode = 'single'
        mapping['mode'] = mode
        if not isinstance(mapping.get('items'), list) and mapping.get('gift_id'):
            mapping['items'] = [{'gift_id': int(mapping['gift_id']), 'quantity': max(1, int(mapping.get('gifts_per_unit', 1) or 1))}]
        clean_items: List[Dict[str, int]] = []
        for item in mapping.get('items', []) if isinstance(mapping.get('items'), list) else []:
            try:
                gift_id = int(item.get('gift_id'))
                quantity = max(1, min(100, int(item.get('quantity', 1))))
                clean_items.append({'gift_id': gift_id, 'quantity': quantity})
            except Exception:
                continue
        clean_options: List[Dict[str, int]] = []
        for item in mapping.get('options', []) if isinstance(mapping.get('options'), list) else []:
            try:
                gift_id = int(item.get('gift_id'))
                quantity = max(1, min(100, int(item.get('quantity', 1))))
                clean_options.append({'gift_id': gift_id, 'quantity': quantity})
            except Exception:
                continue
        mapping['items'] = clean_items
        mapping['options'] = clean_options
        mapping['active'] = bool(mapping.get('active', True))
        normalized_mappings.append(mapping)
    result['mappings'] = normalized_mappings
    raw_lot_cache = result.get('lot_cache') if isinstance(result.get('lot_cache'), list) else []
    result['lot_cache'] = [x for x in raw_lot_cache if isinstance(x, dict) and str(x.get('lot_id', '')).isdigit()]
    raw_categories = result.get('category_ids') if isinstance(result.get('category_ids'), (list, tuple, set)) else []
    result['category_ids'] = [int(x) for x in raw_categories if str(x).isdigit()]
    if not result['category_ids']:
        result['category_ids'] = [3064, 2418]
    for key in ('plugin_enabled', 'require_plus', 'auto_refund', 'auto_switch', 'precheck_balance', 'auto_deactivate_on_flood', 'username_from_order', 'notify_lots_disabled', 'notify_errors', 'notify_new_gifts', 'notify_order_issues'):
        if not isinstance(result.get(key), bool):
            result[key] = DEFAULT_SETTINGS[key]
    anonymous_mode = str(result.get('anonymous_mode') or 'on').strip().lower()
    if anonymous_mode not in {'on', 'off', 'buyer'}:
        anonymous_mode = 'on'
    result['anonymous_mode'] = anonymous_mode
    signature_mode = str(result.get('signature_mode') or 'off').strip().lower()
    if signature_mode not in {'off', 'owner', 'buyer'}:
        signature_mode = 'off'
    signature_text = re.sub(r'\s+', ' ', str(result.get('signature_text') or '')).strip()
    while len(signature_text.encode('utf-16-le')) // 2 > 128:
        signature_text = signature_text[:-1]
    if signature_mode == 'owner' and not signature_text:
        signature_mode = 'off'
    result['signature_mode'] = signature_mode
    result['signature_text'] = signature_text
    numeric_limits = {'min_total_stars': (0, 10000000, int), 'queue_mode': (1, 3, int), 'min_send_delay': (0.0, 120.0, float), 'per_recipient_delay': (0.0, 600.0, float), 'send_jitter': (0.0, 30.0, float), 'burst_window': (1.0, 3600.0, float), 'burst_max': (1, 100, int), 'flood_extra_sleep': (0.0, 600.0, float), 'spamblock_pause': (60, 604800, int), 'network_pause': (1, 3600, int), 'balance_cache_seconds': (1, 3600, int), 'catalog_refresh_seconds': (60, 86400, int), 'max_gifts_per_order': (1, 500, int)}
    for key, (minimum, maximum, converter) in numeric_limits.items():
        try:
            value = converter(result.get(key))
            if not minimum <= value <= maximum:
                raise ValueError(key)
            result[key] = value
        except (TypeError, ValueError, OverflowError):
            result[key] = DEFAULT_SETTINGS[key]
    result['precheck_balance'] = True
    result['schema'] = DEFAULT_SETTINGS['schema']
    templates = copy.deepcopy(DEFAULT_TEMPLATES)
    if isinstance(result.get('templates'), dict):
        templates.update({str(k): str(v) for k, v in result['templates'].items() if k in templates})
    result['templates'] = templates
    return result

def _load_state() -> None:
    global _CONFIG, _ORDERS
    with _CONFIG_LOCK:
        _CONFIG = _merge_settings(_load_json(SETTINGS_FILE, DEFAULT_SETTINGS, SETTINGS_BACKUP))
    raw_orders = _load_json(ORDERS_FILE, {})
    with _ORDERS_LOCK:
        _ORDERS = raw_orders if isinstance(raw_orders, dict) else {}

def _cfg() -> Dict[str, Any]:
    with _CONFIG_LOCK:
        return copy.deepcopy(_CONFIG)

def _set_cfg(**updates: Any) -> Dict[str, Any]:
    global _CONFIG
    with _CONFIG_LOCK:
        current = copy.deepcopy(_CONFIG)
        current.update(updates)
        _CONFIG = _merge_settings(current)
        _save_json(SETTINGS_FILE, _CONFIG, SETTINGS_BACKUP)
        return copy.deepcopy(_CONFIG)

def _save_orders() -> None:
    with _ORDERS_LOCK:
        _save_json(ORDERS_FILE, _ORDERS)

def _update_order(order_id: Any, **updates: Any) -> Dict[str, Any]:
    key = str(order_id).lstrip('#')
    with _ORDERS_LOCK:
        record = dict(_ORDERS.get(key) or {})
        record.update(updates)
        record['order_id'] = key
        record['updated_at'] = int(time.time())
        _ORDERS[key] = record
        _save_json(ORDERS_FILE, _ORDERS)
        return dict(record)

def _order_record(order_id: Any) -> Dict[str, Any]:
    with _ORDERS_LOCK:
        return dict(_ORDERS.get(str(order_id).lstrip('#')) or {})

def _h(value: Any) -> str:
    return html.escape(str(value), quote=False)

def _bool_label(value: Any) -> str:
    return '🟢 Включено' if bool(value) else '🔴 Выключено'
ANONYMOUS_MODE_ON = 'on'
ANONYMOUS_MODE_OFF = 'off'
ANONYMOUS_MODE_BUYER = 'buyer'

def _anonymous_mode(settings: Optional[Dict[str, Any]]=None) -> str:
    selected = str((settings or _cfg()).get('anonymous_mode') or ANONYMOUS_MODE_ON).strip().lower()
    return selected if selected in {ANONYMOUS_MODE_ON, ANONYMOUS_MODE_OFF, ANONYMOUS_MODE_BUYER} else ANONYMOUS_MODE_ON

def _anonymous_mode_label(mode: Optional[str]=None) -> str:
    selected = _anonymous_mode() if mode is None else str(mode).strip().lower()
    return {ANONYMOUS_MODE_ON: 'ВКЛ', ANONYMOUS_MODE_OFF: 'ВЫКЛ', ANONYMOUS_MODE_BUYER: 'ВЫБОР ПОКУПАТЕЛЯ'}.get(selected, 'ВКЛ')

def _anonymous_value_label(value: Any) -> str:
    return 'анонимно' if bool(value) else 'не анонимно'

def _order_anonymous_value(record: Dict[str, Any]) -> Optional[bool]:
    value = record.get('anonymous')
    if isinstance(value, bool):
        return value
    mode = str(record.get('anonymous_mode') or _anonymous_mode()).strip().lower()
    if mode == ANONYMOUS_MODE_BUYER:
        return None
    return mode != ANONYMOUS_MODE_OFF

SIGNATURE_MODE_OFF = 'off'
SIGNATURE_MODE_OWNER = 'owner'
SIGNATURE_MODE_BUYER = 'buyer'
SIGNATURE_MESSAGE_MAX = 128

def _signature_mode(settings: Optional[Dict[str, Any]]=None) -> str:
    selected = str((settings or _cfg()).get('signature_mode') or SIGNATURE_MODE_OFF).strip().lower()
    return selected if selected in {SIGNATURE_MODE_OFF, SIGNATURE_MODE_OWNER, SIGNATURE_MODE_BUYER} else SIGNATURE_MODE_OFF

def _signature_mode_label(mode: Optional[str]=None) -> str:
    selected = _signature_mode() if mode is None else str(mode).strip().lower()
    return {
        SIGNATURE_MODE_OFF: 'БЕЗ ПОДПИСИ',
        SIGNATURE_MODE_OWNER: 'МОЯ ПОДПИСЬ',
        SIGNATURE_MODE_BUYER: 'ВЫБОР ПОКУПАТЕЛЯ',
    }.get(selected, 'БЕЗ ПОДПИСИ')

def _gift_message_length(value: Any) -> int:
    return len(str(value or '').encode('utf-16-le')) // 2

def _normalize_signature(value: Any) -> str:
    return re.sub(r'\s+', ' ', str(value or '')).strip()

def _signature_text(settings: Optional[Dict[str, Any]]=None) -> str:
    return _normalize_signature((settings or _cfg()).get('signature_text') or '')

def _short_error(exc: Any, limit: int=320) -> str:
    text = re.sub('\\s+', ' ', str(exc or 'неизвестная ошибка')).strip()
    return text[:limit]

def _exc_details(exc: BaseException, limit: int=320) -> str:
    return f'{type(exc).__name__}: {_short_error(exc, limit)}'

def _format_duration(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: List[str] = []
    if hours:
        parts.append(f'{hours}ч')
    if minutes:
        parts.append(f'{minutes}м')
    if secs or not parts:
        parts.append(f'{secs}с')
    return ' '.join(parts)

def _mask_proxy(proxy: Any) -> str:
    if not isinstance(proxy, dict) or not proxy.get('hostname'):
        return 'нет'
    scheme = str(proxy.get('scheme') or 'proxy').lower()
    host = str(proxy.get('hostname') or '?')
    port = str(proxy.get('port') or '?')
    has_auth = 'да' if (proxy.get('username') or proxy.get('password')) else 'нет'
    return f'{scheme}://{host}:{port} (auth={has_auth})'

def _order_log(level: str, order_id: Any, stage: str, **details: Any) -> None:
    parts = [f"FTG | Заказ #{str(order_id or 'неизвестен').lstrip('#')} | {stage}"]
    for key, value in details.items():
        if value is None or value == '':
            continue
        clean = re.sub('\\s+', ' ', str(value)).strip()[:300]
        parts.append(f'{key}={clean}')
    log_method = getattr(logger, str(level).lower(), logger.info)
    log_method(' | '.join(parts))

def _safe_edit(bot: Any, call: Any, text: str, keyboard: Optional[K]=None) -> None:
    try:
        bot.edit_message_text(text, call.message.chat.id, call.message.id, parse_mode='HTML', reply_markup=keyboard, disable_web_page_preview=True)
    except ApiTelegramException as exc:
        if 'message is not modified' not in str(exc).lower():
            bot.send_message(call.message.chat.id, text, parse_mode='HTML', reply_markup=keyboard, disable_web_page_preview=True)
    except Exception:
        logger.debug('Не удалось изменить сообщение меню.', exc_info=True)

def _safe_delete(bot: Any, chat_id: Any, message_id: Any) -> None:
    if not message_id:
        return
    with suppress(Exception):
        bot.delete_message(chat_id, message_id)

def _answer(bot: Any, call: Any, text: str='', alert: bool=False) -> None:
    with suppress(Exception):
        bot.answer_callback_query(call.id, text=text, show_alert=alert)

def _send_funpay(cardinal: Any, chat_id: Any, text: str) -> bool:
    try:
        cardinal.send_message(chat_id, text)
        return True
    except Exception as first_exc:
        logger.warning('cardinal.send_message(%s) не сработал (%s), пробую cardinal.account.send_message.', chat_id, _exc_details(first_exc))
        try:
            cardinal.account.send_message(chat_id, text)
            return True
        except Exception as exc:
            logger.error('Не удалось отправить сообщение в чат FunPay %s: primary=%s | fallback=%s', chat_id, _exc_details(first_exc), _exc_details(exc))
            return False

def _template(key: str, **values: Any) -> str:
    template = str(_cfg().get('templates', {}).get(key) or DEFAULT_TEMPLATES.get(key, ''))
    safe_values = {name: str(value) for name, value in values.items()}
    try:
        return template.format(**safe_values)
    except Exception:
        logger.warning('Ошибка форматирования шаблона %s', key)
        return DEFAULT_TEMPLATES.get(key, template).format(**safe_values)

def _schedule_job(key: str, function: Any, *args: Any, **kwargs: Any) -> bool:
    with _JOB_LOCK:
        old = _ACTIVE_JOBS.get(key)
        if old and (not old.done()):
            return False
        future = _WORKERS.submit(function, *args, **kwargs)
        _ACTIVE_JOBS[key] = future

        def cleanup(done: Future) -> None:
            with _JOB_LOCK:
                if _ACTIVE_JOBS.get(key) is done:
                    _ACTIVE_JOBS.pop(key, None)
        future.add_done_callback(cleanup)
        return True
_load_state()

class AsyncBridge:

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.started = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name='FTG-Pyrofork')
        self.thread.start()
        self.started.wait(timeout=5)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.started.set()
        self.loop.run_forever()

    def submit(self, coroutine: Any) -> Future:
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    def call(self, coroutine: Any, timeout: float=45.0) -> Any:
        return self.submit(coroutine).result(timeout=timeout)

    def close(self) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)

class SendLimiter:

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.last_any = 0.0
        self.last_by_recipient: Dict[str, float] = {}
        self.burst: deque[float] = deque()
        self.pause_until = 0.0

    def pause(self, seconds: float) -> None:
        self.pause_until = max(self.pause_until, time.monotonic() + max(0.0, float(seconds)))

    async def wait(self, recipient: str) -> None:
        async with self.lock:
            settings = _cfg()
            while True:
                now = time.monotonic()
                window = max(0.0, float(settings.get('burst_window', 10.0)))
                burst_max = max(1, int(settings.get('burst_max', 10)))
                while self.burst and now - self.burst[0] >= window:
                    self.burst.popleft()
                delay = max(0.0, self.pause_until - now)
                delay = max(delay, float(settings.get('min_send_delay', 0.5)) - (now - self.last_any))
                last_recipient = self.last_by_recipient.get(recipient.lower(), 0.0)
                delay = max(delay, float(settings.get('per_recipient_delay', 1.5)) - (now - last_recipient))
                if window > 0 and len(self.burst) >= burst_max:
                    delay = max(delay, window - (now - self.burst[0]))
                if delay <= 0:
                    break
                jitter = max(0.0, float(settings.get('send_jitter', 0.15)))
                await asyncio.sleep(delay + (random.uniform(0, jitter) if jitter else 0.0))
            now = time.monotonic()
            self.last_any = now
            self.last_by_recipient[recipient.lower()] = now
            self.burst.append(now)

class PeerResolveError(RuntimeError):

    def __init__(self, status: str, reason: str, detail: str='') -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.detail = detail or reason

class TelegramGiftService:
    PEER_CACHE_TTL = 600.0

    def __init__(self, bridge: AsyncBridge) -> None:
        self.bridge = bridge
        self.runtimes: List[Dict[str, Any]] = []
        self.active_index = 0
        self.lock: Optional[asyncio.Lock] = None

    def _ensure_lock(self) -> asyncio.Lock:
        if self.lock is None:
            self.lock = asyncio.Lock()
        return self.lock

    async def _stop_all_unlocked(self) -> None:
        for runtime in self.runtimes:
            client = runtime.get('client')
            session_name = runtime.get('account', {}).get('session_name')
            if client is not None:
                try:
                    await client.stop()
                except Exception as exc:
                    logger.debug('Ошибка при остановке сессии %s: %s', session_name, _exc_details(exc))
        self.runtimes = []

    async def stop_all(self) -> None:
        async with self._ensure_lock():
            await self._stop_all_unlocked()

    async def rebuild(self, accounts: List[Dict[str, Any]]) -> Dict[str, str]:
        async with self._ensure_lock():
            await self._stop_all_unlocked()
            statuses: Dict[str, str] = {}
            if not PYROFORK_AVAILABLE:
                logger.error('Запуск Telegram-сессий невозможен: %s', PYROFORK_ERROR)
                return {str(a.get('id')): f'error: {PYROFORK_ERROR}' for a in accounts}
            logger.info('Запуск/перезапуск Telegram-сессий: всего в конфиге %s', len(accounts[:5]))
            for account in accounts[:5]:
                account_id = str(account.get('id'))
                session_name = str(account.get('session_name') or account_id)
                if not account.get('enabled', True):
                    statuses[account_id] = 'disabled'
                    logger.info('Telegram-сессия %s пропущена: отключена в настройках.', session_name)
                    continue
                proxy_info = _mask_proxy(account.get('proxy'))
                try:
                    client = Client(session_name, api_id=int(account['api_id']), api_hash=str(account['api_hash']), workdir=str(SESSIONS_DIR), proxy=account.get('proxy') or None, no_updates=True, sleep_threshold=0)
                    runtime = {
                        'account': copy.deepcopy(account),
                        'client': client,
                        'alive': False,
                        'cooldown_until': 0.0,
                        'cooldown_reason': '',
                        'resolve_cooldown_until': 0.0,
                        'search_cooldown_until': 0.0,
                        'catalog_cooldown_until': 0.0,
                        'peer_cache': {},
                        'limiter': SendLimiter(),
                        'balance': None,
                        'balance_ts': 0.0,
                        'last_error': '',
                    }
                    self.runtimes.append(runtime)
                    authorized = await client.connect()
                    if not authorized:
                        await client.disconnect()
                        raise RuntimeError('Сессия не авторизована. Подключите аккаунт заново через меню плагина.')
                    await client.disconnect()
                    await client.start()
                    me = await client.get_me()
                    runtime['alive'] = True
                    runtime['display'] = f'@{me.username}' if getattr(me, 'username', None) else str(me.first_name)
                    runtime['tg_user_id'] = int(me.id)
                    initial_balance = await self._balance(runtime, force=True)
                    statuses[account_id] = 'online'
                    logger.info(
                        'Telegram-сессия %s запущена: %s | tg_id=%s | api_id=%s | прокси=%s | баланс=%s',
                        session_name,
                        runtime['display'],
                        runtime['tg_user_id'],
                        account.get('api_id'),
                        proxy_info,
                        f'{initial_balance}⭐️' if isinstance(initial_balance, int) else 'не получен',
                    )
                except Exception as exc:
                    err_text = _exc_details(exc)
                    statuses[account_id] = f'error: {_short_error(exc)}'
                    if self.runtimes and self.runtimes[-1].get('account', {}).get('id') == account.get('id'):
                        self.runtimes[-1]['last_error'] = err_text
                        with suppress(Exception):
                            if getattr(self.runtimes[-1].get('client'), 'is_connected', False):
                                await self.runtimes[-1]['client'].disconnect()
                    logger.error('Не удалось запустить Telegram-сессию %s (api_id=%s, прокси=%s): %s', session_name, account.get('api_id'), proxy_info, err_text, exc_info=True)
            self.active_index = 0
            return statuses

    def snapshot(self) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        now = time.time()
        for runtime in self.runtimes:
            client = runtime.get('client')
            result.append({
                'id': runtime.get('account', {}).get('id'),
                'session_name': runtime.get('account', {}).get('session_name'),
                'alive': bool(runtime.get('alive')),
                'is_connected': bool(getattr(client, 'is_connected', False)) if client is not None else False,
                'display': runtime.get('display'),
                'balance': runtime.get('balance'),
                'cooldown': max(0, int(float(runtime.get('cooldown_until', 0)) - now)),
                'cooldown_reason': runtime.get('cooldown_reason', ''),
                'resolve_cooldown': max(0, int(float(runtime.get('resolve_cooldown_until', 0)) - now)),
                'search_cooldown': max(0, int(float(runtime.get('search_cooldown_until', 0)) - now)),
                'last_error': runtime.get('last_error', ''),
            })
        return result

    def _runtime_diagnostics(self) -> str:
        if not self.runtimes:
            return 'сессии не загружены (0)'
        now = time.time()
        items: List[str] = []
        for runtime in self.runtimes:
            session = runtime.get('account', {}).get('session_name') or '?'
            display = runtime.get('display') or '?'
            alive = bool(runtime.get('alive'))
            connected = bool(getattr(runtime.get('client'), 'is_connected', False))
            cd = max(0, int(float(runtime.get('cooldown_until', 0)) - now))
            res_cd = max(0, int(float(runtime.get('resolve_cooldown_until', 0)) - now))
            srch_cd = max(0, int(float(runtime.get('search_cooldown_until', 0)) - now))
            bal = runtime.get('balance')
            last_err = str(runtime.get('last_error') or '')[:100]
            parts = [f'{session}({display}): alive={alive}', f'conn={connected}']
            if cd > 0:
                parts.append(f'global_cd={_format_duration(cd)}')
            if res_cd > 0:
                parts.append(f'resolve_fw={_format_duration(res_cd)}')
            if srch_cd > 0:
                parts.append(f'search_fw={_format_duration(srch_cd)}')
            if isinstance(bal, int):
                parts.append(f'stars={bal}')
            if last_err:
                parts.append(f'err={last_err}')
            items.append(' '.join(parts))
        return ' ; '.join(items)

    def _candidate_indices(self) -> List[int]:
        if not self.runtimes:
            return []
        start = min(self.active_index, len(self.runtimes) - 1)
        return [start] + [i for i in range(len(self.runtimes)) if i != start]

    def _usable(self, runtime: Dict[str, Any]) -> bool:
        return bool(runtime.get('alive')) and time.time() >= float(runtime.get('cooldown_until', 0))

    async def _balance(self, runtime: Dict[str, Any], force: bool=False) -> Optional[int]:
        ttl = max(1.0, float(_cfg().get('balance_cache_seconds', 10)))
        if not force and runtime.get('balance') is not None and (time.time() - runtime.get('balance_ts', 0) < ttl):
            return int(runtime['balance'])
        session = runtime.get('account', {}).get('session_name')
        display = runtime.get('display') or session
        try:
            value = await asyncio.wait_for(runtime['client'].get_stars_balance(), timeout=25)
            balance = int(value)
            runtime['balance'] = balance
            runtime['balance_ts'] = time.time()
            return balance
        except Exception as exc:
            kind = self._classify_error(exc)
            detail = _exc_details(exc)
            runtime['last_error'] = f'get_stars_balance: {detail}'
            connected = bool(getattr(runtime.get('client'), 'is_connected', False))
            logger.warning(
                'Не удалось получить баланс Stars | сессия=%s (%s) | категория=%s | connected=%s | ошибка=%s',
                session,
                display,
                kind,
                connected,
                detail,
            )
            if kind == 'auth':
                runtime['alive'] = False
                logger.error('Сессия %s (%s) помечена неактивной из-за ошибки авторизации: %s', session, display, detail)
            return None

    async def balances(self) -> Dict[str, Optional[int]]:
        output: Dict[str, Optional[int]] = {}
        for runtime in list(self.runtimes):
            if runtime.get('alive'):
                output[str(runtime['account']['id'])] = await self._balance(runtime, force=True)
        return output

    @staticmethod
    def _entity_matches_username(entity: Any, target_lower: str) -> bool:
        primary = getattr(entity, 'username', None)
        if primary and str(primary).lstrip('@').lower() == target_lower:
            return True
        for entry in getattr(entity, 'usernames', None) or []:
            if getattr(entry, 'active', True) is False:
                continue
            uname = getattr(entry, 'username', None)
            if uname and str(uname).lstrip('@').lower() == target_lower:
                return True
        return False

    @classmethod
    def _extract_peer_from_entities(cls, target_lower: str, users: Iterable[Any], chats: Iterable[Any]) -> Tuple[Optional[Any], Optional[int], str]:
        if raw is None:
            return (None, None, '')
        for user in users or []:
            if not cls._entity_matches_username(user, target_lower):
                continue
            if getattr(user, 'deleted', False):
                continue
            user_id = getattr(user, 'id', None)
            access_hash = getattr(user, 'access_hash', None)
            if user_id is not None and access_hash is not None:
                peer_type = 'bot' if getattr(user, 'bot', False) else 'user'
                return (raw.types.InputPeerUser(user_id=int(user_id), access_hash=int(access_hash)), int(user_id), peer_type)
        for chat in chats or []:
            if not cls._entity_matches_username(chat, target_lower):
                continue
            chat_id = getattr(chat, 'id', None)
            access_hash = getattr(chat, 'access_hash', None)
            if chat_id is not None and access_hash is not None:
                return (raw.types.InputPeerChannel(channel_id=int(chat_id), access_hash=int(access_hash)), int(chat_id), 'channel')
        return (None, None, '')

    def _cache_peer(self, runtime: Dict[str, Any], key: str, peer: Any, source: str, peer_id: Any=None, peer_type: str='') -> None:
        cache = runtime.setdefault('peer_cache', {})
        if len(cache) > 500:
            now = time.time()
            expired = [k for k, v in cache.items() if now - float(v.get('ts', 0)) > self.PEER_CACHE_TTL]
            for k in expired:
                cache.pop(k, None)
            if len(cache) > 500:
                oldest = sorted(cache.items(), key=lambda item: float(item[1].get('ts', 0)))[:100]
                for k, _ in oldest:
                    cache.pop(k, None)
        cache[key] = {'peer': peer, 'ts': time.time(), 'source': source, 'peer_id': peer_id, 'peer_type': peer_type}

    async def _resolve_peer_for_runtime(
        self,
        runtime: Dict[str, Any],
        username: str,
        allow_search: bool=True,
        allow_dialogs: bool=True,
        bypass_cache: bool=False,
    ) -> Dict[str, Any]:
        normalized = username.lstrip('@').strip()
        key = normalized.lower()
        client = runtime['client']
        session = runtime.get('account', {}).get('session_name')
        display = runtime.get('display') or session
        now = time.time()

        if not bypass_cache:
            cached = runtime.get('peer_cache', {}).get(key)
            if cached and now - float(cached.get('ts', 0)) < self.PEER_CACHE_TTL:
                logger.info(
                    'Ник @%s взят из кэша памяти | сессия=%s (%s) | источник=%s | peer_id=%s',
                    normalized,
                    session,
                    display,
                    cached.get('source'),
                    cached.get('peer_id'),
                )
                return {
                    'ok': True,
                    'peer': cached['peer'],
                    'method': f"cache:{cached.get('source', 'memory')}",
                    'peer_id': cached.get('peer_id'),
                    'peer_type': cached.get('peer_type', ''),
                }

            storage = getattr(client, 'storage', None)
            getter = getattr(storage, 'get_peer_by_username', None)
            if callable(getter):
                try:
                    stored_peer = getter(key)
                    if inspect.isawaitable(stored_peer):
                        stored_peer = await stored_peer
                    if stored_peer is not None:
                        peer_id = getattr(stored_peer, 'user_id', getattr(stored_peer, 'channel_id', getattr(stored_peer, 'chat_id', None)))
                        self._cache_peer(runtime, key, stored_peer, 'sqlite_storage', peer_id=peer_id, peer_type=type(stored_peer).__name__)
                        logger.info(
                            'Ник @%s найден в локальной базе сессии (SQLite) | сессия=%s (%s) | peer=%s | peer_id=%s',
                            normalized,
                            session,
                            display,
                            type(stored_peer).__name__,
                            peer_id,
                        )
                        return {'ok': True, 'peer': stored_peer, 'method': 'sqlite_storage', 'peer_id': peer_id, 'peer_type': type(stored_peer).__name__}
                except KeyError:
                    pass
                except Exception as exc:
                    logger.debug('Локальный SQLite-кэш peer для @%s на %s не сработал: %s', normalized, session, _exc_details(exc))

        had_flood = False
        flood_details: List[str] = []
        last_error = ''
        resolve_wait = float(runtime.get('resolve_cooldown_until', 0.0)) - time.time()

        if resolve_wait <= 0:
            try:
                if bypass_cache and raw is not None:
                    resolved = await asyncio.wait_for(client.invoke(raw.functions.contacts.ResolveUsername(username=normalized)), timeout=20)
                    peer, peer_id, peer_type = self._extract_peer_from_entities(key, getattr(resolved, 'users', None) or [], getattr(resolved, 'chats', None) or [])
                    if peer is None:
                        raise RuntimeError('USERNAME_NOT_OCCUPIED')
                else:
                    peer = await asyncio.wait_for(client.resolve_peer(normalized), timeout=20)
                    peer_id = getattr(peer, 'user_id', getattr(peer, 'channel_id', getattr(peer, 'chat_id', None)))
                    peer_type = type(peer).__name__
                self._cache_peer(runtime, key, peer, 'resolve_peer', peer_id=peer_id, peer_type=peer_type)
                logger.info(
                    'Ник @%s подтверждён через ResolveUsername | сессия=%s (%s) | peer=%s | peer_id=%s',
                    normalized,
                    session,
                    display,
                    peer_type,
                    peer_id,
                )
                return {'ok': True, 'peer': peer, 'method': 'resolve_peer', 'peer_id': peer_id, 'peer_type': peer_type}
            except Exception as exc:
                kind = self._classify_error(exc)
                detail = _exc_details(exc)
                last_error = detail
                logger.warning(
                    'ResolveUsername не удался | ник=@%s | сессия=%s (%s) | категория=%s | connected=%s | ошибка=%s',
                    normalized,
                    session,
                    display,
                    kind,
                    bool(getattr(client, 'is_connected', False)),
                    detail,
                )
                if kind == 'recipient':
                    return {'ok': False, 'status': 'not_found', 'reason': 'Пользователь с таким @username не найден.', 'detail': detail}
                if kind == 'flood':
                    seconds = self._apply_method_flood(runtime, 'resolve_username', exc)
                    had_flood = True
                    flood_details.append(f'ResolveUsername: {_format_duration(seconds)}')
                elif kind == 'auth':
                    runtime['alive'] = False
                    runtime['last_error'] = f'resolve_username: {detail}'
                    return {'ok': False, 'status': 'auth', 'reason': 'Telegram-сессия недействительна или разлогинена.', 'detail': detail}
                elif kind == 'network':
                    runtime['last_error'] = f'resolve_username: {detail}'
                    return {'ok': False, 'status': 'network', 'reason': f'Сетевая ошибка Telegram: {_short_error(exc)}', 'detail': detail}
                else:
                    runtime['last_error'] = f'resolve_username: {detail}'
        else:
            had_flood = True
            flood_details.append(f'ResolveUsername: {_format_duration(resolve_wait)}')
            logger.info(
                'ResolveUsername пропущен (FloodWait ещё %s) | ник=@%s | сессия=%s (%s)%s',
                _format_duration(resolve_wait),
                normalized,
                session,
                display,
                ' | перехожу к резервному поиску' if allow_search else '',
            )

        search_ran_clean = False
        if allow_search and raw is not None:
            search_wait = float(runtime.get('search_cooldown_until', 0.0)) - time.time()
            if search_wait <= 0:
                try:
                    logger.info('Пробую резервный поиск contacts.Search | ник=@%s | сессия=%s (%s)', normalized, session, display)
                    found = await asyncio.wait_for(client.invoke(raw.functions.contacts.Search(q=normalized, limit=10)), timeout=20)
                    users = getattr(found, 'users', None) or []
                    chats = getattr(found, 'chats', None) or []
                    peer, peer_id, peer_type = self._extract_peer_from_entities(key, users, chats)
                    if peer is not None:
                        self._cache_peer(runtime, key, peer, 'contacts.Search', peer_id=peer_id, peer_type=peer_type)
                        logger.info(
                            'Ник @%s найден через contacts.Search | сессия=%s (%s) | peer_type=%s | peer_id=%s',
                            normalized,
                            session,
                            display,
                            peer_type,
                            peer_id,
                        )
                        return {'ok': True, 'peer': peer, 'method': 'contacts.Search', 'peer_id': peer_id, 'peer_type': peer_type}
                    search_ran_clean = True
                    logger.info(
                        'contacts.Search не нашёл точного совпадения | ник=@%s | сессия=%s (%s) | users=%s | chats=%s',
                        normalized,
                        session,
                        display,
                        len(users),
                        len(chats),
                    )
                except Exception as exc:
                    kind = self._classify_error(exc)
                    detail = _exc_details(exc)
                    last_error = detail
                    logger.warning(
                        'contacts.Search не удался | ник=@%s | сессия=%s (%s) | категория=%s | ошибка=%s',
                        normalized,
                        session,
                        display,
                        kind,
                        detail,
                    )
                    if kind == 'flood':
                        seconds = self._apply_method_flood(runtime, 'contacts_search', exc)
                        had_flood = True
                        flood_details.append(f'Search: {_format_duration(seconds)}')
                    elif kind == 'auth':
                        runtime['alive'] = False
                        runtime['last_error'] = f'contacts_search: {detail}'
                        return {'ok': False, 'status': 'auth', 'reason': 'Telegram-сессия недействительна или разлогинена.', 'detail': detail}
                    else:
                        runtime['last_error'] = f'contacts_search: {detail}'
            else:
                had_flood = True
                flood_details.append(f'Search: {_format_duration(search_wait)}')
                logger.info(
                    'contacts.Search пропущен (FloodWait ещё %s) | ник=@%s | сессия=%s (%s)',
                    _format_duration(search_wait),
                    normalized,
                    session,
                    display,
                )

        if allow_dialogs and had_flood and callable(getattr(client, 'get_dialogs', None)):
            try:
                logger.info('Пробую поиск среди последних диалогов | ник=@%s | сессия=%s (%s)', normalized, session, display)
                matched_chat_id = None
                async for dialog in client.get_dialogs(limit=100):
                    chat = getattr(dialog, 'chat', None)
                    if chat is not None and self._entity_matches_username(chat, key):
                        matched_chat_id = getattr(chat, 'id', None)
                        break
                if matched_chat_id is not None:
                    peer = await asyncio.wait_for(client.resolve_peer(int(matched_chat_id)), timeout=15)
                    self._cache_peer(runtime, key, peer, 'dialogs', peer_id=matched_chat_id, peer_type=type(peer).__name__)
                    logger.info(
                        'Ник @%s найден в диалогах сессии | сессия=%s (%s) | peer_id=%s',
                        normalized,
                        session,
                        display,
                        matched_chat_id,
                    )
                    return {'ok': True, 'peer': peer, 'method': 'dialogs', 'peer_id': matched_chat_id, 'peer_type': type(peer).__name__}
            except Exception as exc:
                logger.warning('Поиск в диалогах для @%s на %s не удался: %s', normalized, session, _exc_details(exc))

        if search_ran_clean:
            return {
                'ok': False,
                'status': 'not_found_via_search',
                'reason': 'Пользователь с таким @username не найден.',
                'detail': f'contacts.Search не нашёл @{normalized}' + (f" ({', '.join(flood_details)})" if flood_details else ''),
            }
        if had_flood:
            summary = ', '.join(flood_details)
            return {
                'ok': False,
                'status': 'flood',
                'reason': f'Telegram временно ограничил поиск пользователей ({summary}).',
                'detail': summary,
            }
        return {
            'ok': False,
            'status': 'error',
            'reason': last_error or 'Не удалось проверить @username в Telegram.',
            'detail': last_error,
        }

    async def resolve_username(self, username: str) -> Dict[str, Any]:
        normalized = username.lstrip('@').strip()
        if not self.runtimes:
            logger.warning('Проверка ника @%s невозможна: Telegram-сессии не загружены (runtimes=0).', normalized)
            return {'ok': False, 'status': 'unavailable', 'reason': 'Telegram-сессии не запущены.', 'detail': 'runtimes=0'}

        usable_indices: List[int] = []
        skipped_notes: List[str] = []
        now = time.time()
        for index in self._candidate_indices():
            runtime = self.runtimes[index]
            session = runtime.get('account', {}).get('session_name') or str(index)
            if not runtime.get('alive'):
                skipped_notes.append(f"{session}: офлайн ({runtime.get('last_error') or 'не запущена'})")
                continue
            cd = float(runtime.get('cooldown_until', 0)) - now
            if cd > 0:
                skipped_notes.append(f"{session}: пауза {_format_duration(cd)} ({runtime.get('cooldown_reason') or runtime.get('last_error') or 'cooldown'})")
                continue
            usable_indices.append(index)

        if not usable_indices:
            diag = self._runtime_diagnostics()
            logger.warning('Проверка ника @%s: нет доступных Telegram-аккаунтов | причины=%s | состояние=[%s]', normalized, '; '.join(skipped_notes), diag)
            return {
                'ok': False,
                'status': 'unavailable',
                'reason': 'Нет доступных Telegram-аккаунтов (' + '; '.join(skipped_notes[:2]) + ').',
                'detail': diag,
            }

        results_by_index: Dict[int, Dict[str, Any]] = {}
        for index in usable_indices:
            runtime = self.runtimes[index]
            if float(runtime.get('resolve_cooldown_until', 0.0)) > time.time():
                continue
            result = await self._resolve_peer_for_runtime(runtime, normalized, allow_search=False, allow_dialogs=False)
            results_by_index[index] = result
            if result.get('ok'):
                return {
                    'ok': True,
                    'status': 'ok',
                    'reason': 'ok',
                    'method': result.get('method', 'resolve_peer'),
                    'session': runtime.get('account', {}).get('session_name', ''),
                    'peer_type': result.get('peer_type', ''),
                    'peer_id': result.get('peer_id'),
                }
            if result.get('status') == 'not_found':
                return {
                    'ok': False,
                    'status': 'not_found',
                    'reason': result.get('reason', 'Пользователь с таким @username не найден.'),
                    'detail': result.get('detail', ''),
                }

        for index in usable_indices:
            runtime = self.runtimes[index]
            if not self._usable(runtime):
                continue
            result = await self._resolve_peer_for_runtime(runtime, normalized, allow_search=True, allow_dialogs=True)
            results_by_index[index] = result
            if result.get('ok'):
                return {
                    'ok': True,
                    'status': 'ok',
                    'reason': 'ok',
                    'method': result.get('method', 'contacts.Search'),
                    'session': runtime.get('account', {}).get('session_name', ''),
                    'peer_type': result.get('peer_type', ''),
                    'peer_id': result.get('peer_id'),
                }
            if result.get('status') == 'not_found':
                return {
                    'ok': False,
                    'status': 'not_found',
                    'reason': result.get('reason', 'Пользователь с таким @username не найден.'),
                    'detail': result.get('detail', ''),
                }

        all_results = list(results_by_index.values())
        search_miss = next((item for item in all_results if item.get('status') == 'not_found_via_search'), None)
        if search_miss:
            return {
                'ok': False,
                'status': 'not_found',
                'reason': 'Пользователь с таким @username не найден.',
                'detail': search_miss.get('detail', ''),
            }
        flood_res = next((item for item in all_results if item.get('status') == 'flood'), None)
        diag = self._runtime_diagnostics()
        if flood_res:
            logger.warning('Проверка ника @%s заблокирована FloodWait на всех сессиях | состояние=[%s]', normalized, diag)
            return {
                'ok': False,
                'status': 'flood',
                'reason': flood_res.get('reason') or 'Telegram временно ограничил поиск пользователей (FloodWait).',
                'detail': diag,
            }
        last_res = all_results[-1] if all_results else {}
        logger.warning('Проверка ника @%s не выполнена ни на одной сессии | состояние=[%s]', normalized, diag)
        return {
            'ok': False,
            'status': last_res.get('status') or 'unavailable',
            'reason': last_res.get('reason') or 'Telegram-аккаунты сейчас недоступны.',
            'detail': diag,
        }

    @staticmethod
    def _flood_seconds(exc: Exception) -> int:
        for attr in ('value', 'x'):
            value = getattr(exc, attr, None)
            if isinstance(value, (int, float)):
                return max(1, int(value))
        match = re.search('(?:FLOOD_WAIT_|FLOOD_PREMIUM_WAIT_|wait of )(\\d+)', str(exc), re.I)
        return int(match.group(1)) if match else 1

    def _apply_method_flood(self, runtime: Dict[str, Any], method: str, exc: Exception) -> int:
        seconds = self._flood_seconds(exc)
        pause = seconds + max(0.0, float(_cfg().get('flood_extra_sleep', 1.0)))
        until = time.time() + pause
        session = runtime.get('account', {}).get('session_name')
        display = runtime.get('display') or session
        until_text = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(until))
        if method == 'resolve_username':
            runtime['resolve_cooldown_until'] = max(float(runtime.get('resolve_cooldown_until', 0)), until)
            scope = 'только ResolveUsername (сессия остаётся активной для отправки и резервного поиска)'
        elif method == 'contacts_search':
            runtime['search_cooldown_until'] = max(float(runtime.get('search_cooldown_until', 0)), until)
            scope = 'только contacts.Search (сессия остаётся активной для отправки)'
        elif method == 'get_star_gifts':
            runtime['catalog_cooldown_until'] = max(float(runtime.get('catalog_cooldown_until', 0)), until)
            scope = 'только GetStarGifts (каталог)'
        else:
            runtime['cooldown_until'] = max(float(runtime.get('cooldown_until', 0)), until)
            runtime['cooldown_reason'] = f'FloodWait {seconds}s ({method})'
            runtime['limiter'].pause(pause)
            scope = 'глобальная пауза отправки'
        runtime['last_error'] = f'{method}: FloodWait {seconds}s ({_format_duration(seconds)})'
        logger.warning(
            'FloodWait %ss (%s) | метод=%s | область=%s | сессия=%s (%s) | до=%s | ошибка=%s',
            seconds,
            _format_duration(seconds),
            method,
            scope,
            session,
            display,
            until_text,
            _exc_details(exc),
        )
        return seconds

    def _apply_flood(self, runtime: Dict[str, Any], exc: Exception, method: str='send_gift') -> int:
        return self._apply_method_flood(runtime, method, exc)

    @staticmethod
    def _classify_error(exc: Exception) -> str:
        text = str(exc).lower()
        name = type(exc).__name__.lower()
        if isinstance(exc, FloodWait) or 'flood_wait' in text or 'flood_premium_wait' in text or 'floodwait' in name:
            return 'flood'
        if isinstance(exc, PeerFlood) or 'peer_flood' in text or 'spam' in text:
            return 'spam'
        if any((token in text for token in ('balance_too_low', 'stars_balance_too_low', 'not enough stars', 'stars balance'))):
            return 'balance'
        if any((token in text for token in ('user_privacy_restricted', 'stargift_disallowed', 'user_is_blocked', 'input_user_deactivated', 'user_bot_invalid'))):
            return 'privacy'
        if any((token in text for token in ('stargift_message_invalid', 'message_too_long'))):
            return 'signature'
        if any((token in text for token in ('username_not_occupied', 'peer_id_invalid', 'username_invalid', 'user_id_invalid'))):
            return 'recipient'
        if any((token in text for token in ('gift_sold_out', 'stargift_sold_out', 'stargift_usage_limited', 'stargift_user_usage_limited', 'gift_usage_limited', 'stargift_invalid', 'gift_invalid'))):
            return 'gift'
        if any((token in text for token in ('auth_key', 'session_revoked', 'session_expired', 'user_deactivated'))):
            return 'auth'
        if isinstance(exc, (OSError, ConnectionError, asyncio.TimeoutError, socket.timeout)):
            return 'network'
        if any((token in text for token in ('connection', 'network', 'socket', 'timed out', 'timeout', 'readexactly'))):
            return 'network'
        return 'other'

    async def _send_one(self, runtime: Dict[str, Any], username: str, gift_id: int, anonymous: bool, signature: str='') -> None:
        client = runtime['client']
        session = runtime.get('account', {}).get('session_name')
        display = runtime.get('display') or session
        normalized = username.lstrip('@').strip()
        await runtime['limiter'].wait(normalized)

        resolved = await self._resolve_peer_for_runtime(runtime, normalized, allow_search=True, allow_dialogs=True)
        if not resolved.get('ok'):
            raise PeerResolveError(
                status=str(resolved.get('status') or 'error'),
                reason=str(resolved.get('reason') or 'Не удалось получить Telegram-профиль получателя.'),
                detail=str(resolved.get('detail') or ''),
            )
        peer = resolved['peer']
        peer_method = str(resolved.get('method') or 'unknown')
        signature = _normalize_signature(signature)
        gift_message = raw.types.TextWithEntities(text=signature, entities=[]) if signature else None
        logger.info(
            'Отправка подарка [1/3 peer готов] | gift_id=%s | ник=@%s | сессия=%s (%s) | метод_peer=%s | peer_id=%s | анонимно=%s | подпись=%s',
            gift_id,
            normalized,
            session,
            display,
            peer_method,
            resolved.get('peer_id'),
            bool(anonymous),
            _gift_message_length(signature),
        )

        invoice = raw.types.InputInvoiceStarGift(peer=peer, gift_id=int(gift_id), hide_name=bool(anonymous), include_upgrade=False, message=gift_message)
        try:
            logger.info('Отправка подарка [2/3 GetPaymentForm] | gift_id=%s | ник=@%s | сессия=%s', gift_id, normalized, session)
            form = await asyncio.wait_for(client.invoke(raw.functions.payments.GetPaymentForm(invoice=invoice)), timeout=30)
        except Exception as exc:
            if self._classify_error(exc) == 'recipient' and (peer_method.startswith('cache:') or peer_method == 'sqlite_storage'):
                logger.warning(
                    'GetPaymentForm вернул %s для кэшированного peer @%s (%s) — сбрасываю кэш и повторяю resolve.',
                    _exc_details(exc),
                    normalized,
                    peer_method,
                )
                runtime.get('peer_cache', {}).pop(normalized.lower(), None)
                resolved_retry = await self._resolve_peer_for_runtime(runtime, normalized, allow_search=True, allow_dialogs=True, bypass_cache=True)
                if not resolved_retry.get('ok'):
                    raise PeerResolveError(
                        status=str(resolved_retry.get('status') or 'error'),
                        reason=str(resolved_retry.get('reason') or 'Не удалось повторно получить Telegram-профиль получателя.'),
                        detail=str(resolved_retry.get('detail') or ''),
                    )
                peer = resolved_retry['peer']
                invoice = raw.types.InputInvoiceStarGift(peer=peer, gift_id=int(gift_id), hide_name=bool(anonymous), include_upgrade=False, message=gift_message)
                form = await asyncio.wait_for(client.invoke(raw.functions.payments.GetPaymentForm(invoice=invoice)), timeout=30)
            else:
                logger.warning('GetPaymentForm завершился ошибкой | gift_id=%s | ник=@%s | сессия=%s | ошибка=%s', gift_id, normalized, session, _exc_details(exc))
                raise

        try:
            logger.info('Отправка подарка [3/3 SendStarsForm] | gift_id=%s | form_id=%s | ник=@%s | сессия=%s', gift_id, getattr(form, 'form_id', '?'), normalized, session)
            await asyncio.wait_for(client.invoke(raw.functions.payments.SendStarsForm(form_id=form.form_id, invoice=invoice)), timeout=40)
        except Exception as exc:
            logger.warning('SendStarsForm завершился ошибкой | gift_id=%s | form_id=%s | ник=@%s | сессия=%s | категория=%s | ошибка=%s', gift_id, getattr(form, 'form_id', '?'), normalized, session, self._classify_error(exc), _exc_details(exc))
            if self._classify_error(exc) == 'network':
                raise UncertainPaymentError(str(exc)) from exc
            raise

    @staticmethod
    def _delivery_transactions(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, int]], str]:
        transactions: List[Dict[str, int]] = []
        maximum = max(1, int(_cfg().get('max_gifts_per_order', 50)))
        for item in items if isinstance(items, list) else []:
            try:
                gift_id = int(item.get('gift_id'))
                quantity = max(1, int(item.get('quantity', 1)))
                gift_price = int(item.get('gift_price', item.get('price', 0)) or 0)
            except (TypeError, ValueError, OverflowError):
                return ([], 'Некорректный состав заказа.')
            if gift_id <= 0:
                return ([], 'Некорректный Telegram ID подарка.')
            if gift_price <= 0:
                return ([], f'Не удалось определить актуальную цену подарка {gift_id}. Выдача не начата.')
            if len(transactions) + quantity > maximum:
                return ([], f'Количество подарков превышает лимит {maximum} на один заказ.')
            transactions.extend({'gift_id': gift_id, 'gift_price': gift_price} for _ in range(quantity))
        if not transactions:
            return ([], 'Состав выдачи пуст.')
        return (transactions, '')

    @staticmethod
    def _plan_delivery(costs: List[int], balances: Dict[int, int], preferred_indices: List[int]) -> Optional[List[int]]:
        if not costs:
            return []
        remaining = {int(index): max(0, int(value)) for index, value in balances.items()}
        rank = {int(index): position for position, index in enumerate(preferred_indices)}
        assignment = [-1] * len(costs)
        positions = sorted(range(len(costs)), key=lambda position: int(costs[position]), reverse=True)
        for position in positions:
            cost = max(0, int(costs[position]))
            candidates = [index for index, balance in remaining.items() if balance >= cost]
            if not candidates:
                return None
            selected = min(candidates, key=lambda index: (remaining[index] - cost, rank.get(index, 10 ** 6)))
            assignment[position] = selected
            remaining[selected] -= cost
        return assignment

    def _eligible_delivery_indices(self) -> List[int]:
        settings = _cfg()
        result: List[int] = []
        for index in self._candidate_indices():
            runtime = self.runtimes[index]
            if not self._usable(runtime):
                continue
            if not settings.get('auto_switch', True) and index != self.active_index:
                continue
            result.append(index)
        return result

    async def _preflight_delivery_unlocked(self, items: List[Dict[str, Any]], force_balance: bool=True) -> Dict[str, Any]:
        transactions, error = self._delivery_transactions(items)
        if error:
            logger.warning('Preflight выдачи отклонён: %s', error)
            return {'ok': False, 'sent': 0, 'reason': error, 'accounts': []}
        indices = self._eligible_delivery_indices()
        if not indices:
            diag = self._runtime_diagnostics()
            logger.warning('Preflight выдачи: нет доступных Telegram-аккаунтов | состояние=[%s]', diag)
            return {'ok': False, 'sent': 0, 'reason': f'Нет доступных Telegram-аккаунтов ({diag}).', 'accounts': []}
        balances: Dict[int, int] = {}
        unknown_accounts: List[str] = []
        for index in indices:
            runtime = self.runtimes[index]
            balance = await self._balance(runtime, force=force_balance)
            if balance is None:
                unknown_accounts.append(str(runtime.get('account', {}).get('session_name') or index))
                continue
            balances[index] = max(0, int(balance))
        required = sum(int(transaction['gift_price']) for transaction in transactions)
        available = sum(balances.values())
        costs = [int(transaction['gift_price']) for transaction in transactions]
        plan = self._plan_delivery(costs, balances, indices)
        balance_summary = ', '.join(
            f"{self.runtimes[idx].get('account', {}).get('session_name')}={bal}⭐️"
            for idx, bal in balances.items()
        ) or 'нет'
        logger.info(
            'Preflight выдачи | позиций=%s | требуется=%s⭐️ | подтверждено=%s⭐️ | балансы=[%s] | не_проверены=%s | план=%s',
            len(transactions),
            required,
            available,
            balance_summary,
            ','.join(unknown_accounts) or 'нет',
            'OK' if plan is not None else 'НЕТ',
        )
        if plan is None:
            largest = max(costs) if costs else 0
            maximum_account_balance = max(balances.values(), default=0)
            if available < required:
                reason = f'Недостаточно Stars для всего заказа: требуется {required}⭐️, подтверждено {available}⭐️. Ничего не отправлено.'
            elif maximum_account_balance < largest:
                reason = f'Ни на одном аккаунте нет {largest}⭐️ для отдельного подарка. Ничего не отправлено.'
            else:
                reason = 'Баланс нельзя безопасно распределить на весь заказ. Ничего не отправлено.'
            if unknown_accounts:
                reason += ' Баланс части аккаунтов проверить не удалось, они не использовались.'
            return {'ok': False, 'sent': 0, 'reason': reason, 'accounts': [], 'required_stars': required, 'available_stars': available}
        return {
            'ok': True,
            'sent': 0,
            'reason': '',
            'accounts': [],
            'required_stars': required,
            'available_stars': available,
            '_transactions': transactions,
            '_balances': balances,
            '_preferred_indices': indices,
            '_plan': plan,
        }

    async def check_delivery(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        async with self._ensure_lock():
            result = await self._preflight_delivery_unlocked(items, force_balance=True)
        return {key: value for key, value in result.items() if not str(key).startswith('_')}

    async def send_delivery(self, username: str, items: List[Dict[str, Any]], anonymous: bool, signature: str='', force_balance: bool=True) -> Dict[str, Any]:
        async with self._ensure_lock():
            preflight = await self._preflight_delivery_unlocked(items, force_balance=force_balance)
            if not preflight.get('ok'):
                return {key: value for key, value in preflight.items() if not str(key).startswith('_')}
            transactions: List[Dict[str, int]] = list(preflight['_transactions'])
            balances: Dict[int, int] = dict(preflight['_balances'])
            preferred_indices: List[int] = list(preflight['_preferred_indices'])
            sent = 0
            used_accounts: List[str] = []
            last_reason = ''
            position = 0
            while position < len(transactions):
                remaining_transactions = transactions[position:]
                costs = [int(transaction['gift_price']) for transaction in remaining_transactions]
                plan = self._plan_delivery(costs, balances, preferred_indices)
                if plan is None:
                    remaining_required = sum(costs)
                    remaining_available = sum(balances.values())
                    reason = last_reason or f'Перед очередным платежом баланс изменился: требуется ещё {remaining_required}⭐️, доступно {remaining_available}⭐️.'
                    logger.warning('Остановка выдачи @%s: %s | отправлено=%s/%s | состояние=[%s]', username.lstrip('@'), reason, sent, len(transactions), self._runtime_diagnostics())
                    return {
                        'ok': False,
                        'sent': sent,
                        'reason': reason,
                        'accounts': used_accounts,
                        'required_stars': preflight.get('required_stars', 0),
                        'available_stars': preflight.get('available_stars', 0),
                    }
                runtime_index = int(plan[0])
                runtime = self.runtimes[runtime_index]
                if not self._usable(runtime):
                    balances.pop(runtime_index, None)
                    last_reason = 'Запланированный Telegram-аккаунт стал недоступен до оплаты.'
                    logger.warning('Сессия %s стала недоступна до оплаты (%s), пробую перепланировать.', runtime.get('account', {}).get('session_name'), runtime.get('last_error'))
                    continue
                transaction = transactions[position]
                gift_id = int(transaction['gift_id'])
                gift_price = int(transaction['gift_price'])
                session_name = runtime.get('account', {}).get('session_name')
                try:
                    await self._send_one(runtime, username, gift_id, anonymous, signature)
                    sent += 1
                    position += 1
                    self.active_index = runtime_index
                    balances[runtime_index] = max(0, int(balances.get(runtime_index, 0)) - gift_price)
                    runtime['balance'] = balances[runtime_index]
                    runtime['balance_ts'] = time.time()
                    account_id = str(runtime.get('account', {}).get('id'))
                    if account_id not in used_accounts:
                        used_accounts.append(account_id)
                    logger.info('Подарок id=%s отправлен @%s через %s (%s/%s) | остаток=%s⭐️', gift_id, username.lstrip('@'), session_name, sent, len(transactions), balances[runtime_index])
                except UncertainPaymentError as exc:
                    runtime['last_error'] = _exc_details(exc)
                    logger.error('Неопределённый результат платежа gift_id=%s для @%s через %s: %s', gift_id, username.lstrip('@'), session_name, _exc_details(exc))
                    return {'ok': False, 'uncertain': True, 'sent': sent, 'reason': 'Неопределённый результат платежа Telegram.', 'accounts': used_accounts}
                except PeerResolveError as exc:
                    logger.warning('Ошибка получения peer @%s перед отправкой gift_id=%s через %s | статус=%s | причина=%s | детали=%s', username.lstrip('@'), gift_id, session_name, exc.status, exc.reason, exc.detail)
                    if exc.status in {'not_found', 'not_found_via_search'}:
                        return {'ok': False, 'sent': sent, 'reason': 'Telegram-пользователь не найден.', 'accounts': used_accounts}
                    balances.pop(runtime_index, None)
                    last_reason = exc.reason
                    continue
                except Exception as exc:
                    kind = self._classify_error(exc)
                    detail = _exc_details(exc)
                    runtime['last_error'] = f'send_gift: {detail}'
                    logger.warning('Ошибка отправки gift_id=%s для @%s через %s | категория=%s | ошибка=%s', gift_id, username.lstrip('@'), session_name, kind, detail)
                    if kind == 'flood':
                        seconds = self._apply_flood(runtime, exc, method='send_gift')
                        balances.pop(runtime_index, None)
                        last_reason = f'Telegram ограничил частоту отправок (FloodWait {_format_duration(seconds)}).'
                        continue
                    if kind == 'spam':
                        pause = max(60, int(_cfg().get('spamblock_pause', 21600)))
                        runtime['cooldown_until'] = time.time() + pause
                        runtime['cooldown_reason'] = f'PeerFlood ({_format_duration(pause)})'
                        runtime['limiter'].pause(pause)
                        balances.pop(runtime_index, None)
                        last_reason = 'Telegram временно ограничил аккаунт (PeerFlood).'
                        continue
                    if kind == 'balance':
                        runtime['balance'] = 0
                        runtime['balance_ts'] = time.time()
                        balances.pop(runtime_index, None)
                        last_reason = 'Баланс Telegram-аккаунта изменился после обязательной проверки.'
                        continue
                    if kind == 'network':
                        net_pause = max(3, int(_cfg().get('network_pause', 30)))
                        runtime['cooldown_until'] = time.time() + net_pause
                        runtime['cooldown_reason'] = f'Сетевая ошибка ({_format_duration(net_pause)})'
                        balances.pop(runtime_index, None)
                        last_reason = f'Сетевая ошибка до оплаты подарка: {_short_error(exc)}'
                        continue
                    if kind == 'auth':
                        runtime['alive'] = False
                        balances.pop(runtime_index, None)
                        last_reason = 'Telegram-сессия недействительна.'
                        continue
                    if kind == 'privacy':
                        return {'ok': False, 'sent': sent, 'reason': 'Получатель ограничил приём подарков в настройках приватности Telegram или аккаунт недоступен.', 'accounts': used_accounts}
                    if kind == 'signature':
                        return {'ok': False, 'sent': sent, 'reason': 'Telegram отклонил текст подписи к подарку.', 'accounts': used_accounts}
                    if kind == 'recipient':
                        return {'ok': False, 'sent': sent, 'reason': 'Telegram-пользователь не найден.', 'accounts': used_accounts}
                    if kind == 'gift':
                        return {'ok': False, 'sent': sent, 'reason': 'Подарок недоступен или распродан.', 'accounts': used_accounts}
                    return {'ok': False, 'sent': sent, 'reason': detail, 'accounts': used_accounts}
            return {
                'ok': True,
                'sent': sent,
                'reason': '',
                'accounts': used_accounts,
                'required_stars': preflight.get('required_stars', 0),
                'available_stars': preflight.get('available_stars', 0),
            }

    async def send_gifts(self, username: str, gift_id: int, quantity: int, gift_price: int, anonymous: bool, signature: str='') -> Dict[str, Any]:
        return await self.send_delivery(
            username=username,
            items=[{'gift_id': int(gift_id), 'quantity': max(1, int(quantity)), 'gift_price': int(gift_price)}],
            anonymous=anonymous,
            signature=signature,
        )

    async def refresh_catalog(self, current_hash: int=0) -> Dict[str, Any]:
        last_error = 'Нет доступной Telegram-сессии.'
        now = time.time()
        for index in self._candidate_indices():
            runtime = self.runtimes[index]
            if not self._usable(runtime):
                continue
            if float(runtime.get('catalog_cooldown_until', 0.0)) > now:
                continue
            session = runtime.get('account', {}).get('session_name')
            try:
                response = await asyncio.wait_for(runtime['client'].invoke(raw.functions.payments.GetStarGifts(hash=int(current_hash or 0))), timeout=30)
                gifts = getattr(response, 'gifts', None)
                if gifts is None:
                    return {'modified': False, 'hash': current_hash, 'gifts': []}
                parsed: List[Dict[str, Any]] = []
                for number, gift in enumerate(sorted(gifts, key=lambda item: int(item.id)), start=1):
                    emoji = '🎁'
                    sticker = getattr(gift, 'sticker', None)
                    for attribute in getattr(sticker, 'attributes', []) or []:
                        alt = getattr(attribute, 'alt', None)
                        if alt:
                            emoji = str(alt)
                            break
                    parsed.append({'id': int(gift.id), 'number': number, 'emoji': emoji, 'title': str(getattr(gift, 'title', None) or f'{emoji} Подарок {number}'), 'price': int(getattr(gift, 'stars', 0) or 0), 'convert_price': int(getattr(gift, 'convert_stars', 0) or 0), 'available_amount': int(getattr(gift, 'availability_remains', 0) or 0), 'total_amount': int(getattr(gift, 'availability_total', 0) or 0), 'limited': bool(getattr(gift, 'limited', False)), 'limited_per_user': bool(getattr(gift, 'limited_per_user', False)), 'per_user_total': int(getattr(gift, 'per_user_total', 0) or 0), 'per_user_remains': int(getattr(gift, 'per_user_remains', 0) or 0), 'auction': bool(getattr(gift, 'auction', False)), 'birthday': bool(getattr(gift, 'birthday', False)), 'sold_out': bool(getattr(gift, 'sold_out', False)), 'require_premium': bool(getattr(gift, 'require_premium', False)), 'first_sale_date': getattr(gift, 'first_sale_date', None), 'last_sale_date': getattr(gift, 'last_sale_date', None), 'locked_until_date': getattr(gift, 'locked_until_date', None), 'source': 'telegram'})
                return {'modified': True, 'hash': int(getattr(response, 'hash', 0) or 0), 'gifts': parsed}
            except Exception as exc:
                kind = self._classify_error(exc)
                detail = _exc_details(exc)
                logger.warning('Ошибка GetStarGifts на сессии %s | категория=%s | ошибка=%s', session, kind, detail)
                if kind == 'flood':
                    self._apply_method_flood(runtime, 'get_star_gifts', exc)
                elif kind == 'auth':
                    runtime['alive'] = False
                    runtime['last_error'] = f'get_star_gifts: {detail}'
                last_error = detail
        raise RuntimeError(last_error)

class UncertainPaymentError(RuntimeError):
    pass
_BRIDGE = AsyncBridge()
_TG = TelegramGiftService(_BRIDGE)

def _restart_telegram_service() -> Dict[str, str]:
    return _BRIDGE.call(_TG.rebuild(_cfg().get('accounts', [])), timeout=90)

def _test_proxy(proxy: Dict[str, Any], timeout: float=12.0) -> Tuple[bool, str]:
    if socks is None:
        return (False, 'PySocks не установлен.')
    types = {'socks4': socks.SOCKS4, 'socks5': socks.SOCKS5, 'http': socks.HTTP}
    proxy_type = types.get(str(proxy.get('scheme', '')).lower())
    if proxy_type is None:
        return (False, 'Неизвестный тип прокси.')
    sock = socks.socksocket(socket.AF_INET, socket.SOCK_STREAM)
    sock.set_proxy(proxy_type, addr=str(proxy.get('hostname')), port=int(proxy.get('port')), username=proxy.get('username') or None, password=proxy.get('password') or None, rdns=True)
    sock.settimeout(timeout)
    try:
        sock.connect(('149.154.167.51', 443))
        return (True, 'ok')
    except Exception as exc:
        return (False, _short_error(exc))
    finally:
        with suppress(Exception):
            sock.close()
_AUTH_FLOWS: Dict[int, Dict[str, Any]] = {}

async def _auth_connect(chat_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    if not PYROFORK_AVAILABLE:
        raise RuntimeError(PYROFORK_ERROR)
    client = Client(str(data['session_name']), api_id=int(data['api_id']), api_hash=str(data['api_hash']), workdir=str(SESSIONS_DIR), proxy=data.get('proxy') or None, no_updates=True, sleep_threshold=0)
    authorized = await client.connect()
    _AUTH_FLOWS[chat_id] = {'client': client, 'data': copy.deepcopy(data)}
    if authorized:
        return await _auth_finish(chat_id)
    return {'ok': True}

async def _auth_send_code(chat_id: int, phone: str) -> Dict[str, Any]:
    flow = _AUTH_FLOWS.get(chat_id)
    if not flow:
        raise RuntimeError('Сессия авторизации потеряна. Начните подключение заново.')
    sent = await flow['client'].send_code(phone)
    flow['phone'] = phone
    flow['phone_code_hash'] = sent.phone_code_hash
    return {'ok': True}

async def _auth_sign_in(chat_id: int, code: str) -> Dict[str, Any]:
    flow = _AUTH_FLOWS.get(chat_id)
    if not flow:
        raise RuntimeError('Сессия авторизации потеряна.')
    try:
        await flow['client'].sign_in(phone_number=flow['phone'], phone_code_hash=flow['phone_code_hash'], phone_code=code)
    except SessionPasswordNeeded:
        return {'need_2fa': True}
    return await _auth_finish(chat_id)

async def _auth_password(chat_id: int, password: str) -> Dict[str, Any]:
    flow = _AUTH_FLOWS.get(chat_id)
    if not flow:
        raise RuntimeError('Сессия авторизации потеряна.')
    await flow['client'].check_password(password)
    return await _auth_finish(chat_id)

async def _auth_finish(chat_id: int) -> Dict[str, Any]:
    flow = _AUTH_FLOWS.get(chat_id)
    if not flow:
        raise RuntimeError('Сессия авторизации потеряна.')
    me = await flow['client'].get_me()
    result = {'tg_user_id': int(me.id), 'username': getattr(me, 'username', None), 'display': f'@{me.username}' if getattr(me, 'username', None) else str(me.first_name)}
    with suppress(Exception):
        await flow['client'].disconnect()
    _AUTH_FLOWS.pop(chat_id, None)
    return result

async def _auth_abort(chat_id: int) -> None:
    flow = _AUTH_FLOWS.pop(chat_id, None)
    if flow and flow.get('client'):
        with suppress(Exception):
            await flow['client'].disconnect()

def _next_session_name() -> str:
    used = {str(item.get('session_name')) for item in _cfg().get('accounts', [])}
    for index in range(1, 6):
        name = f'ftg_{index}'
        if name not in used:
            return name
    return f'ftg_{uuid.uuid4().hex[:8]}'
REMOTE_UNLIMITED_CATALOG_URLS = ('https://raw.githubusercontent.com/ssamy2/TelegramGiftsAssests/main/Gifts_Details.json',)
KNOWN_COLLECTIBLE_GIFT_IDS = {
    '5832325860073407546',
    '5913351908466098791',
    '5775966332847654507',
    '5807641025165919973',
    '5818708013426410448',
}
BUILTIN_UNLIMITED_GIFTS: Dict[str, Dict[str, Any]] = {'5170145012310081615': {'id': 5170145012310081615, 'emoji': '❤️', 'title': '❤️ Сердце', 'price': 15}, '5170233102089322756': {'id': 5170233102089322756, 'emoji': '🐻', 'title': '🐻 Медведь', 'price': 15}, '5170250947678437525': {'id': 5170250947678437525, 'emoji': '🎁', 'title': '🎁 Подарок', 'price': 25}, '5168103777563050263': {'id': 5168103777563050263, 'emoji': '🌹', 'title': '🌹 Роза', 'price': 25}, '5170144170496491616': {'id': 5170144170496491616, 'emoji': '🎂', 'title': '🎂 Торт', 'price': 50}, '5170314324215857265': {'id': 5170314324215857265, 'emoji': '💐', 'title': '💐 Цветы', 'price': 50}, '5170564780938756245': {'id': 5170564780938756245, 'emoji': '🚀', 'title': '🚀 Ракета', 'price': 50}, '5168043875654172773': {'id': 5168043875654172773, 'emoji': '🏆', 'title': '🏆 Кубок', 'price': 100}, '5170690322832818290': {'id': 5170690322832818290, 'emoji': '💍', 'title': '💍 Кольцо', 'price': 100}, '5170521118301225164': {'id': 5170521118301225164, 'emoji': '💎', 'title': '💎 Алмаз', 'price': 100}, '6028601630662853006': {'id': 6028601630662853006, 'emoji': '🍾', 'title': '🍾 Шампанское', 'price': 50}, '5922558454332916696': {'id': 5922558454332916696, 'emoji': '🎄', 'title': '🎄 Ёлка', 'price': 50}, '5956217000635139069': {'id': 5956217000635139069, 'emoji': '🐻', 'title': '🐻 Новогодний медведь', 'price': 50}, '5801108895304779062': {'id': 5801108895304779062, 'emoji': '❤️', 'title': '❤️ I LOVE YOU', 'price': 50}, '5800655655995968830': {'id': 5800655655995968830, 'emoji': '🐻', 'title': '🐻 Влюблённый медведь', 'price': 50}, '5935895822435615975': {'id': 5935895822435615975, 'emoji': '🤡', 'title': '🤡 Медведь-клоун', 'price': 50}, '5969796561943660080': {'id': 5969796561943660080, 'emoji': '🐰', 'title': '🐰 Пасхальный медведь', 'price': 50}, '6026193266406327981': {'id': 6026193266406327981, 'emoji': '🛠', 'title': '🛠 Первомайский медведь', 'price': 50}, '5974210632977745012': {'id': 5974210632977745012, 'emoji': '⚽️', 'title': '⚽️ Футбольный медведь', 'price': 50}}
BUILTIN_UNLIMITED_GIFTS.update({
    '5866352046986232958': {'id': 5866352046986232958, 'emoji': '🐻', 'title': '🐻 Мишка 8 марта', 'price': 50},
    '5893356958802511476': {'id': 5893356958802511476, 'emoji': '🍀', 'title': '🍀🐻 Мишка Патрик (St. Patrick)', 'price': 50},
    '6046178578163303744': {'id': 6046178578163303744, 'emoji': '🐻', 'title': '🐻 Мишка-террорист (CS Bear)', 'price': 50},
})

def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}
    return bool(value)

def _is_limited_gift(gift: Any) -> bool:
    if not isinstance(gift, dict):
        return True
    gift_id = str(gift.get('id') or gift.get('gift_id') or gift.get('regular_id') or '').strip()
    if gift_id in KNOWN_COLLECTIBLE_GIFT_IDS:
        return True
    if _truthy(gift.get('auction')):
        return True
    if 'limited' in gift:
        return _truthy(gift.get('limited'))
    try:
        return int(gift.get('total_amount', 0) or 0) > 0
    except (TypeError, ValueError, OverflowError):
        return False

def _remote_gift_emoji(title: str) -> str:
    lowered = title.lower()
    if any((token in lowered for token in ('bear', 'медвед', 'teddy'))):
        return '🐻'
    if any((token in lowered for token in ('heart', 'love', 'сердц'))):
        return '❤️'
    if any((token in lowered for token in ('tree', 'christmas', 'ёл', 'елк'))):
        return '🎄'
    if any((token in lowered for token in ('football', 'soccer', 'футбол'))):
        return '⚽️'
    return '🎁'

def _gift_field(value: Any, name: str, default: Any=None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)

def _bot_api_sticker_emoji(sticker: Any) -> str:
    emoji = str(_gift_field(sticker, 'emoji', '') or '').strip()
    if emoji:
        return emoji[:16]
    for attribute in _gift_field(sticker, 'attributes', []) or []:
        alt = str(_gift_field(attribute, 'alt', '') or '').strip()
        if alt:
            return alt[:16]
    return '🎁'

def _fetch_bot_api_gifts() -> Dict[str, Any]:
    bot = getattr(getattr(_CARDINAL, 'telegram', None), 'bot', None)
    if bot is None:
        return {'gifts': [], 'error': 'Telegram bot ещё не инициализирован.'}

    token = str(getattr(bot, 'token', '') or '')
    response: Any = None
    method_error = ''
    try:
        method = getattr(bot, 'get_available_gifts', None)
        if callable(method):
            response = method()
    except Exception as exc:
        method_error = _short_error(exc, 180)
        response = None

    if response is None and token:
        try:
            url = f'https://api.telegram.org/bot{token}/getAvailableGifts'
            request = urllib.request.Request(url, headers={'User-Agent': f'{NAME}/{VERSION} Telegram-Bot-Gifts'})
            with urllib.request.urlopen(request, timeout=20) as http_response:
                raw_body = http_response.read(2000001)
            if len(raw_body) > 2000000:
                raise RuntimeError('ответ Bot API слишком большой')
            root = json.loads(raw_body.decode('utf-8-sig'))
            if not isinstance(root, dict) or not root.get('ok'):
                raise RuntimeError(str(root.get('description') if isinstance(root, dict) else 'неверный ответ Bot API'))
            response = root.get('result') or {}
        except Exception as exc:
            clean = _short_error(exc, 240)
            if token:
                clean = clean.replace(token, '<bot_token>')
            details = '; '.join(part for part in (method_error, clean) if part)
            return {'gifts': [], 'error': details[:500]}

    if response is None:
        return {'gifts': [], 'error': method_error or 'getAvailableGifts недоступен в установленной библиотеке.'}

    entries = _gift_field(response, 'gifts', []) or []
    if not isinstance(entries, (list, tuple)):
        try:
            entries = list(entries)
        except Exception:
            entries = []

    gifts: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries[:2000]:
        gift_id = str(_gift_field(entry, 'id', '') or '').strip()
        if not re.fullmatch(r'\d{10,22}', gift_id) or gift_id in seen or gift_id in KNOWN_COLLECTIBLE_GIFT_IDS:
            continue
        try:
            price = max(0, int(_gift_field(entry, 'star_count', 0) or 0))
        except (TypeError, ValueError, OverflowError):
            price = 0
        total_raw = _gift_field(entry, 'total_count', None)
        remaining_raw = _gift_field(entry, 'remaining_count', None)
        limited = total_raw is not None
        try:
            total_amount = max(0, int(total_raw or 0)) if limited else 0
        except (TypeError, ValueError, OverflowError):
            total_amount = 0
        try:
            available_amount = max(0, int(remaining_raw or 0)) if limited else 0
        except (TypeError, ValueError, OverflowError):
            available_amount = 0
        emoji = _bot_api_sticker_emoji(_gift_field(entry, 'sticker', None))
        builtin = BUILTIN_UNLIMITED_GIFTS.get(gift_id)
        if builtin:
            title = str(builtin['title'])
            emoji = str(builtin['emoji'])
            if not price:
                price = int(builtin['price'])
        else:
            title = f'{emoji} Telegram Gift {gift_id}'
        gifts.append({
            'id': int(gift_id),
            'emoji': emoji,
            'title': title,
            'price': price,
            'convert_price': 0,
            'available_amount': available_amount,
            'total_amount': total_amount,
            'limited': bool(limited),
            'auction': False,
            'sold_out': bool(limited and remaining_raw is not None and available_amount <= 0),
            'require_premium': False,
            'removed': False,
            'persistent': not limited,
            'bot_api_verified': True,
            'source': 'bot_api',
        })
        seen.add(gift_id)
    return {'gifts': gifts, 'error': method_error}

def _fetch_remote_unlimited_gifts() -> Dict[str, Any]:
    errors: List[str] = []
    for url in REMOTE_UNLIMITED_CATALOG_URLS:
        try:
            request = urllib.request.Request(url, headers={'User-Agent': f'{NAME}/{VERSION} Telegram-Gifts-Catalog'})
            with urllib.request.urlopen(request, timeout=15) as response:
                raw = response.read(2000001)
            if len(raw) > 2000000:
                raise RuntimeError('удалённый каталог слишком большой')
            payload = json.loads(raw.decode('utf-8-sig'))
            entries = payload.get('regular_gifts', []) if isinstance(payload, dict) else []
            if not isinstance(entries, list):
                raise RuntimeError('неверный формат удалённого каталога')
            gifts: List[Dict[str, Any]] = []
            seen: set[str] = set()
            for entry in entries[:1000]:
                if not isinstance(entry, dict):
                    continue
                gift_id = str(entry.get('id') or entry.get('regular_id') or '').strip()
                if not re.fullmatch(r'\d{10,22}', gift_id) or gift_id in seen or gift_id in KNOWN_COLLECTIBLE_GIFT_IDS:
                    continue
                try:
                    price = max(0, int(entry.get('price_stars', entry.get('stars', entry.get('price', 0))) or 0))
                except (TypeError, ValueError, OverflowError):
                    price = 0
                title = re.sub(r'\s+', ' ', str(entry.get('full_name') or entry.get('short_name') or 'Обычный подарок')).strip()[:80]
                emoji = str(entry.get('emoji') or _remote_gift_emoji(title)).strip()[:16] or '🎁'
                if re.fullmatch(r'(?i)gift\s+\d{10,22}', title):
                    title = 'Обычный подарок'
                gifts.append({
                    'id': int(gift_id),
                    'emoji': emoji,
                    'title': title if title.startswith(emoji) else f'{emoji} {title}',
                    'price': price,
                    'convert_price': 0,
                    'available_amount': 0,
                    'total_amount': 0,
                    'limited': False,
                    'auction': False,
                    'sold_out': False,
                    'require_premium': False,
                    'removed': False,
                    'persistent': True,
                    'remote_regular': True,
                    'source': 'remote_regular',
                })
                seen.add(gift_id)
            if not gifts:
                raise RuntimeError('удалённый каталог не содержит regular_gifts')
            return {'gifts': gifts, 'source': url, 'error': ''}
        except Exception as exc:
            errors.append(f'{url}: {_short_error(exc, 140)}')
    return {'gifts': [], 'source': '', 'error': '; '.join(errors)[:500]}

def _catalog_payload() -> Dict[str, Any]:
    payload = _load_json(CATALOG_FILE, {'hash': 0, 'next_code': 1, 'gifts': {}})
    if not isinstance(payload, dict):
        payload = {'hash': 0, 'next_code': 1, 'gifts': {}}
    payload.setdefault('hash', 0)
    payload.setdefault('next_code', 1)
    payload.setdefault('gifts', {})
    payload.setdefault('limited_ids', [])
    payload.setdefault('retired_ids', [])
    if not isinstance(payload['gifts'], dict):
        payload['gifts'] = {}
    blocked_limited_ids = {str(value) for value in payload.get('limited_ids', []) if str(value).strip().isdigit()}
    blocked_limited_ids.update(KNOWN_COLLECTIBLE_GIFT_IDS)
    retired_ids = {str(value) for value in payload.get('retired_ids', []) if str(value).strip().isdigit()}
    original_gift_count = len(payload['gifts'])
    unlimited_gifts = {
        str(key): gift for key, gift in payload['gifts'].items()
        if isinstance(gift, dict)
        and str(key) not in blocked_limited_ids
        and str(key) not in retired_ids
        and not _is_limited_gift(gift)
        and (
            str(key) in BUILTIN_UNLIMITED_GIFTS
            or not str(gift.get('source') or '').startswith('remote_unupgraded')
            or _truthy(gift.get('telegram_verified'))
        )
    }
    changed = len(unlimited_gifts) != original_gift_count
    if changed:
        payload['limited_gifts_removed_at'] = int(time.time())
    next_code = max(1, int(payload.get('next_code', 1) or 1))
    now = int(time.time())
    for gift_id, builtin in BUILTIN_UNLIMITED_GIFTS.items():
        if gift_id in blocked_limited_ids or gift_id in retired_ids:
            continue
        if gift_id in unlimited_gifts:
            existing = dict(unlimited_gifts[gift_id])
            before = dict(existing)
            existing.setdefault('id', int(gift_id))
            existing.setdefault('emoji', builtin['emoji'])
            existing.setdefault('title', builtin['title'])
            existing.setdefault('price', builtin['price'])
            existing['limited'] = False
            existing['total_amount'] = 0
            existing['available_amount'] = 0
            existing['sold_out'] = False
            existing['removed'] = False
            existing['persistent'] = True
            existing['builtin'] = True
            unlimited_gifts[gift_id] = existing
            changed = changed or existing != before
            continue
        gift = dict(builtin)
        gift.update({'code': next_code, 'convert_price': 0, 'available_amount': 0, 'total_amount': 0, 'limited': False, 'sold_out': False, 'require_premium': False, 'first_sale_date': None, 'last_sale_date': None, 'first_seen': now, 'updated_at': now, 'removed': False, 'persistent': True, 'builtin': True})
        unlimited_gifts[gift_id] = gift
        next_code += 1
        changed = True
    payload['gifts'] = unlimited_gifts
    payload['retired_ids'] = sorted(retired_ids, key=int)
    payload['next_code'] = next_code
    if changed:
        _save_json(CATALOG_FILE, payload)
    return payload

def _merge_catalog(response: Dict[str, Any]) -> Dict[str, Any]:
    payload = _catalog_payload()
    if not response.get('modified'):
        return {
            'modified': False,
            'new': 0,
            'updated': 0,
            'total': len(payload['gifts']),
            'filtered': 0,
            'telegram': int(response.get('telegram_count', 0) or 0),
            'bot_api': int(response.get('bot_api_count', 0) or 0),
            'remote': int(response.get('remote_count', 0) or 0),
            'bot_api_error': str(response.get('bot_api_error') or ''),
            'remote_error': str(response.get('remote_error') or ''),
        }
    gifts = payload['gifts']
    previous_ids = {str(key) for key in gifts if str(key).isdigit()}
    next_code = max(1, int(payload.get('next_code', 1)))
    new_count = 0
    updated_count = 0
    now = int(time.time())
    all_incoming = [dict(item) for item in response.get('gifts', []) if isinstance(item, dict)]
    incoming_gifts = [item for item in all_incoming if not _is_limited_gift(item)]
    for incoming in incoming_gifts:
        source = str(incoming.get('source') or '')
        if source.startswith('telegram') or 'bot_api' in source:
            incoming['persistent'] = True
        if source.startswith('telegram'):
            incoming['telegram_verified'] = True
        if 'bot_api' in source:
            incoming['bot_api_verified'] = True
    filtered_count = len(all_incoming) - len(incoming_gifts)
    incoming_ids = {str(int(item['id'])) for item in incoming_gifts}
    limited_ids = {str(int(item['id'])) for item in all_incoming if _is_limited_gift(item)}
    blocked_limited_ids = {str(value) for value in payload.get('limited_ids', []) if str(value).strip().isdigit()}
    blocked_limited_ids.update(KNOWN_COLLECTIBLE_GIFT_IDS)
    blocked_limited_ids.update(limited_ids)
    blocked_limited_ids.difference_update(incoming_ids)
    for limited_id in limited_ids:
        gifts.pop(limited_id, None)
    authoritative = bool(response.get('authoritative'))
    retired_ids = {str(value) for value in payload.get('retired_ids', []) if str(value).strip().isdigit()}
    removed_ids: List[int] = []
    if authoritative:
        for old_id in sorted(previous_ids - incoming_ids, key=int):
            gifts.pop(old_id, None)
            retired_ids.add(old_id)
            removed_ids.append(int(old_id))
        retired_ids.difference_update(incoming_ids)
    else:
        builtin_ids = set(BUILTIN_UNLIMITED_GIFTS)
        for old_id, old_gift in list(gifts.items()):
            if not isinstance(old_gift, dict):
                continue
            if old_id in builtin_ids or _truthy(old_gift.get('persistent')):
                old_gift['removed'] = False
                old_gift['sold_out'] = False
                gifts[old_id] = old_gift
            elif old_id not in incoming_ids:
                old_gift['removed'] = True
                old_gift['sold_out'] = True
                old_gift['available_amount'] = 0
                old_gift['updated_at'] = now
                gifts[old_id] = old_gift
    for incoming in incoming_gifts:
        gift_id = str(int(incoming['id']))
        old = dict(gifts.get(gift_id) or {})
        if not old:
            incoming['code'] = next_code
            next_code += 1
            incoming['first_seen'] = now
            new_count += 1
        else:
            incoming['code'] = int(old.get('code') or next_code)
            if not old.get('code'):
                next_code += 1
            incoming['first_seen'] = int(old.get('first_seen') or now)
            if old.get('custom_title'):
                incoming['custom_title'] = old['custom_title']
            if old.get('persistent'):
                incoming['persistent'] = True
            if not int(incoming.get('price', 0) or 0) and int(old.get('price', 0) or 0):
                incoming['price'] = int(old['price'])
            updated_count += 1
        builtin = BUILTIN_UNLIMITED_GIFTS.get(gift_id)
        if builtin:
            incoming['emoji'] = builtin['emoji']
            incoming['title'] = builtin['title']
            if not int(incoming.get('price', 0) or 0):
                incoming['price'] = int(builtin['price'])
            incoming['builtin'] = True
            incoming['persistent'] = True
        incoming['updated_at'] = now
        incoming['removed'] = False
        gifts[gift_id] = incoming
    payload['hash'] = int(response.get('hash', 0) or 0)
    payload['next_code'] = next_code
    payload['gifts'] = gifts
    payload['limited_ids'] = sorted(blocked_limited_ids, key=int)
    payload['retired_ids'] = sorted(retired_ids, key=int)
    payload['updated_at'] = now
    payload['catalog_sources'] = {
        'telegram': int(response.get('telegram_count', 0) or 0),
        'bot_api': int(response.get('bot_api_count', 0) or 0),
        'remote': int(response.get('remote_count', 0) or 0),
        'remote_url': str(response.get('remote_source') or ''),
    }
    _save_json(CATALOG_FILE, payload)
    return {
        'modified': True,
        'new': new_count,
        'updated': updated_count,
        'total': len(gifts),
        'filtered': filtered_count,
        'telegram': int(response.get('telegram_count', 0) or 0),
        'bot_api': int(response.get('bot_api_count', 0) or 0),
        'remote': int(response.get('remote_count', 0) or 0),
        'bot_api_error': str(response.get('bot_api_error') or ''),
        'remote_error': str(response.get('remote_error') or ''),
        'removed': len(removed_ids),
        'removed_ids': sorted(removed_ids),
    }

def _refresh_catalog_sync() -> Dict[str, Any]:
    telegram_response: Dict[str, Any] = {'modified': False, 'hash': 0, 'gifts': []}
    telegram_error = ''
    try:
        telegram_response = _BRIDGE.call(_TG.refresh_catalog(0), timeout=60)
    except Exception as exc:
        telegram_error = _short_error(exc)
    bot_api_response = _fetch_bot_api_gifts()
    remote_response = _fetch_remote_unlimited_gifts()

    remote_by_id = {
        str(int(item['id'])): dict(item)
        for item in remote_response.get('gifts', [])
        if isinstance(item, dict)
        and str(item.get('id', '')).isdigit()
        and str(int(item['id'])) not in KNOWN_COLLECTIBLE_GIFT_IDS
        and not _is_limited_gift(item)
    }
    bot_api_by_id = {
        str(int(item['id'])): dict(item)
        for item in bot_api_response.get('gifts', [])
        if isinstance(item, dict)
        and str(item.get('id', '')).isdigit()
        and str(int(item['id'])) not in KNOWN_COLLECTIBLE_GIFT_IDS
    }
    telegram_by_id = {
        str(int(item['id'])): dict(item)
        for item in telegram_response.get('gifts', [])
        if isinstance(item, dict)
        and str(item.get('id', '')).isdigit()
        and str(int(item['id'])) not in KNOWN_COLLECTIBLE_GIFT_IDS
    }

    telegram_authoritative = bool(telegram_by_id) and not telegram_error
    bot_api_authoritative = bool(bot_api_by_id) and not str(bot_api_response.get('error') or '')
    if not telegram_authoritative and not bot_api_authoritative:
        details = '; '.join(
            part for part in (
                f'Telegram: {telegram_error}' if telegram_error else '',
                f'Bot API: {bot_api_response.get("error")}' if bot_api_response.get('error') else '',
            ) if part
        )
        raise RuntimeError('Не удалось получить подтверждённый актуальный каталог Telegram Gifts. Изменения не применены.' + (f' {details}' if details else ''))

    authoritative_ids = set()
    if telegram_authoritative:
        authoritative_ids.update(telegram_by_id)
    if bot_api_authoritative:
        authoritative_ids.update(bot_api_by_id)

    combined: Dict[str, Dict[str, Any]] = {}
    for gift_id in sorted(authoritative_ids, key=int):
        base = dict(remote_by_id.get(gift_id) or {})
        if gift_id in bot_api_by_id and bot_api_authoritative:
            item = bot_api_by_id[gift_id]
            merged = dict(base)
            merged.update(item)
            if base.get('title') and re.fullmatch(r'.*Telegram Gift \d+', str(item.get('title') or '')):
                merged['title'] = base['title']
                merged['emoji'] = base.get('emoji') or merged.get('emoji')
            merged['bot_api_verified'] = True
            merged['source'] = 'bot_api+remote_regular' if base else 'bot_api'
            base = merged
        if gift_id in telegram_by_id and telegram_authoritative:
            item = telegram_by_id[gift_id]
            merged = dict(base)
            merged.update(item)
            telegram_title = str(item.get('title') or '')
            if base.get('title') and re.fullmatch(r'.+ Подарок \d+', telegram_title):
                merged['title'] = base['title']
                merged['emoji'] = base.get('emoji') or merged.get('emoji')
            if not int(merged.get('price', 0) or 0) and int(base.get('price', 0) or 0):
                merged['price'] = int(base['price'])
            merged['telegram_verified'] = True
            sources = ['telegram']
            if gift_id in bot_api_by_id and bot_api_authoritative:
                sources.append('bot_api')
            if gift_id in remote_by_id:
                sources.append('remote_regular')
            merged['source'] = '+'.join(sources)
            base = merged
        base['persistent'] = not _is_limited_gift(base)
        combined[gift_id] = base

    response = {
        'modified': True,
        'authoritative': True,
        'hash': int(telegram_response.get('hash', 0) or 0),
        'gifts': list(combined.values()),
        'telegram_count': len(telegram_by_id),
        'bot_api_count': len(bot_api_by_id),
        'remote_count': len(remote_by_id),
        'remote_source': remote_response.get('source', ''),
        'remote_error': remote_response.get('error', ''),
        'bot_api_error': bot_api_response.get('error', ''),
        'telegram_error': telegram_error,
    }
    report = _merge_catalog(response)
    removed_ids = [int(value) for value in report.get('removed_ids', []) if str(value).strip().isdigit()]
    if removed_ids and _CARDINAL is not None:
        report['lots_reset'] = _reset_lots_for_removed_gifts(_CARDINAL, removed_ids)
    else:
        report['lots_reset'] = {'affected': 0, 'disabled': 0, 'failed': 0, 'lot_ids': []}
    return report

def _catalog_list() -> List[Dict[str, Any]]:
    gifts = [gift for gift in _catalog_payload().get('gifts', {}).values() if isinstance(gift, dict) and (not _is_limited_gift(gift))]
    return sorted(gifts, key=lambda item: int(item.get('code', 10 ** 9)))

def _gift_title(gift: Dict[str, Any]) -> str:
    return str(gift.get('custom_title') or gift.get('title') or f"🎁 Подарок {gift.get('code', '?')}")

def _gift_by_reference(reference: Any) -> Optional[Dict[str, Any]]:
    text = str(reference or '').strip()
    if not text:
        return None
    payload = _catalog_payload()
    direct = payload.get('gifts', {}).get(text)
    if isinstance(direct, dict) and (not _is_limited_gift(direct)):
        return dict(direct)
    for gift in payload.get('gifts', {}).values():
        if isinstance(gift, dict) and (not _is_limited_gift(gift)) and (str(gift.get('code')) == text):
            return dict(gift)
    return None

def _set_gift_title(gift_id: int, title: str) -> None:
    payload = _catalog_payload()
    gift = payload.get('gifts', {}).get(str(gift_id))
    if not isinstance(gift, dict) or _is_limited_gift(gift):
        raise KeyError('Подарок не найден в каталоге.')
    gift['custom_title'] = title.strip()[:80]
    payload['gifts'][str(gift_id)] = gift
    _save_json(CATALOG_FILE, payload)

def _order_field(obj: Any, name: str, default: Any=None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)

def _event_chat_id(event: Any) -> Any:
    return _order_field(_order_field(event, 'message'), 'chat_id') or _order_field(event, 'chat_id') or _order_field(_order_field(event, 'order'), 'chat_id')

def _full_order(cardinal: Any, order: Any) -> Any:
    order_id = _order_field(order, 'id') or _order_field(order, 'order_id')
    if order_id:
        try:
            return cardinal.account.get_order(str(order_id).lstrip('#'))
        except Exception as exc:
            logger.warning('Не удалось загрузить полный заказ #%s: %s', order_id, _short_error(exc))
    return order

def _subcategory_id(order: Any) -> Optional[int]:
    subcategory = _order_field(order, 'subcategory') or _order_field(order, 'sub_category')
    candidates = (_order_field(subcategory, 'id'), _order_field(order, 'subcategory_id'), _order_field(order, 'category_id'))
    for value in candidates:
        try:
            if value is not None:
                return int(value)
        except Exception:
            continue
    return None

def _order_is_paid(order: Any) -> bool:
    status = _order_field(order, 'status')
    if status is None:
        return True
    name = str(getattr(status, 'name', status)).upper()
    return name in {'PAID', 'ORDERSTATUSES.PAID', '0'} or name.endswith('.PAID')

def _order_quantity(order: Any) -> int:
    for name in ('amount', 'quantity', 'qty', 'count', 'items_count'):
        value = _order_field(order, name)
        try:
            number = int(value)
            if 0 < number <= 1000:
                return number
        except Exception:
            continue
    return 1

def _lot_id_candidates(order: Any) -> List[int]:
    result: List[int] = []
    objects = [order]
    for name in ('order', 'lot', 'lot_shortcut', 'offer', 'node', 'fields', 'data'):
        nested = _order_field(order, name)
        if nested is not None:
            objects.append(nested)
    for position, obj in enumerate(objects):
        names = ('lot_id', 'offer_id', 'node_id', 'id') if position > 0 else ('lot_id', 'offer_id', 'node_id')
        for name in names:
            try:
                value = int(_order_field(obj, name))
                if value > 0 and value not in result:
                    result.append(value)
            except Exception:
                continue
    return result

def _mapping_for_lot(lot_ids: Iterable[int]) -> Optional[Dict[str, Any]]:
    ids = {int(value) for value in lot_ids}
    for mapping in _cfg().get('mappings', []):
        try:
            if int(mapping.get('lot_id')) in ids:
                return dict(mapping)
        except Exception:
            continue
    return None

def _mapping_entries(mapping: Dict[str, Any], field: str='items') -> List[Dict[str, int]]:
    result: List[Dict[str, int]] = []
    for item in mapping.get(field, []) if isinstance(mapping.get(field), list) else []:
        try:
            result.append({'gift_id': int(item['gift_id']), 'quantity': max(1, min(100, int(item.get('quantity', 1))))})
        except Exception:
            continue
    return result

def _mapping_title(mapping: Dict[str, Any], field: Optional[str]=None) -> str:
    mode = str(mapping.get('mode') or 'single')
    entries = _mapping_entries(mapping, field or ('options' if mode == 'choice' else 'items'))
    parts: List[str] = []
    for item in entries:
        gift = _gift_by_reference(item['gift_id']) or {'id': item['gift_id']}
        title = _gift_title(gift)
        if int(item.get('quantity', 1)) > 1:
            title += f" ×{item['quantity']}"
        parts.append(title)
    if not parts:
        return 'подарок не выбран'
    if mode == 'choice':
        return ' / '.join(parts)
    return ' + '.join(parts)

def _order_context_text(*objects: Any) -> str:
    values: List[str] = []
    for obj in objects:
        candidates = [obj]
        nested_order = _order_field(obj, 'order')
        if nested_order is not None:
            candidates.append(nested_order)
        for candidate in candidates:
            for name in ('title', 'name', 'description', 'short_description', 'full_description', 'text', 'message_text', 'buyer_message'):
                try:
                    value = _order_field(candidate, name)
                except Exception:
                    value = None
                if value:
                    values.append(str(value))
    return re.sub('\\s+', ' ', ' '.join(values)).strip().lower()

def _profile_mapping_from_order(cardinal: Any, *objects: Any) -> Optional[Dict[str, Any]]:
    profile = getattr(cardinal, 'profile', None) or getattr(cardinal, 'tg_profile', None)
    if profile is None or not callable(getattr(profile, 'get_sorted_lots', None)):
        return None
    context = _order_context_text(*objects)
    if not context:
        return None
    mappings = {int(item.get('lot_id', 0)): dict(item) for item in _cfg().get('mappings', []) if str(item.get('lot_id', '')).isdigit()}
    if not mappings:
        return None
    candidates: List[Any] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                collect(child)
        elif isinstance(value, (list, tuple, set)):
            for child in value:
                collect(child)
        elif _order_field(value, 'id') is not None:
            candidates.append(value)
    try:
        collect(profile.get_sorted_lots(2) or {})
    except Exception:
        logger.debug('Не удалось получить профильные лоты для сопоставления заказа.', exc_info=True)
        return None
    for lot in candidates:
        try:
            lot_id = int(_order_field(lot, 'id'))
        except Exception:
            continue
        if lot_id not in mappings:
            continue
        parts = [_order_field(lot, 'server'), _order_field(lot, 'side'), _order_field(lot, 'description')]
        lot_text = re.sub('\\s+', ' ', ', '.join((str(value) for value in parts if value))).strip().lower()
        if lot_text and lot_text in context:
            return mappings[lot_id]
    return None

def _mapping_from_cached_title(*objects: Any) -> Optional[Dict[str, Any]]:
    context = _order_context_text(*objects)
    if not context:
        return None
    matches: List[Tuple[int, int, Dict[str, Any]]] = []
    for mapping in _cfg().get('mappings', []):
        title = re.sub('\\s+', ' ', str(mapping.get('lot_title') or '')).strip().lower()
        if title and title in context:
            matches.append((len(title), int(mapping.get('lot_id', 0)), dict(mapping)))
    if not matches:
        return None
    matches.sort(key=lambda item: (-item[0], item[1]))
    best_length = matches[0][0]
    best = [item for item in matches if item[0] == best_length]
    if len(best) != 1:
        logger.warning('LOT ID не определён: несколько настроенных лотов совпали по названию.')
        return None
    return best[0][2]

def _resolve_order_mapping(order: Any, extra: Any=None, cardinal: Any=None) -> Optional[Dict[str, Any]]:
    lot_ids = _lot_id_candidates(order)
    if extra is not None:
        lot_ids.extend((value for value in _lot_id_candidates(extra) if value not in lot_ids))
    mapping = _mapping_for_lot(lot_ids)
    if mapping:
        return mapping
    if cardinal is not None:
        mapping = _profile_mapping_from_order(cardinal, order, extra)
        if mapping:
            return mapping
    return _mapping_from_cached_title(order, extra)

def _username_from_text(text: Any) -> Optional[str]:
    if not text:
        return None
    value = re.sub('[\\u200b-\\u200f\\u2060\\ufeff]', '', str(text))
    patterns = ('@([A-Za-z0-9_]{5,32})', '(?:https?://)?t\\.me/([A-Za-z0-9_]{5,32})', '(?:username|ник|telegram|телеграм|tg|тг)\\s*[:=\\-]?\\s*@?([A-Za-z0-9_]{5,32})')
    for pattern in patterns:
        match = re.search(pattern, value, re.I)
        if match:
            return match.group(1)
    stripped = value.strip().lstrip('@').strip(' .,!?:').strip(chr(59))
    return stripped if re.fullmatch('[A-Za-z0-9_]{5,32}', stripped) else None

def _username_from_order_value(value: Any, depth: int=0) -> Optional[str]:
    if value is None or depth > 3:
        return None
    if isinstance(value, str):
        return _username_from_text(value)
    if isinstance(value, dict):
        priority = ('username', 'telegram_username', 'tg_username', 'telegram', 'tg', 'player', 'value', 'text')
        for key in priority:
            if key in value:
                username = _username_from_order_value(value.get(key), depth + 1)
                if username:
                    return username
        for child in value.values():
            username = _username_from_order_value(child, depth + 1)
            if username:
                return username
        return None
    if isinstance(value, (list, tuple, set)):
        for child in value:
            username = _username_from_order_value(child, depth + 1)
            if username:
                return username
        return None
    for name in ('username', 'telegram_username', 'tg_username', 'telegram', 'tg', 'player', 'value', 'text'):
        child = _order_field(value, name)
        if child is not None and child is not value:
            username = _username_from_order_value(child, depth + 1)
            if username:
                return username
    return None

def _username_from_order(order: Any, own_username: Any=None) -> Optional[str]:
    for name in ('player', 'username', 'telegram_username', 'tg_username', 'buyer_params', 'lot_params', 'buyer_message', 'fields', 'parameters', 'params', 'data'):
        username = _username_from_order_value(_order_field(order, name))
        if username and username.lower() != str(own_username or '').lstrip('@').lower():
            return username
    return None

def _order_buyer_id(*objects: Any) -> Any:
    for obj in objects:
        for value in (_order_field(obj, 'buyer_id'), _order_field(obj, 'customer_id'), _order_field(_order_field(obj, 'buyer'), 'id'), _order_field(_order_field(obj, 'customer'), 'id')):
            if value is not None:
                return value
    return None

def _order_buyer_username(*objects: Any) -> Optional[str]:
    for obj in objects:
        for value in (_order_field(obj, 'buyer_username'), _order_field(obj, 'customer_username'), _order_field(_order_field(obj, 'buyer'), 'username'), _order_field(_order_field(obj, 'customer'), 'username')):
            if value:
                return str(value).lstrip('@')
    return None

def _message_data(event: Any) -> Tuple[Any, Any, str, Any]:
    message = _order_field(event, 'message') or event
    chat_id = _order_field(message, 'chat_id') or _order_field(event, 'chat_id')
    author = _order_field(message, 'author_id') or _order_field(message, 'user_id') or _order_field(message, 'author')
    text = _order_field(message, 'text') or _order_field(event, 'text') or ''
    message_id = _order_field(message, 'id') or _order_field(message, 'message_id')
    return (chat_id, author, str(text), message_id)

def _event_author_name(event: Any) -> str:
    message = _order_field(event, 'message') or event
    author = _order_field(message, 'author')
    for value in (_order_field(author, 'username'), _order_field(author, 'name'), author if isinstance(author, str) else None, _order_field(message, 'author_username'), _order_field(message, 'username')):
        if value:
            return str(value).lstrip('@').strip()
    return ''

def _identity_id(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, (str, int)):
        return str(value).strip()
    for name in ('id', 'user_id', 'author_id'):
        nested = _order_field(value, name)
        if nested is not None:
            return str(nested).strip()
    return ''

def _paid_order_id_from_message(text: str) -> Optional[str]:
    if not text:
        return None
    paid = re.search('(?:оплатил(?:а)?\\s+заказ|заказ\\s+оплачен|has\\s+paid\\s+for\\s+order|paid\\s+the\\s+order)\\s+#([A-Z0-9]{6,})', text, re.I)
    return paid.group(1).upper() if paid else None

def _load_paid_order_from_message(cardinal: Any, order_id: str, chat_id: Any, text: str) -> None:
    existing = _order_record(order_id)
    if existing:
        old_chat = existing.get('chat_id')
        if chat_id is not None and str(old_chat) != str(chat_id) and re.fullmatch(r'users-\d+-\d+', str(old_chat or '')):
            history = [str(value) for value in existing.get('chat_history', []) if value is not None]
            if old_chat is not None and str(old_chat) not in history:
                history.append(str(old_chat))
            _update_order(order_id, chat_id=chat_id, chat_history=history[-8:])
            _order_log('info', order_id, 'chat_id обновлён по системному сообщению оплаты', старый_chat=old_chat, новый_chat=chat_id, статус=existing.get('status'))
        else:
            _order_log('info', order_id, 'системное сообщение об оплате для уже принятого заказа', статус=existing.get('status'), chat=chat_id)
        return
    order = None
    try:
        getter = getattr(cardinal.account, 'get_order_shortcut', None)
        if callable(getter):
            order = getter(order_id)
    except Exception:
        logger.debug('Краткий заказ #%s не загружен.', order_id, exc_info=True)
    if order is None:
        try:
            sales = cardinal.account.get_sales(id=order_id)
            rows = sales[1] if isinstance(sales, tuple) and len(sales) > 1 else []
            order = rows[0] if rows else None
        except Exception:
            logger.debug('Заказ #%s не найден в списке продаж.', order_id, exc_info=True)
    if order is None:
        try:
            order = cardinal.account.get_order(order_id)
        except Exception as exc:
            logger.error('Не удалось загрузить оплаченный заказ #%s: %s', order_id, _short_error(exc))
            return
    logger.info('Оплаченный заказ #%s обнаружен по системному сообщению FunPay.', order_id)
    new_order_handler(cardinal, {'order': order, 'chat_id': chat_id, 'text': text, 'message_text': text, 'source': 'paid_message'})

def _is_own_or_auto_message(cardinal: Any, event: Any, author: Any) -> bool:
    message = _order_field(event, 'message') or event
    if bool(_order_field(message, 'is_autoreply')) or bool(_order_field(message, 'by_bot')):
        return True
    account_id = _order_field(cardinal.account, 'id')
    if author is not None and account_id is not None and (str(author) == str(account_id)):
        return True
    author_name = str(_order_field(message, 'author') or '').lstrip('@').lower()
    own_name = str(_order_field(cardinal.account, 'username') or '').lstrip('@').lower()
    return bool(author_name and own_name and (author_name == own_name))
QUEUE_MODE_STRICT = 1
QUEUE_MODE_READY = 2
QUEUE_MODE_ROTATE = 3
QUEUE_ROTATION_TIMEOUT_SECONDS = 300
QUEUE_ACTIVE_STATUSES = {'await_choice', 'await_signature_choice', 'await_signature_text', 'await_username', 'await_anonymous', 'await_confirm', 'sending'}

def _queue_mode() -> int:
    try:
        return max(QUEUE_MODE_STRICT, min(QUEUE_MODE_ROTATE, int(_cfg().get('queue_mode', QUEUE_MODE_STRICT))))
    except Exception:
        return QUEUE_MODE_STRICT

def _queue_mode_label(mode: Optional[int]=None) -> str:
    selected = _queue_mode() if mode is None else int(mode)
    return {QUEUE_MODE_STRICT: 'СТРОГАЯ', QUEUE_MODE_READY: 'ПРОПУСК ГОТОВЫХ', QUEUE_MODE_ROTATE: 'ТАЙМАУТ→В КОНЕЦ (5М)'}.get(selected, 'СТРОГАЯ')

def _queue_sort_key(record: Dict[str, Any]) -> Tuple[int, int, str]:
    created = int(record.get('created_at', 0) or 0)
    return (int(record.get('queue_priority_at') or created), created, str(record.get('order_id') or ''))

def _queue_blocking_order(chat_id: Any) -> Optional[Dict[str, Any]]:
    with _ORDERS_LOCK:
        candidates = [dict(record) for record in _ORDERS.values() if record.get('status') in QUEUE_ACTIVE_STATUSES and (_queue_mode() != QUEUE_MODE_READY or str(record.get('chat_id')) == str(chat_id))]
    return sorted(candidates, key=_queue_sort_key)[0] if candidates else None

def _queue_position(record: Dict[str, Any]) -> int:
    mode = _queue_mode()
    with _ORDERS_LOCK:
        candidates = [dict(item) for item in _ORDERS.values() if item.get('status') in QUEUE_ACTIVE_STATUSES | {'queued'} and (mode != QUEUE_MODE_READY or str(item.get('chat_id')) == str(record.get('chat_id')))]
    ordered = sorted(candidates, key=_queue_sort_key)
    for index, item in enumerate(ordered, start=1):
        if str(item.get('order_id')) == str(record.get('order_id')):
            return index
    return max(1, len(ordered))

def _pending_order_for_chat(chat_id: Any) -> Optional[Dict[str, Any]]:
    active_statuses = {'await_choice', 'await_signature_choice', 'await_signature_text', 'await_username', 'await_anonymous', 'await_confirm', 'queued', 'sending'}
    with _ORDERS_LOCK:
        candidates = [dict(record) for record in _ORDERS.values() if str(record.get('chat_id')) == str(chat_id) and record.get('status') in active_statuses]
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: int(item.get('created_at', 0)))[0]

def _interactive_order_for_chat(chat_id: Any, author: Any=None, author_name: str='') -> Optional[Dict[str, Any]]:
    statuses = {'await_choice', 'await_signature_choice', 'await_signature_text', 'await_username', 'await_anonymous', 'await_confirm'}
    with _ORDERS_LOCK:
        active = [dict(record) for record in _ORDERS.values() if record.get('status') in statuses]
    exact = [record for record in active if str(record.get('chat_id')) == str(chat_id)]
    if exact:
        return sorted(exact, key=lambda item: int(item.get('created_at', 0)))[0]
    if not active:
        return None
    author_id = _identity_id(author)
    normalized_name = str(author_name or '').lstrip('@').lower()
    matched: List[Dict[str, Any]] = []
    for record in active:
        record_buyer_id = _identity_id(record.get('buyer_id'))
        record_buyer_name = str(record.get('buyer_username') or '').lstrip('@').lower()
        compound_chat_parts = re.findall('\\d+', str(record.get('chat_id') or ''))
        id_matches = bool(author_id and (record_buyer_id and author_id == record_buyer_id or author_id in compound_chat_parts))
        name_matches = bool(normalized_name and record_buyer_name and (normalized_name == record_buyer_name))
        if id_matches or name_matches:
            matched.append(record)
    if not matched and len(active) == 1 and re.fullmatch('users-\\d+-\\d+', str(active[0].get('chat_id') or '')):
        matched = active
    if not matched:
        return None
    record = sorted(matched, key=lambda item: int(item.get('created_at', 0)))[0]
    old_chat_id = record.get('chat_id')
    if str(old_chat_id) != str(chat_id):
        history = [str(value) for value in record.get('chat_history', []) if value is not None]
        if old_chat_id is not None and str(old_chat_id) not in history:
            history.append(str(old_chat_id))
        record = _update_order(record['order_id'], chat_id=chat_id, chat_history=history[-8:])
        _order_log('warning', record['order_id'], 'чат перепривязан', старый_chat=old_chat_id, новый_chat=chat_id, покупатель=author_id or normalized_name)
    return record

def _format_mapping(mapping: Dict[str, Any]) -> str:
    mode_labels = {'single': 'один', 'combo': 'комбо', 'choice': 'на выбор'}
    title = mapping.get('lot_title') or f"LOT {mapping.get('lot_id')}"
    return f"{('🟢' if mapping.get('active', True) else '🔴')} <b>{_h(str(title)[:45])}</b> [<code>{_h(mapping.get('lot_id'))}</code>]\n   {mode_labels.get(str(mapping.get('mode')), 'один')}: <b>{_h(_mapping_title(mapping))}</b>"

def _list_funpay_lots(cardinal: Any, category_id: int) -> List[Any]:
    account = cardinal.account
    lots_by_id: Dict[int, Any] = {}
    try:
        for lot in account.get_my_subcategory_lots(int(category_id)) or []:
            lot_id = int(_order_field(lot, 'id'))
            lots_by_id[lot_id] = lot
    except Exception:
        logger.debug('get_my_subcategory_lots(%s) не сработал.', category_id, exc_info=True)
    try:
        updater = getattr(cardinal, 'update_lots_and_categories', None)
        if callable(updater):
            updater()
        profile = getattr(cardinal, 'tg_profile', None) or getattr(cardinal, 'profile', None)
        candidate_ids: set[int] = set()

        def collect(value: Any) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    with suppress(Exception):
                        key_id = int(getattr(key, 'id', key))
                        if key_id > 0:
                            candidate_ids.add(key_id)
                    collect(child)
            elif isinstance(value, (list, tuple, set)):
                for child in value:
                    collect(child)
            else:
                with suppress(Exception):
                    value_id = int(getattr(value, 'id'))
                    if value_id > 0:
                        candidate_ids.add(value_id)
        if profile and callable(getattr(profile, 'get_sorted_lots', None)):
            for mode in (2, 1, 0, 3):
                with suppress(Exception):
                    collect(profile.get_sorted_lots(mode) or {})
        for lot_id in sorted(candidate_ids):
            with suppress(Exception):
                fields = account.get_lot_fields(lot_id)
                if fields and _subcategory_id(fields) == int(category_id):
                    lots_by_id[lot_id] = fields
    except Exception:
        logger.debug('Профильное получение лотов не сработало.', exc_info=True)
    try:
        for category in account.get_categories() or []:
            for subcategory in _order_field(category, 'subcategories', []) or []:
                if int(_order_field(subcategory, 'id', 0)) != int(category_id):
                    continue
                for lot in _order_field(subcategory, 'lots', []) or []:
                    with suppress(Exception):
                        lots_by_id[int(_order_field(lot, 'id'))] = lot
    except Exception:
        logger.debug('Запасное получение лотов через категории не сработало.', exc_info=True)
    return list(lots_by_id.values())

def _scan_funpay_lots(cardinal: Any) -> Dict[str, int]:
    cached: Dict[int, Dict[str, Any]] = {}
    errors = 0
    for category_id in _cfg().get('category_ids', []):
        for lot in _list_funpay_lots(cardinal, int(category_id)):
            try:
                lot_id = int(_order_field(lot, 'id'))
                fields = lot
                if not any((_order_field(fields, key) for key in ('title', 'name', 'description'))):
                    fields = cardinal.account.get_lot_fields(lot_id)
                title = _order_field(fields, 'title') or _order_field(fields, 'name') or _order_field(fields, 'short_description') or _order_field(fields, 'description') or f'LOT {lot_id}'
                cached[lot_id] = {'lot_id': lot_id, 'title': re.sub('\\s+', ' ', str(title)).strip()[:120], 'active': bool(_order_field(fields, 'active', _order_field(lot, 'active', True))), 'category_id': int(category_id)}
            except Exception as exc:
                errors += 1
                logger.warning('Не удалось прочитать FunPay-лот: %s', _short_error(exc))
    rows = sorted(cached.values(), key=lambda item: (str(item.get('title', '')).lower(), int(item['lot_id'])))
    _set_cfg(lot_cache=rows)
    return {'found': len(rows), 'errors': errors}

def _save_lot_mapping(mapping: Dict[str, Any]) -> None:
    mappings = [item for item in _cfg().get('mappings', []) if int(item.get('lot_id', 0)) != int(mapping['lot_id'])]
    mappings.append(mapping)
    _set_cfg(mappings=sorted(mappings, key=lambda item: int(item['lot_id'])))

def _save_lot_active_states(states: Dict[int, bool]) -> None:
    if not states:
        return
    mappings = [dict(item) for item in _cfg().get('mappings', [])]
    lot_cache = [dict(item) for item in _cfg().get('lot_cache', [])]
    for mapping in mappings:
        lot_id = int(mapping.get('lot_id', 0) or 0)
        if lot_id in states:
            mapping['active'] = bool(states[lot_id])
    for lot in lot_cache:
        lot_id = int(lot.get('lot_id', 0) or 0)
        if lot_id in states:
            lot['active'] = bool(states[lot_id])
    _set_cfg(mappings=mappings, lot_cache=lot_cache)

def _reset_lots_for_removed_gifts(cardinal: Any, removed_ids: Iterable[int]) -> Dict[str, Any]:
    removed = {int(value) for value in removed_ids if str(value).strip().isdigit()}
    if not removed:
        return {'affected': 0, 'disabled': 0, 'failed': 0, 'lot_ids': []}
    settings = _cfg()
    mappings = [dict(item) for item in settings.get('mappings', [])]
    affected: List[Tuple[int, List[int]]] = []
    remaining: List[Dict[str, Any]] = []
    for mapping in mappings:
        referenced: set[int] = set()
        for field in ('items', 'options'):
            for item in mapping.get(field, []) if isinstance(mapping.get(field), list) else []:
                try:
                    referenced.add(int(item.get('gift_id')))
                except Exception:
                    continue
        matched = sorted(referenced & removed)
        if matched:
            try:
                lot_id = int(mapping.get('lot_id', 0) or 0)
            except Exception:
                lot_id = 0
            if lot_id > 0:
                affected.append((lot_id, matched))
            continue
        remaining.append(mapping)
    if not affected:
        return {'affected': 0, 'disabled': 0, 'failed': 0, 'lot_ids': []}
    lot_cache = [dict(item) for item in settings.get('lot_cache', [])]
    disabled_ids: set[int] = set()
    failed = 0
    for lot_id, matched in affected:
        try:
            fields = cardinal.account.get_lot_fields(lot_id)
            fields.active = False
            cardinal.account.save_lot(fields)
            disabled_ids.add(lot_id)
            logger.warning('LOT %s выключен: удалён подарок Telegram id=%s. Настройка подарка сброшена.', lot_id, ','.join(str(value) for value in matched))
        except Exception as exc:
            failed += 1
            logger.error('Не удалось выключить LOT %s после удаления подарка Telegram id=%s: %s', lot_id, ','.join(str(value) for value in matched), _short_error(exc))
    for lot in lot_cache:
        try:
            lot_id = int(lot.get('lot_id', 0) or 0)
        except Exception:
            continue
        if lot_id in disabled_ids:
            lot['active'] = False
    _set_cfg(mappings=remaining, lot_cache=lot_cache)
    return {
        'affected': len(affected),
        'disabled': len(disabled_ids),
        'failed': failed,
        'lot_ids': [lot_id for lot_id, _ in affected],
    }

def _set_one_lot_state(cardinal: Any, lot_id: int, active: bool) -> None:
    fields = cardinal.account.get_lot_fields(int(lot_id))
    fields.active = bool(active)
    cardinal.account.save_lot(fields)
    _save_lot_active_states({int(lot_id): bool(active)})

def _set_managed_lots_state(cardinal: Any, active: bool) -> Dict[str, int]:
    result = {'ok': 0, 'failed': 0}
    mappings = _cfg().get('mappings', [])
    changed_states: Dict[int, bool] = {}
    for mapping in mappings:
        lot_id = int(mapping.get('lot_id', 0))
        if not lot_id:
            continue
        try:
            fields = cardinal.account.get_lot_fields(lot_id)
            fields.active = bool(active)
            cardinal.account.save_lot(fields)
            changed_states[lot_id] = bool(active)
            result['ok'] += 1
        except Exception as exc:
            result['failed'] += 1
            logger.error('Не удалось изменить состояние LOT %s: %s', lot_id, _short_error(exc))
    _save_lot_active_states(changed_states)
    return result

def _refund_order(cardinal: Any, record: Dict[str, Any], reason: str) -> bool:
    if int(record.get('sent_qty', 0)) > 0:
        logger.error('Автовозврат #%s запрещён: уже отправлено %s.', record.get('order_id'), record.get('sent_qty'))
        return False
    try:
        cardinal.account.refund(str(record['order_id']))
        _update_order(record['order_id'], status='refunded', failure_reason=reason)
        _send_funpay(cardinal, record['chat_id'], '✅ Средства за заказ возвращены.')
        return True
    except Exception as exc:
        logger.error('Автовозврат #%s не выполнен: %s', record.get('order_id'), _short_error(exc))
        return False

def _maybe_deactivate_on_limits(cardinal: Any, reason: str) -> None:
    if not _cfg().get('auto_deactivate_on_flood', False):
        return
    result = _set_managed_lots_state(cardinal, False)
    logger.warning('Лоты деактивированы после ограничения Telegram: %s, %s', reason, result)
    owner = _cfg().get('owner_chat_id')
    if owner and _cfg().get('notify_lots_disabled', True) and getattr(cardinal, 'telegram', None):
        with suppress(Exception):
            cardinal.telegram.bot.send_message(owner, f"⚠️ Лоты Telegram Gifts отключены: {_h(reason)}.\nУспешно: {result['ok']}, ошибок: {result['failed']}.", parse_mode='HTML')

def _precheck_order_still_paid(cardinal: Any, order_id: str) -> Tuple[bool, Any]:
    try:
        order = cardinal.account.get_order(str(order_id).lstrip('#'))
        return (_order_is_paid(order), order)
    except Exception as exc:
        logger.warning('Не удалось повторно проверить статус заказа #%s: %s', order_id, _short_error(exc))
        return (False, None)

def _scaled_delivery_items(entries: List[Dict[str, int]], units: int) -> List[Dict[str, int]]:
    return [{'gift_id': int(item['gift_id']), 'quantity': max(1, int(item.get('quantity', 1))) * max(1, units)} for item in entries]

def _choice_options_text(record: Dict[str, Any]) -> str:
    lines: List[str] = []
    for number, item in enumerate(record.get('choice_options', []), start=1):
        gift = _gift_by_reference(item.get('gift_id')) or {'id': item.get('gift_id')}
        quantity = max(1, int(item.get('quantity', 1))) * max(1, int(record.get('unit_amount', 1)))
        suffix = f' ×{quantity}' if quantity > 1 else ''
        lines.append(f'{number}. {_gift_title(gift)}{suffix}')
    return '\n'.join(lines)

def _prompt_order_choice(cardinal: Any, record: Dict[str, Any]) -> None:
    _update_order(record['order_id'], status='await_choice', turn_started_at=int(time.time()))
    _send_funpay(cardinal, record['chat_id'], _template('choice_required', lot_title=record.get('lot_title') or record.get('gift_title') or 'Telegram Gifts', choice_options=_choice_options_text(record), order_id=record['order_id']))

def _prompt_anonymous_choice(cardinal: Any, record: Dict[str, Any]) -> None:
    updated = _update_order(record['order_id'], status='await_anonymous', turn_started_at=int(time.time()))
    _order_log('info', record['order_id'], 'ожидаю выбор анонимности покупателем')
    _send_funpay(cardinal, updated['chat_id'], _template('anonymous_required', gift_title=updated.get('gift_title') or 'Telegram Gifts', qty=updated.get('qty', 1), username=updated.get('username') or '', order_id=updated['order_id']))

def _prompt_signature_choice(cardinal: Any, record: Dict[str, Any]) -> None:
    updated = _update_order(record['order_id'], status='await_signature_choice', turn_started_at=int(time.time()))
    _order_log('info', record['order_id'], 'ожидаю выбор подписи покупателем')
    _send_funpay(cardinal, updated['chat_id'], '✍️ Добавить подпись к подарку?\n1. Да\n2. Нет\n\nОтправьте 1 или 2 одним сообщением.')

def _parse_signature_choice(text: str) -> Optional[bool]:
    normalized = re.sub(r'\s+', ' ', str(text or '').strip().lower())
    if normalized in {'1', 'да', 'yes', 'с подписью', 'подпись'}:
        return True
    if normalized in {'2', 'нет', 'no', 'без подписи', 'без'}:
        return False
    return None

def _apply_signature_choice(cardinal: Any, record: Dict[str, Any], use_signature: bool) -> None:
    if use_signature:
        updated = _update_order(record['order_id'], status='await_signature_text', signature='', signature_decided=False, turn_started_at=int(time.time()))
        _order_log('info', record['order_id'], 'покупатель выбрал подпись, ожидаю текст')
        _send_funpay(cardinal, updated['chat_id'], f'✍️ Напишите подпись к подарку одним сообщением (до {SIGNATURE_MESSAGE_MAX} символов).')
        return
    updated = _update_order(record['order_id'], signature='', signature_decided=True, status='queued', turn_started_at=int(time.time()))
    _send_funpay(cardinal, updated['chat_id'], '✅ Подарок будет отправлен без подписи.')
    _order_log('info', record['order_id'], 'покупатель отказался от подписи')
    _continue_username_flow(cardinal, updated)

def _continue_signature_flow(cardinal: Any, record: Dict[str, Any]) -> None:
    mode = str(record.get('signature_mode') or _signature_mode()).strip().lower()
    if mode == SIGNATURE_MODE_BUYER and not bool(record.get('signature_decided')):
        _prompt_signature_choice(cardinal, record)
        return
    if mode == SIGNATURE_MODE_OWNER:
        signature = _normalize_signature(record.get('signature') or _signature_text())
        updated = _update_order(record['order_id'], signature=signature, signature_decided=True, status='queued')
    else:
        updated = _update_order(record['order_id'], signature=_normalize_signature(record.get('signature') or ''), signature_decided=True, status='queued')
    _continue_username_flow(cardinal, updated)

def _continue_after_username(cardinal: Any, record: Dict[str, Any]) -> None:
    anonymous = _order_anonymous_value(record)
    if anonymous is None:
        _prompt_anonymous_choice(cardinal, record)
        return
    updated = _update_order(record['order_id'], anonymous=anonymous, status='await_confirm', turn_started_at=int(time.time()))
    username = str(updated.get('username') or '').lstrip('@')
    source = str(updated.get('username_source') or 'manual')
    anonymous_label = _anonymous_value_label(anonymous)
    if source == 'order_auto':
        _order_log('info', updated['order_id'], 'автовыдача по нику из заказа', ник=f'@{username}', анонимность=anonymous_label)
        _schedule_job(f"send:{updated['order_id']}", _deliver_order, cardinal, str(updated['order_id']))
        return
    if source == 'order_suggested':
        _send_funpay(cardinal, updated['chat_id'], _template('order_username_suggested', gift_title=updated.get('gift_title') or 'Telegram Gifts', qty=updated.get('qty', 1), username=username, anonymous_label=anonymous_label, order_id=updated['order_id']))
        _order_log('info', updated['order_id'], 'предложен ник из заказа, ожидаю +', ник=f'@{username}', анонимность=anonymous_label)
        return
    if _cfg().get('require_plus', True):
        _send_funpay(cardinal, updated['chat_id'], _template('username_valid', gift_title=updated.get('gift_title') or 'Telegram Gifts', qty=updated.get('qty', 1), username=username, anonymous_label=anonymous_label, order_id=updated['order_id']))
        _order_log('info', updated['order_id'], 'ожидаю + от покупателя', ник=f'@{username}', анонимность=anonymous_label)
        return
    _order_log('info', updated['order_id'], 'отправка без +', ник=f'@{username}', анонимность=anonymous_label)
    _schedule_job(f"send:{updated['order_id']}", _deliver_order, cardinal, str(updated['order_id']))

def _apply_anonymous_choice(cardinal: Any, record: Dict[str, Any], anonymous: bool) -> None:
    anonymous = bool(anonymous)
    label = _anonymous_value_label(anonymous)
    updated = _update_order(record['order_id'], anonymous=anonymous, status='await_confirm', turn_started_at=int(time.time()))
    _send_funpay(cardinal, updated['chat_id'], _template('anonymous_saved', anonymous_label=label, gift_title=updated.get('gift_title') or 'Telegram Gifts', qty=updated.get('qty', 1), username=updated.get('username') or '', order_id=updated['order_id']))
    _order_log('info', updated['order_id'], 'покупатель выбрал анонимность', значение=label)
    _continue_after_username(cardinal, updated)

def _parse_anonymous_choice(text: str) -> Optional[bool]:
    normalized = re.sub('\\s+', ' ', str(text or '').strip().lower())
    if normalized in {'1', 'анонимно', 'аноним', 'вкл', 'включено', 'да'}:
        return True
    if normalized in {'2', 'не анонимно', 'неанонимно', 'с именем', 'выкл', 'выключено', 'нет'}:
        return False
    return None

def _continue_username_flow(cardinal: Any, record: Dict[str, Any]) -> None:
    username = str(record.get('username') or '').lstrip('@')
    source = str(record.get('username_source') or 'manual')
    if not username and record.get('suggested_username'):
        username = str(record['suggested_username']).lstrip('@')
        source = 'order_suggested'
    if username:
        _schedule_job(f"username:{record['order_id']}", _accept_username, cardinal, record, username, source)
        return
    _update_order(record['order_id'], status='await_username', turn_started_at=int(time.time()))
    _order_log('info', record['order_id'], 'ожидаю ник покупателя', chat=record.get('chat_id'))
    _send_funpay(cardinal, record['chat_id'], _template('purchase_created', gift_title=record.get('gift_title') or 'Telegram Gifts', qty=record.get('qty', 1), order_id=record['order_id']))

def _apply_order_choice(cardinal: Any, record: Dict[str, Any], choice_number: int) -> None:
    options = record.get('choice_options', [])
    if not 1 <= int(choice_number) <= len(options):
        _send_funpay(cardinal, record['chat_id'], f'❌ Отправьте номер варианта от 1 до {len(options)}.')
        return
    selected = dict(options[int(choice_number) - 1])
    units = max(1, int(record.get('unit_amount', 1)))
    delivery_items = _scaled_delivery_items([selected], units)
    gift = _gift_by_reference(selected.get('gift_id')) or {'id': selected.get('gift_id')}
    title = _gift_title(gift)
    total = sum((int(item['quantity']) for item in delivery_items))
    updated = _update_order(record['order_id'], choice_number=int(choice_number), delivery_items=delivery_items, gift_id=int(selected['gift_id']), gift_title=title, qty=total, status='queued')
    _send_funpay(cardinal, record['chat_id'], _template('choice_saved', choice_number=choice_number, gift_title=title, order_id=record['order_id']))
    _order_log('info', record['order_id'], 'вариант выбран', вариант=choice_number, подарок=title, количество=total)
    _continue_signature_flow(cardinal, updated)

def _activate_next_order(cardinal: Any, chat_id: Any=None) -> None:
    mode = _queue_mode()
    with _ORDERS_LOCK:
        active = [dict(record) for record in _ORDERS.values() if record.get('status') in QUEUE_ACTIVE_STATUSES and (mode != QUEUE_MODE_READY or str(record.get('chat_id')) == str(chat_id))]
        queued = [dict(record) for record in _ORDERS.values() if record.get('status') == 'queued' and (mode != QUEUE_MODE_READY or str(record.get('chat_id')) == str(chat_id))]
    if active:
        return
    if not queued:
        return
    record = sorted(queued, key=_queue_sort_key)[0]
    if record.get('mapping_mode') == 'choice' and (not record.get('choice_number')):
        _prompt_order_choice(cardinal, record)
        return
    _continue_signature_flow(cardinal, record)

def _deliver_order(cardinal: Any, order_id: str) -> None:
    with _DELIVERY_LOCK:
        _deliver_order_locked(cardinal, order_id)

def _deliver_order_locked(cardinal: Any, order_id: str) -> None:
    record = _order_record(order_id)
    if not record:
        _order_log('warning', order_id, 'отправка отменена, запись заказа не найдена')
        return
    if record.get('status') not in {'await_confirm', 'queued'}:
        _order_log('warning', order_id, 'отправка отменена из-за статуса', статус=record.get('status'))
        return
    _order_log('info', order_id, 'запуск выдачи', ник=f"@{str(record.get('username') or '').lstrip('@')}", подарок=record.get('gift_title'), количество=record.get('qty'), режим_очереди=_queue_mode_label())
    if _queue_mode() in {QUEUE_MODE_STRICT, QUEUE_MODE_ROTATE}:
        with _ORDERS_LOCK:
            queue = sorted((dict(item) for item in _ORDERS.values() if item.get('status') in QUEUE_ACTIVE_STATUSES | {'queued'}), key=_queue_sort_key)
        if queue and str(queue[0].get('order_id')) != str(order_id):
            queued = _update_order(order_id, status='queued', turn_started_at=None)
            _order_log('info', order_id, 'подтверждение принято, ожидаю очередь', позиция=_queue_position(queued))
            _send_funpay(cardinal, queued.get('chat_id'), f'✅ Подтверждение принято. Позиция в очереди: {_queue_position(queued)}. Отправка начнётся автоматически, когда подойдёт очередь.')
            return
    if int(record.get('sent_qty', 0)) > 0:
        _update_order(order_id, status='manual_review', failure_reason='Повтор после частичной отправки запрещён.')
        return
    paid, _ = _precheck_order_still_paid(cardinal, order_id)
    if not paid:
        _order_log('warning', order_id, 'выдача остановлена, заказ уже не оплачен')
        _update_order(order_id, status='cancelled', failure_reason='Заказ уже не находится в статусе PAID.')
        _send_funpay(cardinal, record['chat_id'], '⚠️ Выдача остановлена: заказ уже не находится в статусе «Оплачен».')
        _activate_next_order(cardinal, record['chat_id'])
        return
    minimum_balance = max(0, int(_cfg().get('min_total_stars', 0)))
    if minimum_balance > 0:
        try:
            balances = _BRIDGE.call(_TG.balances(), timeout=45)
            known = [int(value) for value in balances.values() if isinstance(value, int)]
            total_balance = sum(known)
        except Exception:
            known = []
            total_balance = 0
        if known and total_balance < minimum_balance:
            reason = f'общий баланс {total_balance}⭐️ ниже минимального {minimum_balance}⭐️'
            _order_log('error', order_id, 'не пройдена проверка баланса', причина=reason)
            failed_record = _update_order(order_id, status='failed', sent_qty=0, failure_reason=reason)
            _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
            if _cfg().get('auto_deactivate_on_flood'):
                _maybe_deactivate_on_limits(cardinal, reason)
            if _cfg().get('auto_refund'):
                _refund_order(cardinal, failed_record, reason)
            _activate_next_order(cardinal, record['chat_id'])
            return
    delivery_items = [dict(item) for item in record.get('delivery_items', []) if isinstance(item, dict)]
    if not delivery_items and record.get('gift_id'):
        delivery_items = [{'gift_id': int(record['gift_id']), 'quantity': int(record.get('qty', 1))}]
    gifts: Dict[int, Dict[str, Any]] = {}
    for item in delivery_items:
        gift = _gift_by_reference(item.get('gift_id'))
        if not gift:
            reason = f"подарок {item.get('gift_id')} отсутствует в локальном каталоге"
            _update_order(order_id, status='failed', failure_reason=reason)
            _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
            _activate_next_order(cardinal, record['chat_id'])
            return
        if gift.get('sold_out') or gift.get('removed'):
            reason = f'подарок «{_gift_title(gift)}» распродан или удалён из каталога Telegram'
            _update_order(order_id, status='failed', failure_reason=reason)
            _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
            if _cfg().get('auto_refund'):
                _refund_order(cardinal, record, reason)
            _activate_next_order(cardinal, record['chat_id'])
            return
        gifts[int(gift['id'])] = gift
    if not delivery_items:
        reason = 'для лота не настроен состав выдачи'
        _update_order(order_id, status='failed', failure_reason=reason)
        _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
        _activate_next_order(cardinal, record['chat_id'])
        return
    anonymous = _order_anonymous_value(record)
    if anonymous is None:
        _prompt_anonymous_choice(cardinal, record)
        return
    username = str(record.get('username') or '').lstrip('@')
    quantity = sum((max(1, int(item.get('quantity', 1))) for item in delivery_items))
    gift_title = str(record.get('gift_title') or ' + '.join((_gift_title(gifts[int(x['gift_id'])]) for x in delivery_items)))
    delivery_request = [
        {
            'gift_id': int(gifts[int(item['gift_id'])]['id']),
            'quantity': max(1, int(item.get('quantity', 1))),
            'gift_price': int(gifts[int(item['gift_id'])].get('price', 0) or 0),
        }
        for item in delivery_items
    ]
    try:
        preflight = _BRIDGE.call(_TG.check_delivery(delivery_request), timeout=60)
    except Exception as exc:
        preflight = {'ok': False, 'sent': 0, 'reason': f'Не удалось проверить баланс Stars: {_short_error(exc)}', 'accounts': []}
    if not preflight.get('ok'):
        reason = str(preflight.get('reason') or 'Не удалось подтвердить достаточный баланс Stars для всего заказа.')
        _order_log('error', order_id, 'обязательная проверка баланса не пройдена', причина=reason)
        failed_record = _update_order(order_id, status='failed', sent_qty=0, failure_reason=reason)
        _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
        if _cfg().get('auto_deactivate_on_flood'):
            _maybe_deactivate_on_limits(cardinal, reason)
        if _cfg().get('auto_refund'):
            _refund_order(cardinal, failed_record, reason)
        else:
            _notify_owner_order_problem(cardinal, order_id, reason)
        _activate_next_order(cardinal, record['chat_id'])
        return
    _order_log('info', order_id, 'баланс зарезервирован на весь заказ', требуется=f"{preflight.get('required_stars', 0)}⭐️", доступно=f"{preflight.get('available_stars', 0)}⭐️")
    _update_order(order_id, status='sending', send_started_at=int(time.time()), required_stars=int(preflight.get('required_stars', 0) or 0))
    signature = _normalize_signature(record.get('signature') or '')
    _order_log('info', order_id, 'отправляю подарки', ник=f'@{username}', состав=gift_title, количество=quantity, подпись=('есть' if signature else 'нет'))
    _send_funpay(cardinal, record['chat_id'], _template('sending', gift_title=gift_title, qty=quantity, username=username, order_id=order_id))
    delivery_future = _BRIDGE.submit(_TG.send_delivery(username=username, items=delivery_request, anonymous=anonymous, signature=signature, force_balance=False))
    try:
        result = delivery_future.result(timeout=max(120, quantity * 120))
    except FutureTimeoutError:
        delivery_future.cancel()
        result = {'ok': False, 'uncertain': True, 'sent': 0, 'reason': 'Превышено время ожидания операции Telegram.', 'accounts': []}
        logger.error('Таймаут выдачи заказа #%s. Результат помечен как неопределённый.', order_id)
    except Exception as exc:
        result = {'ok': False, 'sent': 0, 'reason': _short_error(exc), 'accounts': []}
        logger.exception('Фоновая отправка заказа #%s завершилась исключением.', order_id)
    _update_order(order_id, sent_qty=int(result.get('sent', 0)), delivery_position=int(result.get('sent', 0)))
    sent = int(result.get('sent', 0))
    if result.get('ok') and sent == quantity:
        _update_order(order_id, status='sent', sent_qty=sent, sent_at=int(time.time()), account_ids=result.get('accounts', []))
        _send_funpay(cardinal, record['chat_id'], _template('sent', gift_title=gift_title, qty=quantity, username=username, order_id=order_id, order_url=f'https://funpay.com/orders/{order_id}/'))
        _order_log('info', order_id, 'заказ выполнен', подарок=gift_title, количество=quantity, ник=f'@{username}', аккаунты=','.join((str(value) for value in result.get('accounts', []))) or 'нет')
        _activate_next_order(cardinal, record['chat_id'])
        return
    reason = str(result.get('reason') or 'неизвестная ошибка')
    _order_log('error', order_id, 'выдача завершилась ошибкой', отправлено=sent, всего=quantity, причина=reason)
    if result.get('uncertain'):
        _update_order(order_id, status='uncertain', sent_qty=sent, failure_reason=reason, account_ids=result.get('accounts', []))
        _send_funpay(cardinal, record['chat_id'], _template('uncertain'))
        _notify_owner_order_problem(cardinal, order_id, 'Неопределённый результат платежа. Проверьте Telegram вручную.')
        _activate_next_order(cardinal, record['chat_id'])
        return
    if sent > 0:
        _update_order(order_id, status='partial', sent_qty=sent, failure_reason=reason, account_ids=result.get('accounts', []))
        _send_funpay(cardinal, record['chat_id'], _template('partial', sent_qty=sent, qty=quantity))
        _notify_owner_order_problem(cardinal, order_id, f'Частичная выдача: {sent}/{quantity}. {reason}')
        _activate_next_order(cardinal, record['chat_id'])
        return
    _update_order(order_id, status='failed', sent_qty=0, failure_reason=reason)
    _send_funpay(cardinal, record['chat_id'], _template('failed', reason=reason))
    if 'FloodWait' in reason or 'огранич' in reason or 'PeerFlood' in reason:
        _maybe_deactivate_on_limits(cardinal, reason)
    if _cfg().get('auto_refund'):
        _refund_order(cardinal, record, reason)
    else:
        _notify_owner_order_problem(cardinal, order_id, reason)
    _activate_next_order(cardinal, record['chat_id'])

def _notify_owner_order_problem(cardinal: Any, order_id: str, reason: str) -> None:
    settings = _cfg()
    if not settings.get('notify_order_issues', True):
        return
    owner = settings.get('owner_chat_id')
    if not owner or not getattr(cardinal, 'telegram', None):
        return
    with suppress(Exception):
        cardinal.telegram.bot.send_message(owner, f'⚠️ <b>Проблема с заказом #{_h(order_id)}</b>\n\n{_h(reason)}', parse_mode='HTML')

def _notify_owner_error(cardinal: Any, key: str, reason: str, cooldown: int=3600) -> None:
    settings = _cfg()
    owner = settings.get('owner_chat_id')
    if not owner or not settings.get('notify_errors', True) or (not getattr(cardinal, 'telegram', None)):
        return
    now = time.time()
    if now - _NOTIFICATION_TS.get(key, 0) < cooldown:
        return
    _NOTIFICATION_TS[key] = now
    with suppress(Exception):
        cardinal.telegram.bot.send_message(owner, f'⚠️ <b>Ошибка FTG-Plugin</b>\n\n{_h(reason)}', parse_mode='HTML')

def _accept_username(cardinal: Any, record: Dict[str, Any], username: str, source: str='manual') -> None:
    order_id = str(record.get('order_id') or '').lstrip('#')
    username = username.lstrip('@').strip()
    _order_log('info', order_id, 'проверяю ник в Telegram', ник=f'@{username}', источник=source)
    try:
        resolved = _BRIDGE.call(_TG.resolve_username(username), timeout=45)
    except Exception as exc:
        resolved = {'ok': False, 'status': 'error', 'reason': _short_error(exc), 'detail': _exc_details(exc)}
    if isinstance(resolved, tuple):
        ok_flag, reason_text = resolved
        resolved = {'ok': bool(ok_flag), 'status': 'ok' if ok_flag else 'error', 'reason': str(reason_text), 'detail': str(reason_text)}
    current = _order_record(order_id) or dict(record)
    target_chat_id = current.get('chat_id') or record.get('chat_id')
    if not resolved.get('ok'):
        status = str(resolved.get('status') or 'error')
        reason = str(resolved.get('reason') or 'Не удалось проверить ник в Telegram.')
        detail = str(resolved.get('detail') or '')
        if status == 'not_found':
            _update_order(order_id, username=None, suggested_username=None, username_source='manual', status='await_username', turn_started_at=int(time.time()))
            _order_log('warning', order_id, 'ник не найден', ник=f'@{username}', статус=status, причина=reason, детали=detail)
            _send_funpay(cardinal, target_chat_id, f'❌ {reason} Проверьте ник и отправьте его ещё раз.')
            return
        _update_order(order_id, username=None, suggested_username=username, username_source='manual', status='await_username', turn_started_at=int(time.time()), last_resolve_error=reason)
        _order_log('error', order_id, 'техническая ошибка проверки ника в Telegram', ник=f'@{username}', статус=status, причина=reason, детали=detail)
        _notify_owner_order_problem(cardinal, order_id, f'Не удалось проверить ник @{username} в Telegram ({status}): {reason}\n\nДиагностика: {detail or reason}')
        if status == 'flood':
            _send_funpay(cardinal, target_chat_id, f'⚠️ Временное ограничение Telegram на стороне продавца при проверке ника @{username}. Продавец уведомлён — попробуйте отправить ник позже или ожидайте ответа продавца.')
            _maybe_deactivate_on_limits(cardinal, reason)
        else:
            _send_funpay(cardinal, target_chat_id, f'⚠️ Не удалось проверить ник @{username} из-за временной ошибки Telegram на стороне продавца. Продавец уведомлён — попробуйте отправить ник позже или ожидайте ответа продавца.')
        return
    updated = _update_order(order_id, username=username, suggested_username=None, username_source=source, status='await_confirm', turn_started_at=int(time.time()), last_resolve_error='')
    _order_log(
        'info',
        order_id,
        'ник подтверждён Telegram',
        ник=f'@{username}',
        источник=source,
        метод=resolved.get('method'),
        сессия=resolved.get('session'),
        peer_id=resolved.get('peer_id'),
    )
    _continue_after_username(cardinal, updated)

def new_order_handler(cardinal: Any, event: Any) -> None:
    if not _cfg().get('plugin_enabled', True):
        return
    claimed_order_id: Optional[str] = None
    try:
        shortcut = _order_field(event, 'order') or event
        order = _full_order(cardinal, shortcut)
        order_id = str(_order_field(order, 'id') or _order_field(shortcut, 'id') or '').lstrip('#')
        if not order_id:
            logger.warning('Событие оплаченного заказа пропущено: FunPay не передал order ID.')
            return
        with _ORDERS_LOCK:
            existing = dict(_ORDERS.get(order_id) or {})
            if existing:
                logger.debug('Повторное событие заказа #%s пропущено, статус=%s', order_id, existing.get('status'))
                return
            if order_id in _PROCESSING_ORDERS:
                logger.debug('Заказ #%s уже обрабатывается другим событием.', order_id)
                return
            _PROCESSING_ORDERS.add(order_id)
            claimed_order_id = order_id
        category_id = _subcategory_id(order)
        if not _order_is_paid(order):
            logger.info('Заказ #%s пропущен: статус ещё не PAID.', order_id)
            return
        mapping = _resolve_order_mapping(order, event, cardinal)
        if not mapping:
            logger.warning('Заказ #%s пропущен: LOT ID не найден. Подкатегория: %s. Кандидаты события: %s. Настроенные LOT ID: %s.', order_id, category_id, _lot_id_candidates(event), [int(item.get('lot_id', 0)) for item in _cfg().get('mappings', [])])
            return
        mode = str(mapping.get('mode') or 'single')
        entries = _mapping_entries(mapping, 'options' if mode == 'choice' else 'items')
        if mode in {'choice', 'combo'} and len(entries) < 2 or (mode == 'single' and (not entries)):
            logger.error('Заказ #%s не обработан: у LOT %s не настроен состав выдачи.', order_id, mapping.get('lot_id'))
            return
        amount = _order_quantity(order)
        delivery_items = [] if mode == 'choice' else _scaled_delivery_items(entries, amount)
        quantity = sum((int(item['quantity']) for item in delivery_items))
        maximum_for_choice = max((int(item['quantity']) for item in entries), default=1) * amount
        limit_quantity = maximum_for_choice if mode == 'choice' else quantity
        maximum = max(1, int(_cfg().get('max_gifts_per_order', 50)))
        event_chat_id = _event_chat_id(event)
        shortcut_chat_id = _order_field(shortcut, 'chat_id')
        full_chat_id = _order_field(order, 'chat_id')
        chat_id = event_chat_id or shortcut_chat_id or full_chat_id
        if limit_quantity > maximum:
            record = _update_order(order_id, status='failed', chat_id=chat_id, lot_id=int(mapping['lot_id']), qty=limit_quantity, sent_qty=0, created_at=int(time.time()), failure_reason=f'Количество {limit_quantity} превышает лимит {maximum}.')
            _send_funpay(cardinal, chat_id, _template('failed', reason=f'количество превышает лимит {maximum}'))
            if _cfg().get('auto_refund'):
                _refund_order(cardinal, record, 'Превышен лимит количества')
            return
        own_username = _order_field(cardinal.account, 'username')
        order_username = _username_from_order(order, own_username) or _username_from_order(shortcut, own_username)
        use_order_username = bool(_cfg().get('username_from_order', True))
        username = order_username if use_order_username else None
        suggested_username = order_username if order_username and (not use_order_username) else None
        username_source = 'order_auto' if username else 'order_suggested' if suggested_username else 'manual'
        previous_pending = _queue_blocking_order(chat_id)
        anonymous_mode = _anonymous_mode()
        anonymous = True if anonymous_mode == ANONYMOUS_MODE_ON else False if anonymous_mode == ANONYMOUS_MODE_OFF else None
        signature_mode = _signature_mode()
        signature = _signature_text() if signature_mode == SIGNATURE_MODE_OWNER else ''
        signature_decided = signature_mode != SIGNATURE_MODE_BUYER
        mapping_title = _mapping_title(mapping)
        created_at = int(time.time())
        record = _update_order(order_id, status='queued', chat_id=chat_id, buyer_id=_order_buyer_id(order, shortcut), buyer_username=_order_buyer_username(order, shortcut), category_id=category_id, lot_id=int(mapping['lot_id']), lot_title=mapping.get('lot_title') or f"LOT {mapping['lot_id']}", mapping_mode=mode, choice_options=entries if mode == 'choice' else [], delivery_items=delivery_items, gift_id=int(entries[0]['gift_id']) if mode != 'choice' and len(entries) == 1 else None, gift_title=mapping_title, qty=quantity if mode != 'choice' else maximum_for_choice, unit_amount=amount, source='lot_id', username=username, suggested_username=suggested_username, username_source=username_source, anonymous_mode=anonymous_mode, anonymous=anonymous, signature_mode=signature_mode, signature=signature, signature_decided=signature_decided, sent_qty=0, created_at=created_at, queue_priority_at=time.time_ns())
        _order_log('info', order_id, 'заказ принят', LOT_ID=mapping.get('lot_id'), режим=mode, подарок=mapping_title, количество=limit_quantity, chat=chat_id, event_chat=event_chat_id, full_chat=full_chat_id, покупатель=record.get('buyer_username') or record.get('buyer_id'), ник_из_заказа=f'@{order_username}' if order_username else 'не найден', действие_с_ником=username_source, анонимность=_anonymous_mode_label(anonymous_mode), подпись=_signature_mode_label(signature_mode))
        if previous_pending and str(previous_pending.get('order_id')) != order_id:
            position = _queue_position(record)
            _order_log(
                'info',
                order_id,
                'поставлен в очередь',
                позиция=position,
                блокирует=f"#{previous_pending.get('order_id')}",
                статус_блокирующего=previous_pending.get('status'),
                режим=_queue_mode_label(),
            )
            _send_funpay(cardinal, chat_id, f'🕒 Заказ #{order_id} поставлен в очередь. Позиция: {position}. Режим: {_queue_mode_label()}.')
        else:
            _activate_next_order(cardinal, chat_id)
    except Exception:
        logger.exception('Ошибка обработки нового заказа.')
    finally:
        if claimed_order_id:
            with _ORDERS_LOCK:
                _PROCESSING_ORDERS.discard(claimed_order_id)

def new_message_handler(cardinal: Any, event: Any) -> None:
    if not _cfg().get('plugin_enabled', True):
        return
    try:
        chat_id, author, text, _ = _message_data(event)
        author_name = _event_author_name(event)
        if chat_id is None or not text:
            return
        paid_order_id = _paid_order_id_from_message(text)
        if paid_order_id:
            _order_log('info', paid_order_id, 'получено системное сообщение об оплате', chat=chat_id)
            _schedule_job(f'paid-order:{paid_order_id}', _load_paid_order_from_message, cardinal, paid_order_id, chat_id, text)
            return
        if _is_own_or_auto_message(cardinal, event, author):
            return
        if str(author_name).lower() == 'funpay' or str(author).lower() == 'funpay':
            return
        record = _interactive_order_for_chat(chat_id, author, author_name)
        if not record:
            candidate = _username_from_text(text)
            if candidate or text.strip().lower() in {'+', '++', 'да', 'yes', 'ok', 'ок'}:
                logger.warning('FTG | Сообщение покупателя не связано с активным заказом | chat=%s | author=%s | текст=%s', chat_id, _identity_id(author) or author_name or 'неизвестен', f'@{candidate}' if candidate else text.strip()[:20])
            return
        normalized = text.strip().lower()
        _order_log('info', record['order_id'], 'получено сообщение покупателя', chat=chat_id, покупатель=_identity_id(author) or author_name, статус=record.get('status'))
        if record.get('status') == 'await_choice':
            match = re.fullmatch('(?:вариант\\s*)?(\\d{1,2})', normalized)
            if not match:
                _send_funpay(cardinal, chat_id, '❌ Сначала отправьте номер нужного варианта подарка.')
                return
            _apply_order_choice(cardinal, record, int(match.group(1)))
            return
        if record.get('status') == 'await_signature_choice':
            use_signature = _parse_signature_choice(normalized)
            if use_signature is None:
                _send_funpay(cardinal, chat_id, '❌ Выберите подпись: 1 - добавить подпись, 2 - без подписи.')
                return
            _apply_signature_choice(cardinal, record, use_signature)
            return
        if record.get('status') == 'await_signature_text':
            signature = _normalize_signature(text)
            if not signature:
                _send_funpay(cardinal, chat_id, '❌ Подпись не может быть пустой. Напишите текст подписи одним сообщением.')
                return
            if _gift_message_length(signature) > SIGNATURE_MESSAGE_MAX:
                _send_funpay(cardinal, chat_id, f'❌ Подпись слишком длинная. Максимум {SIGNATURE_MESSAGE_MAX} символов. Напишите короче.')
                return
            updated = _update_order(record['order_id'], signature=signature, signature_decided=True, status='queued', turn_started_at=int(time.time()))
            _send_funpay(cardinal, chat_id, f'✅ Подпись сохранена: «{signature}».')
            _order_log('info', record['order_id'], 'подпись покупателя сохранена', длина=_gift_message_length(signature))
            _continue_username_flow(cardinal, updated)
            return
        if record.get('status') == 'await_anonymous':
            anonymous = _parse_anonymous_choice(normalized)
            if anonymous is None:
                _send_funpay(cardinal, chat_id, '❌ Выберите способ отправки: 1 - анонимно, 2 - не анонимно.')
                return
            _apply_anonymous_choice(cardinal, record, anonymous)
            return
        if normalized in {'+', '++', 'да', 'yes', 'ok', 'ок'}:
            if record.get('status') != 'await_confirm' or not record.get('username'):
                _send_funpay(cardinal, chat_id, 'Сначала пришлите Telegram-ник получателя в формате @username.')
                return
            _order_log('info', record['order_id'], '+ получен, запускаю выдачу', ник=f"@{record['username']}")
            _schedule_job(f"send:{record['order_id']}", _deliver_order, cardinal, str(record['order_id']))
            return
        username = _username_from_text(text)
        if username:
            _order_log('info', record['order_id'], 'получен ник покупателя', ник=f'@{username}', chat=chat_id)
            _schedule_job(f"username:{record['order_id']}", _accept_username, cardinal, record, username, 'manual')
            return
        if record.get('status') == 'await_username':
            _send_funpay(cardinal, chat_id, '❌ Нужен ник в формате @username, например @durov.')
    except Exception:
        logger.exception('Ошибка обработки сообщения FunPay.')

def order_status_changed_handler(cardinal: Any, event: Any) -> None:
    try:
        order = _order_field(event, 'order') or event
        order_id = str(_order_field(order, 'id') or '').lstrip('#')
        if not order_id:
            return
        record = _order_record(order_id)
        if not record:
            return
        status = str(getattr(_order_field(order, 'status'), 'name', _order_field(order, 'status'))).upper()
        if status.endswith('CLOSED') or status == '1':
            updates: Dict[str, Any] = {'funpay_status': 'closed', 'closed_at': int(time.time())}
            if record.get('status') == 'sent':
                updates['status'] = 'closed'
            _update_order(order_id, **updates)
            if record.get('chat_id') and record.get('status') == 'sent':
                _send_funpay(cardinal, record['chat_id'], _template('closed', order_id=order_id))
        elif status.endswith('REFUNDED') or status == '2':
            _update_order(order_id, status='refunded', funpay_status='refunded', refunded_at=int(time.time()))
    except Exception:
        logger.exception('Ошибка обработки нового статуса заказа.')

def _recover_orders_after_start(cardinal: Any) -> None:
    affected_chats: set[str] = set()
    uncertain_ids: List[str] = []
    with _ORDERS_LOCK:
        records = [dict(item) for item in _ORDERS.values()]
    for record in records:
        if record.get('status') == 'sending':
            _update_order(record['order_id'], status='uncertain', failure_reason='Cardinal был остановлен во время отправки. Автоматический повтор запрещён.')
            uncertain_ids.append(str(record['order_id']))
            affected_chats.add(str(record.get('chat_id')))
    if uncertain_ids:
        owner = _cfg().get('owner_chat_id')
        if owner:
            with suppress(Exception):
                cardinal.telegram.bot.send_message(owner, '⚠️ После перезапуска найдены незавершённые отправки: ' + ', '.join((f'#{item}' for item in uncertain_ids)) + '. Они не повторены. Проверьте Telegram вручную.')
    chat_ids = {str(record.get('chat_id')) for record in records if record.get('chat_id') is not None}
    for chat_id in chat_ids | affected_chats:
        active = _pending_order_for_chat(chat_id)
        if active and active.get('status') != 'queued':
            continue
        _activate_next_order(cardinal, chat_id)
CB_HOME = 'ftg:home'
CB_SETTINGS = 'ftg:settings'
CB_PLUGIN_SETTINGS = 'ftg:plugin-settings'
CB_INFO = 'ftg:info'
CB_UPDATE = 'ftg:update'
CB_UPDATE_ONLINE = 'ftg:update:online'
CB_UPDATE_LOCAL = 'ftg:update:local'
CB_DELETE_ASK = 'ftg:delete:ask'
CB_DELETE_YES = 'ftg:delete:yes'
CB_DELETE_NO = 'ftg:delete:no'
CB_ORDER_SETTINGS = 'ftg:order-settings'
CB_ORDER_CHECK = 'ftg:order-check'
CB_SIGNATURE_SETTINGS = 'ftg:signature:settings'
CB_SIGNATURE_MODE_PREFIX = 'ftg:signature:mode:'
CB_QUEUE_MODE = 'ftg:queue-mode'
CB_TELEGRAM_SETTINGS = 'ftg:telegram-settings'
CB_FLOOD_SETTINGS = 'ftg:flood-settings'
CB_NOTIFICATIONS = 'ftg:notifications'
CB_PAYMENT = 'ftg:payment'
CB_BALANCE_REFRESH = 'ftg:balance:refresh'
CB_ACCOUNT_MOVE_PREFIX = 'ftg:account:move:'
CB_STATUS = 'ftg:status'
CB_ACCOUNTS = 'ftg:accounts'
CB_ACCOUNT_ADD = 'ftg:account:add'
CB_ACCOUNT_API_READY = 'ftg:account:api:ready'
CB_ACCOUNT_API_CUSTOM = 'ftg:account:api:custom'
CB_ACCOUNT_RESTART = 'ftg:account:restart'
CB_ACCOUNT_PROXY_YES = 'ftg:proxy:yes'
CB_ACCOUNT_PROXY_NO = 'ftg:proxy:no'
CB_ACCOUNT_PROXY_PREFIX = 'ftg:proxy:type:'
CB_AUTH_CODE_BUTTONS = 'ftg:auth:code:buttons'
CB_AUTH_CODE_TERMINAL = 'ftg:auth:code:terminal'
CB_AUTH_CODE_DIGIT_PREFIX = 'ftg:auth:code:digit:'
CB_AUTH_CODE_BACKSPACE = 'ftg:auth:code:backspace'
CB_AUTH_CODE_SUBMIT = 'ftg:auth:code:submit'
CB_ACCOUNT_DELETE_PREFIX = 'ftg:account:del:'
CB_ACCOUNT_DELETE_YES_PREFIX = 'ftg:account:delyes:'
CB_CATALOG = 'ftg:catalog'
CB_CATALOG_PAGE = 'ftg:catalog:p:'
CB_CATALOG_REFRESH = 'ftg:catalog:refresh'
CB_GIFT_PREFIX = 'ftg:gift:'
CB_GIFT_RENAME_PREFIX = 'ftg:gift:rename:'
CB_LOTS = 'ftg:lots'
CB_LOT_AUTO = 'ftg:lot:auto'
CB_LOT_MANUAL = 'ftg:lot:manual'
CB_LOT_ON = 'ftg:lot:on'
CB_LOT_OFF = 'ftg:lot:off'
CB_LOTS_PAGE_PREFIX = 'ftg:lots:p:'
CB_LOT_PICK_PREFIX = 'ftg:lot:pick:'
CB_LOT_MODE_PREFIX = 'ftg:lot:mode:'
CB_LOT_GIFT_PREFIX = 'ftg:lot:gift:'
CB_LOT_GIFT_PAGE_PREFIX = 'ftg:lot:gp:'
CB_LOT_QTY_PREFIX = 'ftg:lot:qty:'
CB_LOT_QTY_CUSTOM = 'ftg:lot:qty:custom'
CB_LOT_WIZARD_ADD = 'ftg:lot:wizard:add'
CB_LOT_WIZARD_SAVE = 'ftg:lot:wizard:save'
CB_LOT_TOGGLE_PREFIX = 'ftg:lot:toggle:'
CB_LOT_DELETE_PREFIX = 'ftg:lot:del:'
CB_ORDERS = 'ftg:orders'
CB_SAFETY = 'ftg:safety'
CB_MESSAGES = 'ftg:messages'
CB_MESSAGE_EDIT_PREFIX = 'ftg:msg:edit:'
CB_TOGGLE_PREFIX = 'ftg:toggle:'
CB_ANONYMOUS_MODE = 'ftg:anonymous:mode'
CB_SET_PREFIX = 'ftg:set:'
CB_MAINTENANCE = 'ftg:maintenance'
CB_LOGS = 'ftg:logs'
CB_CONFIG_MENU = 'ftg:config:menu'
CB_CONFIG_IMPORT = 'ftg:config:import'
CB_CONFIG_EXPORT = 'ftg:config:export'
CB_CONFIG_CHECK = 'ftg:config:check'
CB_CONFIG_DELETE_ASK = 'ftg:config:delete:ask'
CB_CONFIG_DELETE_YES = 'ftg:config:delete:yes'
CB_CONFIG_DELETE_NO = 'ftg:config:delete:no'
CB_SESSIONS_CHECK = 'ftg:sessions:check'
CB_CANCEL = 'ftg:cancel'
CB_PLUGINS_LIST_OPEN = f"{getattr(CBT, 'PLUGINS_LIST', '44')}:0"
READY_API_ID = 2040
READY_API_HASH = 'b18441a1ff607e10a989891a5462e627'

def _home_text() -> str:
    return f'🧩 <b>Плагин:</b> FTG Plugin\n📦 <b>Версия:</b> <code>{VERSION}</code>\n👤 <b>Автор:</b> <a href="{CREATOR_URL}">{CREDITS}</a>\n\nВыберите раздел ниже.'

def _home_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('⚙️ Настройки', callback_data=CB_SETTINGS), B('ℹ️ Информация', callback_data=CB_INFO))
    keyboard.row(B('⬆️ Обновить плагин', callback_data=CB_UPDATE), B('🗑 Удалить', callback_data=CB_DELETE_ASK))
    keyboard.row(B('🔙 К списку плагинов', callback_data=CB_PLUGINS_LIST_OPEN))
    return keyboard

def _lots_state_summary(settings: Dict[str, Any]) -> str:
    mappings = settings.get('mappings', [])
    if not mappings:
        return '🔴 Не настроены'
    active = sum((1 for item in mappings if item.get('active', True)))
    if active == 0:
        return '🔴 Выключены'
    if active == len(mappings):
        return '🟢 Включены'
    return '🟡 Частично'

def _settings_text() -> str:
    settings = _cfg()
    accounts = settings.get('accounts', [])
    mappings = settings.get('mappings', [])
    snapshots = {str(item.get('id')): item for item in _TG.snapshot()}
    balance_lines: List[str] = []
    for account in accounts:
        runtime = snapshots.get(str(account.get('id')), {})
        balance = runtime.get('balance')
        label = str(account.get('display') or account.get('session_name'))
        balance_text = f'{balance}⭐️' if isinstance(balance, int) else 'не загружен'
        balance_lines.append(f'• {_h(label)}: <code>{balance_text}</code>')
    if not balance_lines:
        balance_lines.append('• Баланс Stars: <code>аккаунты не добавлены</code>')
    return f"<b>⚙️ Панель настроек</b>\n\n• Плагин: <b>{_bool_label(settings.get('plugin_enabled'))}</b>\n• Лоты: <b>{_lots_state_summary(settings)}</b> - <code>{len(mappings)}</code> шт.\n• Аккаунты: <b>{('подключены ✅' if accounts else 'не добавлены ❌')}</b> - <code>{len(accounts)}/5</code>\n" + '\n'.join(balance_lines) + '\n\nВыберите раздел:'

def _settings_keyboard() -> K:
    lot_count = len(_cfg().get('mappings', []))
    keyboard = K()
    keyboard.row(B('📱 Telegram-аккаунты', callback_data=CB_ACCOUNTS))
    keyboard.row(B('⚙️ Настройки плагина', callback_data=CB_PLUGIN_SETTINGS))
    keyboard.row(B(f'🎁 Настройка лотов · {lot_count}', callback_data=CB_LOTS))
    keyboard.row(B('📊 Статистика', callback_data=CB_ORDERS))
    keyboard.row(B('◀️ Назад', callback_data=CB_HOME))
    return keyboard

def _plugin_settings_text() -> str:
    settings = _cfg()
    notifications_enabled = any((settings.get(key) for key in ('notify_lots_disabled', 'notify_errors', 'notify_order_issues', 'notify_new_gifts')))
    return f"<b>⚙️ Настройки плагина</b>\n\n• Состояние: <b>{_bool_label(settings.get('plugin_enabled'))}</b>\n• Очередь заказов: <b>{_h(_queue_mode_label())}</b>\n• Автосмена аккаунтов: <b>{_bool_label(settings.get('auto_switch'))}</b>\n• Уведомления: <b>{_bool_label(notifications_enabled)}</b>\n\nВыберите категорию:"

def _plugin_settings_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('🧩 Состояние плагина', callback_data=CB_STATUS))
    keyboard.row(B('📦 Заказы', callback_data=CB_ORDER_SETTINGS))
    keyboard.row(B('📱 Настройки Telegram', callback_data=CB_TELEGRAM_SETTINGS))
    keyboard.row(B('⏳ Настройки FloodWait', callback_data=CB_FLOOD_SETTINGS))
    keyboard.row(B('🔔 Уведомления', callback_data=CB_NOTIFICATIONS))
    keyboard.row(B('💳 Оплата и баланс', callback_data=CB_PAYMENT))
    keyboard.row(B('🎁 Каталог и обновление', callback_data=CB_CATALOG))
    keyboard.row(B('🧰 Обслуживание', callback_data=CB_MAINTENANCE))
    keyboard.row(B('◀️ Назад', callback_data=CB_SETTINGS))
    return keyboard

def _order_settings_text() -> str:
    settings = _cfg()
    return f"<b>📦 Настройки заказов</b>\n\n• Очередь: <b>{_h(_queue_mode_label())}</b>\n• Подпись к подарку: <b>{_h(_signature_mode_label(_signature_mode(settings)))}</b>\n• Автовозврат при нулевой выдаче: <b>{_bool_label(settings.get('auto_refund'))}</b>\n• Автодеактивация лотов: <b>{_bool_label(settings.get('auto_deactivate_on_flood'))}</b>\n• Брать ник из заказа: <b>{_bool_label(settings.get('username_from_order'))}</b>\n• Отправка без +: <b>{_bool_label(not settings.get('require_plus'))}</b>\n\nПри режиме «Выбор покупателя» вопрос о подписи задаётся до обработки @username."

def _order_settings_keyboard() -> K:
    settings = _cfg()
    keyboard = K()
    keyboard.row(B(f'🧾 Очередь: {_queue_mode_label()}', callback_data=CB_QUEUE_MODE))
    keyboard.row(B(f'✍️ Подпись: {_signature_mode_label(_signature_mode(settings))}', callback_data=CB_SIGNATURE_SETTINGS))
    keyboard.row(B(f"↩️ Автовозврат: {('ВКЛ' if settings.get('auto_refund') else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + 'auto_refund'))
    keyboard.row(B(f"🔌 Автодеактивация: {('ВКЛ' if settings.get('auto_deactivate_on_flood') else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + 'auto_deactivate_on_flood'))
    keyboard.row(B(f"👤 Ник из заказа: {('ВКЛ' if settings.get('username_from_order') else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + 'username_from_order'))
    keyboard.row(B(f"➕ Отправка без +: {('ВКЛ' if not settings.get('require_plus') else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + 'send_without_plus'))
    keyboard.row(B('🔍 Проверить заказы', callback_data=CB_ORDER_CHECK))
    keyboard.row(B('💬 Сообщения покупателю', callback_data=CB_MESSAGES))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _signature_settings_text() -> str:
    settings = _cfg()
    mode = _signature_mode(settings)
    owner_text = _signature_text(settings)
    preview = _h(owner_text) if owner_text else 'не задана'
    return f'<b>✍️ Подпись к подарку</b>\n\nТекущий режим: <b>{_h(_signature_mode_label(mode))}</b>\nМоя подпись: <code>{preview}</code>\n\n• Без подписи — подарок отправляется без текста.\n• Моя подпись — один заданный вами текст для всех заказов.\n• Выбор покупателя — покупатель сам решает, нужна ли подпись, и вводит её перед @username.\n\nМаксимум: {SIGNATURE_MESSAGE_MAX} символов.'

def _signature_settings_keyboard() -> K:
    mode = _signature_mode()
    keyboard = K()
    keyboard.row(B(('✅ ' if mode == SIGNATURE_MODE_OFF else '') + '🚫 Без подписи', callback_data=CB_SIGNATURE_MODE_PREFIX + SIGNATURE_MODE_OFF))
    keyboard.row(B(('✅ ' if mode == SIGNATURE_MODE_OWNER else '') + '✍️ Моя подпись', callback_data=CB_SIGNATURE_MODE_PREFIX + SIGNATURE_MODE_OWNER))
    keyboard.row(B(('✅ ' if mode == SIGNATURE_MODE_BUYER else '') + '🛒 Выбор покупателя', callback_data=CB_SIGNATURE_MODE_PREFIX + SIGNATURE_MODE_BUYER))
    keyboard.row(B('◀️ Назад', callback_data=CB_ORDER_SETTINGS))
    return keyboard

def _telegram_settings_text() -> str:
    settings = _cfg()
    return f"<b>📱 Настройки Telegram</b>\n\n• Аккаунты: <b>{len(settings.get('accounts', []))}/5</b>\n• Автосмена аккаунтов: <b>{_bool_label(settings.get('auto_switch'))}</b>\n• Проверка баланса на весь заказ: <b>🟢 Обязательная</b>"

def _telegram_settings_keyboard() -> K:
    settings = _cfg()
    keyboard = K()
    keyboard.row(B(f"🔁 Автосмена: {('ВКЛ' if settings.get('auto_switch') else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + 'auto_switch'))
    keyboard.row(B('💰 Проверка баланса: ОБЯЗАТЕЛЬНА', callback_data=CB_TOGGLE_PREFIX + 'precheck_balance'))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _notifications_text() -> str:
    settings = _cfg()
    return f"<b>🔔 Уведомления</b>\n\n• Выключение лотов: <b>{_bool_label(settings.get('notify_lots_disabled'))}</b>\n• Ошибки плагина: <b>{_bool_label(settings.get('notify_errors'))}</b>\n• Проблемы с заказами: <b>{_bool_label(settings.get('notify_order_issues'))}</b>\n• Новые подарки Telegram: <b>{_bool_label(settings.get('notify_new_gifts'))}</b>"

def _notifications_keyboard() -> K:
    settings = _cfg()
    labels = {'notify_lots_disabled': '🔌 Выключение лотов', 'notify_errors': '⚠️ Ошибки', 'notify_order_issues': '📦 Проблемы заказов', 'notify_new_gifts': '🎁 Новые подарки'}
    keyboard = K()
    for key, label in labels.items():
        keyboard.row(B(f"{label}: {('ВКЛ' if settings.get(key) else 'ВЫКЛ')}", callback_data=CB_TOGGLE_PREFIX + key))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _status_text() -> str:
    settings = _cfg()
    snapshots = {str(item.get('id')): item for item in _TG.snapshot()}
    account_lines: List[str] = []
    for number, account in enumerate(settings.get('accounts', []), start=1):
        runtime = snapshots.get(str(account.get('id')), {})
        if runtime.get('alive') and runtime.get('cooldown', 0) <= 0:
            notes: List[str] = []
            if runtime.get('resolve_cooldown', 0) > 0:
                notes.append(f"ResolveFW {_format_duration(runtime['resolve_cooldown'])}")
            if runtime.get('search_cooldown', 0) > 0:
                notes.append(f"SearchFW {_format_duration(runtime['search_cooldown'])}")
            state = '🟢 онлайн' + (f" ({', '.join(notes)})" if notes else '')
        elif runtime.get('alive'):
            state = f"🟡 пауза {_format_duration(runtime.get('cooldown', 0))}"
        elif runtime:
            state = f"🔴 {_h(runtime.get('last_error') or 'не запущен')}"
        else:
            state = '🔴 не запущен'
        balance = runtime.get('balance')
        balance_text = f'{balance}⭐️' if isinstance(balance, int) else 'не загружен'
        account_lines.append(f"{number}. {_h(account.get('display') or account.get('session_name'))}: {state}, баланс {balance_text}")
    if not account_lines:
        account_lines = ['Аккаунты не подключены.']
    dependency = '✅ Pyrofork доступен' if PYROFORK_AVAILABLE else f'❌ {_h(PYROFORK_ERROR)}'
    return f"<b>🧩 Статус плагина</b>\n\nПлагин: <b>{_bool_label(settings.get('plugin_enabled'))}</b>\nБиблиотека: <b>{dependency}</b>\nРотация: <b>{_bool_label(settings.get('auto_switch'))}</b>\n\n<b>Telegram-аккаунты</b>\n" + '\n'.join(account_lines)

def _status_keyboard() -> K:
    settings = _cfg()
    keyboard = K()
    keyboard.row(B('⏯ ' + ('Выключить' if settings.get('plugin_enabled') else 'Включить'), callback_data=CB_TOGGLE_PREFIX + 'plugin_enabled'), B('🔄 Обновить', callback_data=CB_STATUS))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _accounts_text() -> str:
    settings = _cfg()
    snapshots = {str(item.get('id')): item for item in _TG.snapshot()}
    lines = ['<b>📱 Telegram-аккаунты</b>', '', 'Поддерживается до 5 пользовательских аккаунтов.', '']
    for number, account in enumerate(settings.get('accounts', []), start=1):
        runtime = snapshots.get(str(account.get('id')), {})
        if runtime.get('alive'):
            if runtime.get('cooldown'):
                state = f"🟡 FloodWait {_format_duration(runtime['cooldown'])}"
            else:
                notes: List[str] = []
                if runtime.get('resolve_cooldown', 0) > 0:
                    notes.append(f"поиск ников: {_format_duration(runtime['resolve_cooldown'])}, отправка доступна")
                if runtime.get('search_cooldown', 0) > 0:
                    notes.append(f"SearchFW: {_format_duration(runtime['search_cooldown'])}")
                state = '🟢 онлайн' + (f" ({'; '.join(notes)})" if notes else '')
        else:
            state = '🔴 офлайн'
        proxy = account.get('proxy') or {}
        proxy_text = str(proxy.get('scheme', 'нет')).upper() if proxy else 'нет'
        lines.append(f"{number}. <b>{_h(account.get('display') or account.get('session_name'))}</b>\n   Сессия: <code>{_h(account.get('session_name'))}</code>, прокси: <code>{_h(proxy_text)}</code>, {state}")
    if not settings.get('accounts'):
        lines.append('Пока нет подключённых аккаунтов.')
    return '\n'.join(lines)

def _accounts_keyboard() -> K:
    settings = _cfg()
    keyboard = K()
    if len(settings.get('accounts', [])) < 5:
        keyboard.row(B('➕ Подключить аккаунт', callback_data=CB_ACCOUNT_ADD))
    for account in settings.get('accounts', []):
        label = str(account.get('display') or account.get('session_name'))[:28]
        keyboard.row(B(f'🗑 {label}', callback_data=CB_ACCOUNT_DELETE_PREFIX + str(account.get('id'))))
    keyboard.row(B('🔄 Перезапустить сессии', callback_data=CB_ACCOUNT_RESTART))
    keyboard.row(B('◀️ Назад', callback_data=CB_SETTINGS))
    return keyboard

def _payment_text() -> str:
    settings = _cfg()
    snapshots = {str(item.get('id')): item for item in _TG.snapshot()}
    lines = ['<b>💳 Оплата и баланс</b>', '']
    total = 0
    known = 0
    for number, account in enumerate(settings.get('accounts', []), start=1):
        runtime = snapshots.get(str(account.get('id')), {})
        balance = runtime.get('balance')
        if isinstance(balance, int):
            total += balance
            known += 1
        lines.append(f"{number}. <b>{_h(account.get('display') or account.get('session_name'))}</b>: баланс <code>{(balance if isinstance(balance, int) else 'не загружен')}{('⭐️' if isinstance(balance, int) else '')}</code>")
    if not settings.get('accounts'):
        lines.append('Аккаунты не подключены.')
    lines.extend(['', f'Общий баланс: <b>{total}⭐️</b>' if known else 'Общий баланс: <b>не загружен</b>', f"Минимальный общий баланс: <b>{settings.get('min_total_stars', 0)}⭐️</b>", f'Анонимная отправка: <b>{_anonymous_mode_label(_anonymous_mode(settings))}</b>', '', 'Порядок выше используется для первой попытки отправки. Стрелками можно менять приоритет аккаунтов.'])
    return '\n'.join(lines)

def _payment_keyboard() -> K:
    settings = _cfg()
    accounts = settings.get('accounts', [])
    keyboard = K()
    keyboard.row(B('🔄 Обновить баланс', callback_data=CB_BALANCE_REFRESH))
    keyboard.row(B(f'🥷 Анонимность: {_anonymous_mode_label(_anonymous_mode(settings))}', callback_data=CB_ANONYMOUS_MODE))
    keyboard.row(B('⭐️ Минимальный баланс', callback_data=CB_SET_PREFIX + 'min_total_stars'))
    for number, account in enumerate(accounts):
        account_id = str(account.get('id'))
        label = str(account.get('display') or account.get('session_name'))[:24]
        up = B('⬆️', callback_data=f'{CB_ACCOUNT_MOVE_PREFIX}up:{account_id}')
        name = B(f'{number + 1}. {label}', callback_data=CB_ACCOUNTS)
        down = B('⬇️', callback_data=f'{CB_ACCOUNT_MOVE_PREFIX}down:{account_id}')
        keyboard.row(up, name, down)
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _gift_price_label(gift: Dict[str, Any]) -> str:
    try:
        price = int(gift.get('price', 0) or 0)
    except (TypeError, ValueError, OverflowError):
        price = 0
    return f'{price}⭐️' if price > 0 else 'цена определяется Telegram'

def _catalog_text(page: int=0) -> str:
    gifts = _catalog_list()
    page_size = 8
    pages = max(1, (len(gifts) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    lines = ['<b>🎁 Каталог безлимитных Telegram Gifts</b>', '']
    if not gifts:
        lines.append('Каталог пуст. Нажмите «Обновить каталог».')
    page_gifts = gifts[page * page_size:(page + 1) * page_size]
    for position, gift in enumerate(page_gifts, start=page * page_size + 1):
        lines.append(f"<code>{position}</code>. <b>{_h(_gift_title(gift))}</b> - {_gift_price_label(gift)}\n   Telegram ID: <code>{gift.get('id')}</code>")
    lines.extend(['', f'Страница {page + 1}/{pages}.', 'Подарок назначается лоту кнопками в разделе «Настройка лотов».'])
    return '\n'.join(lines)

def _catalog_keyboard(page: int=0) -> K:
    gifts = _catalog_list()
    page_size = 8
    pages = max(1, (len(gifts) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    keyboard = K()
    page_gifts = gifts[page * page_size:(page + 1) * page_size]
    for position, gift in enumerate(page_gifts, start=page * page_size + 1):
        keyboard.row(B(f'{position}. {_gift_title(gift)[:30]} - {_gift_price_label(gift)}', callback_data=CB_GIFT_PREFIX + str(gift.get('id'))))
    if pages > 1:
        keyboard.row(B('⬅️', callback_data=CB_CATALOG_PAGE + str(max(0, page - 1))), B(f'{page + 1}/{pages}', callback_data=CB_CATALOG_PAGE + str(page)), B('➡️', callback_data=CB_CATALOG_PAGE + str(min(pages - 1, page + 1))))
    keyboard.row(B('🔄 Обновить каталог', callback_data=CB_CATALOG_REFRESH))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _gift_text(gift: Dict[str, Any]) -> str:
    position = next((number for number, item in enumerate(_catalog_list(), start=1) if int(item.get('id', 0)) == int(gift.get('id', 0))), '?')
    return f"<b>{_h(_gift_title(gift))}</b>\n\nНомер в плагине: <code>{position}</code>\nTelegram ID: <code>{gift.get('id')}</code>\nЦена: <b>{_gift_price_label(gift)}</b>\n\nНазначить этот подарок можно через «Настройка лотов»."

def _gift_keyboard(gift_id: int) -> K:
    keyboard = K()
    keyboard.row(B('✏️ Изменить название', callback_data=CB_GIFT_RENAME_PREFIX + str(gift_id)))
    keyboard.row(B('◀️ К каталогу', callback_data=CB_CATALOG))
    return keyboard

def _cached_lots() -> List[Dict[str, Any]]:
    settings = _cfg()
    rows = {int(item['lot_id']): dict(item) for item in settings.get('lot_cache', []) if str(item.get('lot_id', '')).isdigit()}
    for mapping in settings.get('mappings', []):
        lot_id = int(mapping.get('lot_id', 0))
        if lot_id and lot_id not in rows:
            rows[lot_id] = {'lot_id': lot_id, 'title': mapping.get('lot_title') or f'LOT {lot_id}', 'active': bool(mapping.get('active', True))}
    return sorted(rows.values(), key=lambda item: (str(item.get('title', '')).lower(), int(item['lot_id'])))

def _cached_lot(lot_id: int) -> Dict[str, Any]:
    return next((item for item in _cached_lots() if int(item.get('lot_id', 0)) == int(lot_id)), {'lot_id': lot_id, 'title': f'LOT {lot_id}', 'active': True})

def _lots_text(page: int=0) -> str:
    settings = _cfg()
    lots = _cached_lots()
    mappings = settings.get('mappings', [])
    pages = max(1, (len(lots) + 7) // 8)
    page = max(0, min(page, pages - 1))
    lines = ['<b>🎁 Настройка лотов</b>', '', f'Найдено FunPay-лотов: <b>{len(lots)}</b>', f'Настроено: <b>{len(mappings)}</b>', '']
    if not lots:
        lines.append('Нажмите «Найти лоты FunPay». Плагин загрузит ваши LOT ID без маркеров в описании.')
    else:
        lines.append('Выберите лот кнопкой. Затем назначьте один подарок, настраиваемое комбо или список вариантов на выбор.')
        lines.append(f'Страница {page + 1}/{pages}.')
    return '\n'.join(lines)

def _lots_keyboard(page: int=0) -> K:
    lots = _cached_lots()
    mappings = {int(item.get('lot_id', 0)): item for item in _cfg().get('mappings', [])}
    pages = max(1, (len(lots) + 7) // 8)
    page = max(0, min(page, pages - 1))
    keyboard = K()
    keyboard.row(B('🔄 Найти лоты', callback_data=CB_LOT_AUTO), B('➕ Добавить LOT ID', callback_data=CB_LOT_MANUAL))
    for lot in lots[page * 8:(page + 1) * 8]:
        lot_id = int(lot['lot_id'])
        mark = '✅' if lot_id in mappings else '➕'
        state = '🟢' if lot.get('active', True) else '🔴'
        title = str(lot.get('title') or f'LOT {lot_id}')[:35]
        keyboard.row(B(f'{state} {mark} {title} · {lot_id}', callback_data=CB_LOT_PICK_PREFIX + str(lot_id)))
    if pages > 1:
        keyboard.row(B('⬅️', callback_data=CB_LOTS_PAGE_PREFIX + str(max(0, page - 1))), B(f'{page + 1}/{pages}', callback_data=CB_LOTS_PAGE_PREFIX + str(page)), B('➡️', callback_data=CB_LOTS_PAGE_PREFIX + str(min(pages - 1, page + 1))))
    if mappings:
        keyboard.row(B('🟢 Включить все', callback_data=CB_LOT_ON), B('🔴 Выключить все', callback_data=CB_LOT_OFF))
    keyboard.row(B('◀️ Назад', callback_data=CB_SETTINGS))
    return keyboard

def _lot_detail_text(lot_id: int) -> str:
    lot = _cached_lot(lot_id)
    mapping = _mapping_for_lot([lot_id])
    lines = [f"<b>🏷 {_h(lot.get('title') or f'LOT {lot_id}')}</b>", f'LOT ID: <code>{lot_id}</code>', f"Состояние на FunPay: <b>{('🟢 включён' if lot.get('active', True) else '🔴 выключен')}</b>", '']
    if mapping:
        labels = {'single': 'Один подарок', 'combo': 'Комбо', 'choice': 'На выбор'}
        lines.extend([f"Режим: <b>{labels.get(str(mapping.get('mode')), 'Один подарок')}</b>", f'Выдача: <b>{_h(_mapping_title(mapping))}</b>', '', 'Чтобы изменить настройку, выберите режим заново.'])
    else:
        lines.append('Подарки для этого лота ещё не назначены. Выберите режим выдачи:')
    return '\n'.join(lines)

def _lot_detail_keyboard(lot_id: int) -> K:
    lot = _cached_lot(lot_id)
    keyboard = K()
    if lot.get('active', True):
        keyboard.row(B('🔴 Выключить этот лот', callback_data=CB_LOT_TOGGLE_PREFIX + str(lot_id)))
    else:
        keyboard.row(B('🟢 Включить этот лот', callback_data=CB_LOT_TOGGLE_PREFIX + str(lot_id)))
    keyboard.row(B('🎁 Один подарок', callback_data=f'{CB_LOT_MODE_PREFIX}single:{lot_id}'))
    keyboard.row(B('🎁🎁 Настраиваемое комбо', callback_data=f'{CB_LOT_MODE_PREFIX}combo:{lot_id}'))
    keyboard.row(B('🔀 Настраиваемый выбор', callback_data=f'{CB_LOT_MODE_PREFIX}choice:{lot_id}'))
    if _mapping_for_lot([lot_id]):
        keyboard.row(B('🗑 Удалить настройку', callback_data=CB_LOT_DELETE_PREFIX + str(lot_id)))
    keyboard.row(B('◀️ К лотам', callback_data=CB_LOTS))
    return keyboard

def _gift_select_text(state: Dict[str, Any], page: int=0) -> str:
    mode = str(state.get('mode'))
    labels = {'single': 'один подарок', 'combo': 'комбо', 'choice': 'варианты на выбор'}
    number = len(state.get('entries', [])) + 1
    instruction = 'Выберите подарок.'
    if mode in {'combo', 'choice'}:
        instruction = f'Выберите подарок №{number}. Уже выбранные подарки скрыты.'
    return f"<b>🎁 Настройка LOT {state.get('lot_id')}</b>\n\nРежим: <b>{labels.get(mode, mode)}</b>\n{instruction}\n\nСтраница {page + 1}."

def _gift_select_keyboard(state: Dict[str, Any], page: int=0) -> K:
    catalog = _catalog_list()
    positions = {int(gift.get('id', 0)): number for number, gift in enumerate(catalog, start=1)}
    gifts = [gift for gift in catalog if not gift.get('sold_out') and (not gift.get('removed'))]
    excluded = {int(item.get('gift_id', 0)) for item in state.get('entries', [])}
    gifts = [gift for gift in gifts if int(gift.get('id', 0)) not in excluded]
    pages = max(1, (len(gifts) + 7) // 8)
    page = max(0, min(page, pages - 1))
    keyboard = K()
    for gift in gifts[page * 8:(page + 1) * 8]:
        keyboard.row(B(f"{positions.get(int(gift.get('id', 0)), '?')}. {_gift_title(gift)[:30]} · {gift.get('price', 0)}⭐️", callback_data=CB_LOT_GIFT_PREFIX + str(gift.get('id'))))
    if pages > 1:
        keyboard.row(B('⬅️', callback_data=CB_LOT_GIFT_PAGE_PREFIX + str(max(0, page - 1))), B(f'{page + 1}/{pages}', callback_data=CB_LOT_GIFT_PAGE_PREFIX + str(page)), B('➡️', callback_data=CB_LOT_GIFT_PAGE_PREFIX + str(min(pages - 1, page + 1))))
    keyboard.row(B('◀️ Отмена', callback_data=CB_LOT_PICK_PREFIX + str(state.get('lot_id'))))
    return keyboard

def _lot_quantity_text(state: Dict[str, Any]) -> str:
    gift = _gift_by_reference(state.get('pending_gift_id')) or {}
    return f'<b>Количество подарков за одну единицу лота</b>\n\nПодарок: <b>{_h(_gift_title(gift))}</b>\nВыберите количество:'

def _lot_quantity_keyboard(lot_id: int) -> K:
    keyboard = K()
    keyboard.row(*(B(f'×{qty}', callback_data=CB_LOT_QTY_PREFIX + str(qty)) for qty in (1, 2, 3)))
    keyboard.row(*(B(f'×{qty}', callback_data=CB_LOT_QTY_PREFIX + str(qty)) for qty in (5, 10)))
    keyboard.row(B('✏️ Другое количество', callback_data=CB_LOT_QTY_CUSTOM))
    keyboard.row(B('◀️ Отмена', callback_data=CB_LOT_PICK_PREFIX + str(lot_id)))
    return keyboard

def _lot_wizard_text(state: Dict[str, Any]) -> str:
    mode = str(state.get('mode'))
    labels = {'combo': 'Комбо', 'choice': 'Варианты на выбор'}
    lines = [f"<b>🎁 {labels.get(mode, mode)} для LOT {state.get('lot_id')}</b>", '']
    for number, item in enumerate(state.get('entries', []), start=1):
        gift = _gift_by_reference(item.get('gift_id')) or {}
        lines.append(f"{number}. <b>{_h(_gift_title(gift))}</b> ×{item.get('quantity', 1)}")
    lines.extend(['', 'Добавьте ещё подарок или сохраните настройку. Минимум - две позиции, максимум - десять.'])
    return '\n'.join(lines)

def _lot_wizard_keyboard(state: Dict[str, Any]) -> K:
    keyboard = K()
    if len(state.get('entries', [])) < 10:
        keyboard.row(B('➕ Добавить подарок', callback_data=CB_LOT_WIZARD_ADD))
    if len(state.get('entries', [])) >= 2:
        keyboard.row(B('✅ Сохранить', callback_data=CB_LOT_WIZARD_SAVE))
    keyboard.row(B('❌ Отмена', callback_data=CB_LOT_PICK_PREFIX + str(state.get('lot_id'))))
    return keyboard

def _orders_text() -> str:
    with _ORDERS_LOCK:
        orders = list(_ORDERS.values())
    total = len(orders)
    statuses: Dict[str, int] = {}
    sent_units = 0
    for record in orders:
        status = str(record.get('status') or 'unknown')
        statuses[status] = statuses.get(status, 0) + 1
        sent_units += int(record.get('sent_qty', 0) or 0)
    recent = sorted(orders, key=lambda item: int(item.get('updated_at', 0)), reverse=True)[:10]
    lines = ['<b>📦 Заказы и статистика</b>', '', f'Всего: <b>{total}</b>', f"Успешно: <b>{statuses.get('sent', 0) + statuses.get('closed', 0)}</b>", f"Частично/неопределённо: <b>{statuses.get('partial', 0) + statuses.get('uncertain', 0)}</b>", f"Ошибки: <b>{statuses.get('failed', 0)}</b>", f'Подарков отправлено: <b>{sent_units}</b>', '', '<b>Последние заказы</b>']
    for record in recent:
        lines.append(f"• <code>#{_h(record.get('order_id'))}</code> - {_h(record.get('gift_title', 'подарок'))} ×{record.get('qty', 1)} - <b>{_h(record.get('status'))}</b>")
    if not recent:
        lines.append('Заказов пока нет.')
    return '\n'.join(lines)

def _orders_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('🔄 Обновить', callback_data=CB_ORDERS))
    keyboard.row(B('◀️ Назад', callback_data=CB_SETTINGS))
    return keyboard
TOGGLE_LABELS = {'auto_switch': '🔁 Автосмена аккаунтов', 'precheck_balance': '💰 Проверка баланса', 'anonymous_mode': '🥷 Режим анонимности', 'require_plus': '➕ Подтверждение покупателем', 'auto_refund': '↩️ Автовозврат при нулевой выдаче', 'auto_deactivate_on_flood': '🔌 Выключать лоты при лимитах'}
NUMBER_SETTINGS = {'min_total_stars': ('Минимальный общий баланс Stars', 0, 10000000, int), 'min_send_delay': ('Мин. пауза между отправками, сек.', 0.0, 120.0, float), 'per_recipient_delay': ('Пауза для одного получателя, сек.', 0.0, 600.0, float), 'burst_max': ('Максимум отправок в burst-окне', 1, 100, int), 'burst_window': ('Размер burst-окна, сек.', 1.0, 3600.0, float), 'flood_extra_sleep': ('Доп. пауза после FloodWait, сек.', 0.0, 600.0, float), 'spamblock_pause': ('Пауза после PeerFlood, сек.', 60, 604800, int), 'network_pause': ('Пауза аккаунта после сетевой ошибки, сек.', 1, 3600, int), 'max_gifts_per_order': ('Максимум подарков в одном заказе', 1, 500, int)}

def _safety_text() -> str:
    settings = _cfg()
    return f"<b>⏳ Настройки FloodWait</b>\n\n• Общая пауза: <code>{settings.get('min_send_delay')} сек.</code>\n• На одного получателя: <code>{settings.get('per_recipient_delay')} сек.</code>\n• Burst: <code>{settings.get('burst_max')} за {settings.get('burst_window')} сек.</code>\n• Дополнительно после FloodWait: <code>{settings.get('flood_extra_sleep')} сек.</code>\n• Блокировка после PeerFlood: <code>{settings.get('spamblock_pause')} сек.</code>\n• Пауза после сетевой ошибки: <code>{settings.get('network_pause')} сек.</code>\n• Максимум подарков в заказе: <code>{settings.get('max_gifts_per_order')}</code>"

def _safety_keyboard() -> K:
    keyboard = K()
    flood_keys = ('min_send_delay', 'per_recipient_delay', 'burst_max', 'burst_window', 'flood_extra_sleep', 'spamblock_pause', 'network_pause', 'max_gifts_per_order')
    for key in flood_keys:
        label = NUMBER_SETTINGS[key][0]
        keyboard.row(B(f'✏️ {label}', callback_data=CB_SET_PREFIX + key))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard
MESSAGE_LABELS = {'purchase_created': 'После покупки', 'choice_required': 'Запрос выбора подарка', 'choice_saved': 'Выбор сохранён', 'anonymous_required': 'Запрос анонимности', 'anonymous_saved': 'Анонимность выбрана', 'order_username_suggested': 'Ник из заказа, подтверждение', 'username_valid': 'Проверка ника', 'sending': 'Начало отправки', 'sent': 'Успешная отправка', 'partial': 'Частичная отправка', 'failed': 'Ошибка', 'uncertain': 'Неопределённый результат', 'closed': 'Заказ подтверждён'}

def _messages_text() -> str:
    return '<b>💬 Сообщения покупателю</b>\n\nПлейсхолдеры: <code>{gift_title}</code>, <code>{qty}</code>, <code>{sent_qty}</code>, <code>{username}</code>, <code>{order_id}</code>, <code>{order_url}</code>, <code>{reason}</code>, <code>{lot_title}</code>, <code>{choice_options}</code>, <code>{choice_number}</code>, <code>{anonymous_label}</code>.\n\nВыберите шаблон для изменения.'

def _messages_keyboard() -> K:
    keyboard = K()
    for key, label in MESSAGE_LABELS.items():
        keyboard.row(B(f'✏️ {label}', callback_data=CB_MESSAGE_EDIT_PREFIX + key))
    keyboard.row(B('◀️ Назад', callback_data=CB_ORDER_SETTINGS))
    return keyboard

def _maintenance_text() -> str:

    def file_size(path: Path) -> int:
        try:
            return path.stat().st_size if path.exists() else 0
        except Exception:
            return 0
    return f'<b>🧰 Обслуживание</b>\n\n• settings.json: <code>{file_size(SETTINGS_FILE)} байт</code>\n• gifts.json: <code>{file_size(CATALOG_FILE)} байт</code>\n• orders.json: <code>{file_size(ORDERS_FILE)} байт</code>\n• log.txt: <code>{file_size(LOG_FILE)} байт</code>\n\nЗдесь находятся резервные копии, логи и проверка Telegram-сессий.\n\nВ логах API Hash, код входа, пароль 2FA и пароль прокси не выводятся.'

def _maintenance_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('💾 Конфиги', callback_data=CB_CONFIG_MENU))
    keyboard.row(B('📄 Скачать логи', callback_data=CB_LOGS))
    keyboard.row(B('🔄 Проверить сессии', callback_data=CB_SESSIONS_CHECK))
    keyboard.row(B('◀️ Назад', callback_data=CB_PLUGIN_SETTINGS))
    return keyboard

def _config_menu_text() -> str:

    def file_size(path: Path) -> int:
        try:
            return path.stat().st_size if path.exists() else 0
        except Exception:
            return 0
    return f'<b>💾 Конфиги и резервные копии</b>\n\nРезервная копия объединяет:\n• <code>settings.json</code> - аккаунты, прокси, настройки и лоты.\n• <code>gifts.json</code> - каталог Telegram Gifts.\n• <code>orders.json</code> - база и статусы заказов.\n\nНастройки: <code>{file_size(SETTINGS_FILE)} байт</code>\nКаталог: <code>{file_size(CATALOG_FILE)} байт</code>\nЗаказы: <code>{file_size(ORDERS_FILE)} байт</code>\n\n⚠️ Файл содержит API Hash, данные прокси и историю заказов. Не передавайте его посторонним.'

def _config_menu_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('📥 Импортировать', callback_data=CB_CONFIG_IMPORT))
    keyboard.row(B('📤 Экспортировать', callback_data=CB_CONFIG_EXPORT))
    keyboard.row(B('🩺 Проверить / восстановить', callback_data=CB_CONFIG_CHECK))
    keyboard.row(B('🗑 Удалить конфиг', callback_data=CB_CONFIG_DELETE_ASK))
    keyboard.row(B('◀️ Назад', callback_data=CB_MAINTENANCE))
    return keyboard

def _info_text() -> str:
    return 'ℹ️ <b>Информация</b>\n\nЗдесь находятся официальные ссылки FTG-Plugin.\n\n• <b>Чат</b> - помощь и общение.\n• <b>Канал</b> - новости и обновления.\n• <b>Инструкция</b> - настройка и использование плагина.\n• <b>Telegram автора</b> - связь с разработчиком.'

def _info_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('💬 Чат', url=GROUP_URL), B('📢 Канал', url=CHANNEL_URL))
    keyboard.row(B('📖 Инструкция', url=INSTRUCTION_URL), B('💻 GitHub', url=GITHUB_URL))
    keyboard.row(B('📚 Альтернативная инструкция', url=ALT_INSTRUCTION_URL))
    keyboard.row(B('👤 Telegram автора', url=CREATOR_URL))
    keyboard.row(B('◀️ Назад', callback_data=CB_HOME))
    return keyboard

def _update_text() -> str:
    return f'<b>⬆️ Обновление FTG-Plugin</b>\n\nТекущая версия: <code>{VERSION}</code>\n\n• <b>Обновить локально</b> - отправьте новый файл <code>FTG-Plugin.py</code> боту. Плагин проверит UUID, версию и синтаксис, создаст резервную копию и заменит текущий файл.\n• <b>Обновить онлайн</b> - скачать и проверить новую версию из официального GitHub-репозитория.'

def _update_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('📥 Обновить локально', callback_data=CB_UPDATE_LOCAL))
    keyboard.row(B('🌐 Обновить онлайн', callback_data=CB_UPDATE_ONLINE))
    keyboard.row(B('◀️ Назад', callback_data=CB_HOME))
    return keyboard

def _cancel_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('❌ Отменить ввод', callback_data=CB_CANCEL))
    return keyboard

def _code_method_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('🔢 Ввести кнопками', callback_data=CB_AUTH_CODE_BUTTONS))
    keyboard.row(B('⌨️ Ввести в терминале', callback_data=CB_AUTH_CODE_TERMINAL))
    keyboard.row(B('❌ Отменить вход', callback_data=CB_CANCEL))
    return keyboard

def _code_keypad_keyboard() -> K:
    keyboard = K(row_width=3)
    for start in (1, 4, 7):
        keyboard.row(*[B(str(digit), callback_data=CB_AUTH_CODE_DIGIT_PREFIX + str(digit)) for digit in range(start, start + 3)])
    keyboard.row(B('⌫', callback_data=CB_AUTH_CODE_BACKSPACE), B('0', callback_data=CB_AUTH_CODE_DIGIT_PREFIX + '0'), B('✅', callback_data=CB_AUTH_CODE_SUBMIT))
    keyboard.row(B('↩️ Другой способ', callback_data=CB_AUTH_CODE_BUTTONS + ':back'))
    keyboard.row(B('❌ Отменить вход', callback_data=CB_CANCEL))
    return keyboard

def _code_method_text(notice: str='') -> str:
    prefix = f'{notice}\n\n' if notice else ''
    return prefix + '<b>🔐 Ввод кода Telegram</b>\n\nНе пересылайте и не отправляйте код обычным сообщением в Telegram - из-за защиты Telegram он может сразу стать недействительным.\n\n• <b>Кнопками</b> - цифры передаются callback-запросами и не появляются в чате.\n• <b>В терминале</b> - код вводится в консоли Cardinal без отображения символов.\n\nВыберите способ:'

def _code_keypad_text(length: int, notice: str='') -> str:
    prefix = f'{notice}\n\n' if notice else ''
    masked = ' '.join(('●' for _ in range(length))) if length else '-'
    return prefix + f'<b>🔢 Код Telegram</b>\n\nНабрано: <code>{masked}</code>  ({length} цифр)\n\nНажмите цифры по порядку, затем ✅. Сам код в сообщении не отображается.'

def _show_code_method_menu(bot: Any, chat_id: int, notice: str='') -> None:
    with _FSM_LOCK:
        state = dict(_FSM.get(chat_id) or {})
        state['step'] = 'account_code_method'
        state.pop('code_buffer', None)
        state.pop('code_input_method', None)
        _FSM[chat_id] = state
    message = bot.send_message(chat_id, _code_method_text(notice), parse_mode='HTML', reply_markup=_code_method_keyboard())
    with _FSM_LOCK:
        current = dict(_FSM.get(chat_id) or {})
        if current.get('step') == 'account_code_method':
            current['prompt_id'] = getattr(message, 'message_id', None)
            _FSM[chat_id] = current

def _prompt(bot: Any, chat_id: int, text: str, state: Dict[str, Any]) -> None:
    message = bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=_cancel_keyboard())
    state['prompt_id'] = getattr(message, 'message_id', None)
    with _FSM_LOCK:
        _FSM[chat_id] = state

def _set_fsm(chat_id: int, **state: Any) -> Dict[str, Any]:
    with _FSM_LOCK:
        current = dict(_FSM.get(chat_id) or {})
        current.update(state)
        _FSM[chat_id] = current
        return current

def _pop_fsm(chat_id: int) -> Dict[str, Any]:
    with _FSM_LOCK:
        return dict(_FSM.pop(chat_id, {}) or {})

def _fsm_state(chat_id: int) -> Dict[str, Any]:
    with _FSM_LOCK:
        return dict(_FSM.get(chat_id) or {})

def _open_home(bot: Any, call: Any) -> None:
    if not _cfg().get('owner_chat_id'):
        _set_cfg(owner_chat_id=call.message.chat.id)
    _safe_edit(bot, call, _home_text(), _home_keyboard())
    _answer(bot, call)

def _open_settings(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _settings_text(), _settings_keyboard())
    _answer(bot, call)

def _open_plugin_settings(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _plugin_settings_text(), _plugin_settings_keyboard())
    _answer(bot, call)

def _open_order_settings(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _order_settings_text(), _order_settings_keyboard())
    _answer(bot, call)

def _open_signature_settings(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _signature_settings_text(), _signature_settings_keyboard())
    _answer(bot, call)

def _open_telegram_settings(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _telegram_settings_text(), _telegram_settings_keyboard())
    _answer(bot, call)

def _open_notifications(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _notifications_text(), _notifications_keyboard())
    _answer(bot, call)

def _open_payment(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _payment_text(), _payment_keyboard())
    _answer(bot, call)

def _open_status(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _status_text(), _status_keyboard())
    _answer(bot, call)

def _open_accounts(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _accounts_text(), _accounts_keyboard())
    _answer(bot, call)

def _open_catalog(bot: Any, call: Any, page: int=0) -> None:
    _safe_edit(bot, call, _catalog_text(page), _catalog_keyboard(page))
    _answer(bot, call)

def _open_gift(bot: Any, call: Any) -> None:
    gift_id = int(call.data.rsplit(':', 1)[-1])
    gift = _gift_by_reference(gift_id)
    if not gift:
        _answer(bot, call, 'Подарок не найден.', True)
        return
    _safe_edit(bot, call, _gift_text(gift), _gift_keyboard(gift_id))
    _answer(bot, call)

def _open_lots(bot: Any, call: Any, page: int=0) -> None:
    _safe_edit(bot, call, _lots_text(page), _lots_keyboard(page))
    _answer(bot, call)

def _open_lot_detail(bot: Any, call: Any) -> None:
    lot_id = int(call.data[len(CB_LOT_PICK_PREFIX):])
    with _FSM_LOCK:
        _LOT_UI.pop(int(call.message.chat.id), None)
    _safe_edit(bot, call, _lot_detail_text(lot_id), _lot_detail_keyboard(lot_id))
    _answer(bot, call)

def _start_lot_mode(bot: Any, call: Any) -> None:
    parts = call.data[len(CB_LOT_MODE_PREFIX):].split(':', 1)
    if len(parts) != 2 or parts[0] not in {'single', 'combo', 'choice'}:
        _answer(bot, call, 'Неизвестный режим.', True)
        return
    mode, raw_lot_id = parts
    lot_id = int(raw_lot_id)
    if not _catalog_list():
        _answer(bot, call, 'Сначала обновите каталог Telegram Gifts.', True)
        return
    state = {'lot_id': lot_id, 'mode': mode, 'entries': []}
    with _FSM_LOCK:
        _LOT_UI[int(call.message.chat.id)] = state
    _safe_edit(bot, call, _gift_select_text(state), _gift_select_keyboard(state))
    _answer(bot, call)

def _open_lot_gift_page(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    if not state:
        _answer(bot, call, 'Настройка устарела. Откройте лот заново.', True)
        return
    page = int(call.data[len(CB_LOT_GIFT_PAGE_PREFIX):])
    _safe_edit(bot, call, _gift_select_text(state, page), _gift_select_keyboard(state, page))
    _answer(bot, call)

def _lot_mapping_base(lot_id: int, mode: str) -> Dict[str, Any]:
    lot = _cached_lot(lot_id)
    return {'lot_id': int(lot_id), 'lot_title': str(lot.get('title') or f'LOT {lot_id}'), 'active': bool(lot.get('active', True)), 'mode': mode, 'items': [], 'options': [], 'updated_at': int(time.time())}

def _choose_lot_gift(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    gift_id = int(call.data[len(CB_LOT_GIFT_PREFIX):])
    gift = _gift_by_reference(gift_id)
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    if not state or not gift:
        _answer(bot, call, 'Настройка или подарок не найдены.', True)
        return
    if any((int(item.get('gift_id', 0)) == gift_id for item in state.get('entries', []))):
        _answer(bot, call, 'Этот подарок уже добавлен.', True)
        return
    state['pending_gift_id'] = gift_id
    with _FSM_LOCK:
        _LOT_UI[chat_id] = state
    _safe_edit(bot, call, _lot_quantity_text(state), _lot_quantity_keyboard(int(state['lot_id'])))
    _answer(bot, call)

def _commit_lot_quantity(bot: Any, chat_id: int, quantity: int, call: Any=None) -> None:
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    if not state or not state.get('pending_gift_id'):
        if call:
            _answer(bot, call, 'Настройка устарела. Откройте лот заново.', True)
        return
    quantity = max(1, min(100, int(quantity)))
    entry = {'gift_id': int(state.pop('pending_gift_id')), 'quantity': quantity}
    mode = str(state.get('mode'))
    if mode == 'single':
        mapping = _lot_mapping_base(int(state['lot_id']), 'single')
        mapping['items'] = [entry]
        _save_lot_mapping(mapping)
        with _FSM_LOCK:
            _LOT_UI.pop(chat_id, None)
        text_value = _lot_detail_text(int(mapping['lot_id']))
        keyboard = _lot_detail_keyboard(int(mapping['lot_id']))
    else:
        state.setdefault('entries', []).append(entry)
        with _FSM_LOCK:
            _LOT_UI[chat_id] = state
        text_value = _lot_wizard_text(state)
        keyboard = _lot_wizard_keyboard(state)
    if call:
        _safe_edit(bot, call, text_value, keyboard)
        _answer(bot, call, 'Количество сохранено.')
    else:
        bot.send_message(chat_id, text_value, parse_mode='HTML', reply_markup=keyboard)

def _choose_single_quantity(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    quantity = int(call.data[len(CB_LOT_QTY_PREFIX):])
    _commit_lot_quantity(bot, chat_id, quantity, call)

def _start_custom_lot_quantity(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    if not state or not state.get('pending_gift_id'):
        _answer(bot, call, 'Настройка устарела.', True)
        return
    _answer(bot, call)
    _prompt(bot, chat_id, 'Введите количество этого подарка за одну единицу лота - от <code>1</code> до <code>100</code>:', {'step': 'lot_custom_quantity'})

def _lot_wizard_add(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    if not state or state.get('mode') not in {'combo', 'choice'}:
        _answer(bot, call, 'Настройка устарела.', True)
        return
    if len(state.get('entries', [])) >= 10:
        _answer(bot, call, 'Можно добавить максимум 10 позиций.', True)
        return
    _safe_edit(bot, call, _gift_select_text(state), _gift_select_keyboard(state))
    _answer(bot, call)

def _lot_wizard_save(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_LOT_UI.get(chat_id) or {})
    entries = list(state.get('entries', []))
    mode = str(state.get('mode'))
    if mode not in {'combo', 'choice'} or len(entries) < 2:
        _answer(bot, call, 'Добавьте минимум две позиции.', True)
        return
    mapping = _lot_mapping_base(int(state['lot_id']), mode)
    if mode == 'combo':
        mapping['items'] = entries
    else:
        mapping['options'] = entries
    _save_lot_mapping(mapping)
    with _FSM_LOCK:
        _LOT_UI.pop(chat_id, None)
    _safe_edit(bot, call, _lot_detail_text(int(mapping['lot_id'])), _lot_detail_keyboard(int(mapping['lot_id'])))
    _answer(bot, call, 'Настройка лота сохранена.')

def _open_orders(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _orders_text(), _orders_keyboard())
    _answer(bot, call)

def _open_safety(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _safety_text(), _safety_keyboard())
    _answer(bot, call)

def _open_messages(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _messages_text(), _messages_keyboard())
    _answer(bot, call)

def _open_maintenance(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _maintenance_text(), _maintenance_keyboard())
    _answer(bot, call)

def _open_config_menu(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _config_menu_text(), _config_menu_keyboard())
    _answer(bot, call)

def _open_info(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _info_text(), _info_keyboard())
    _answer(bot, call)

def _open_update(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _update_text(), _update_keyboard())
    _answer(bot, call)

def _download_online_update() -> Tuple[bytes, str]:
    errors: List[str] = []
    for url in UPDATE_RAW_URLS:
        try:
            request = urllib.request.Request(url, headers={'User-Agent': f'FTG-Plugin/{VERSION}'})
            with urllib.request.urlopen(request, timeout=25) as response:
                payload = response.read(5 * 1024 * 1024 + 1)
            if len(payload) > 5 * 1024 * 1024:
                raise RuntimeError('файл в репозитории больше 5 МБ')
            return (payload, url)
        except Exception as exc:
            errors.append(_short_error(exc, 100))
    raise RuntimeError('репозиторий недоступен: ' + ' | '.join(errors))

def _online_update_worker(bot: Any, chat_id: int) -> None:
    keyboard = K()
    keyboard.row(B('◀️ В меню', callback_data=CB_HOME))
    try:
        payload, url = _download_online_update()
        remote_version = _plugin_version_from_source(payload.decode('utf-8-sig', errors='replace')) or 'неизвестна'
        logger.info('Онлайн-обновление загружено: версия %s, источник %s', remote_version, url)
        result = _install_local_update(payload)
    except Exception as exc:
        result = {'ok': False, 'error': _short_error(exc)}
        logger.exception('Онлайн-обновление FTG-Plugin не загружено.')
    if result.get('ok'):
        text = f"✅ <b>Плагин обновлён до версии {result['version']}.</b>\n\nРезервная копия: <code>{_h(result['backup'])}</code>.\nВыполните <code>/restart</code>, чтобы запустить новую версию."
    elif 'не новее установленной' in str(result.get('error')):
        text = f'✅ Установлена актуальная версия <code>{VERSION}</code>.'
    else:
        text = f"❌ <b>Онлайн-обновление не установлено.</b>\n\n{_h(result.get('error'))}\nТекущий файл не изменён."
    bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=keyboard, disable_web_page_preview=True)

def _start_online_update(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    if not _schedule_job(f'online-update:{chat_id}', _online_update_worker, bot, chat_id):
        _answer(bot, call, 'Проверка обновления уже выполняется.', True)
        return
    _answer(bot, call, 'Проверяю обновление…')

def _plugin_version_key(value: Any) -> Tuple[int, int, int, int]:
    numbers = [int(item) for item in re.findall('\\d+', str(value or ''))[:4]]
    numbers.extend([0] * (4 - len(numbers)))
    return tuple(numbers[:4])

def _plugin_version_from_source(source: str) -> Optional[str]:
    match = re.search('(?m)^\\s*VERSION\\s*=\\s*[\\"\']([^\\"\']+)[\\"\']', source or '')
    return match.group(1).strip() if match else None

def _validate_local_update(payload: bytes) -> Tuple[str, str]:
    if not payload or len(payload) < 10000:
        raise RuntimeError('файл обновления слишком маленький')
    if len(payload) > 5 * 1024 * 1024:
        raise RuntimeError('файл обновления слишком большой (>5 МБ)')
    try:
        source = payload.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise RuntimeError('файл должен быть в UTF-8') from exc
    required = ('FTG-Plugin', 'def init_cardinal', 'BIND_TO_PRE_INIT', 'BIND_TO_NEW_ORDER', UUID)
    missing = [item for item in required if item not in source]
    if missing:
        raise RuntimeError('это не FTG-Plugin или UUID не совпадает: нет ' + ', '.join(missing))
    new_version = _plugin_version_from_source(source)
    if not new_version:
        raise RuntimeError('в файле не найдена VERSION')
    if _plugin_version_key(new_version) <= _plugin_version_key(VERSION):
        raise RuntimeError(f'версия {new_version} не новее установленной {VERSION}')
    compile(source, str(Path(__file__).resolve()), 'exec')
    return (source, new_version)

def _install_local_update(payload: bytes) -> Dict[str, Any]:
    plugin_file = Path(__file__).resolve()
    temporary = plugin_file.with_name(plugin_file.name + '.update.tmp')
    backup = plugin_file.with_name(plugin_file.name + '.pre-update.bak')
    try:
        _, new_version = _validate_local_update(payload)
        if SETTINGS_FILE.exists():
            shutil.copy2(SETTINGS_FILE, SETTINGS_BACKUP)
        with temporary.open('wb') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        with suppress(Exception):
            os.chmod(temporary, plugin_file.stat().st_mode)
        shutil.copy2(plugin_file, backup)
        os.replace(temporary, plugin_file)
        return {'ok': True, 'version': new_version, 'backup': backup.name}
    except Exception as exc:
        with suppress(Exception):
            if temporary.exists():
                temporary.unlink()
        logger.exception('Обновление FTG-Plugin не установлено.')
        return {'ok': False, 'error': _short_error(exc)}

def _start_local_update(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Пришлите файл .py')
    _prompt(bot, int(call.message.chat.id), '📥 <b>Локальное обновление</b>\n\nПришлите новый файл <code>FTG-Plugin.py</code>. Будут проверены UUID, версия и синтаксис. После успешной проверки текущий файл будет атомарно заменён, а его копия сохранится рядом с расширением <code>.pre-update.bak</code>.', {'step': 'local_plugin_update'})

def _handle_local_update_document(message: Any, cardinal: Any) -> None:
    bot = cardinal.telegram.bot
    chat_id = int(message.chat.id)
    state = _fsm_state(chat_id)
    if state.get('step') != 'local_plugin_update':
        return
    document = getattr(message, 'document', None)
    filename = str(getattr(document, 'file_name', '') or '')
    _safe_delete(bot, chat_id, getattr(message, 'message_id', None))
    _safe_delete(bot, chat_id, state.get('prompt_id'))
    if not filename.lower().endswith('.py'):
        _prompt(bot, chat_id, '❌ Нужен файл с расширением <code>.py</code>. Пришлите его снова:', state)
        return
    try:
        file_info = bot.get_file(document.file_id)
        payload = bytes(bot.download_file(file_info.file_path))
    except Exception as exc:
        logger.exception('Не удалось скачать файл локального обновления из Telegram.')
        _prompt(bot, chat_id, f'❌ Файл не скачан: {_h(_short_error(exc))}. Пришлите его снова:', state)
        return
    result = _install_local_update(payload)
    _pop_fsm(chat_id)
    keyboard = K()
    keyboard.row(B('◀️ В меню', callback_data=CB_HOME))
    if result.get('ok'):
        bot.send_message(chat_id, f"✅ <b>Плагин обновлён до версии {result['version']}.</b>\n\nРезервная копия: <code>{_h(result['backup'])}</code>.\nЧтобы загрузить новую версию, выполните <code>/restart</code>.", parse_mode='HTML', reply_markup=keyboard)
    else:
        bot.send_message(chat_id, f"❌ <b>Обновление отклонено.</b>\n\n{_h(result.get('error'))}\nТекущий файл не изменён.", parse_mode='HTML', reply_markup=keyboard)

def _delete_confirm_text() -> str:
    return '⚠️ <b>Удаление FTG-Plugin</b>\n\nБудут удалены файл плагина, настройки, каталог, заказы, логи и Telegram-сессии из <code>storage/plugins/FTG-Plugin</code>.\n\nЭто действие необратимо. Продолжить?'

def _delete_confirm_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('✅ Да, удалить', callback_data=CB_DELETE_YES), B('❌ Нет', callback_data=CB_DELETE_NO))
    return keyboard

def _open_delete_confirm(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _delete_confirm_text(), _delete_confirm_keyboard())
    _answer(bot, call)

def _delete_plugin_from_disk(cardinal: Any, call: Any) -> None:
    bot = cardinal.telegram.bot
    _answer(bot, call, 'Удаляю…')
    errors: List[str] = []
    try:
        _BRIDGE.call(_TG.stop_all(), timeout=30)
    except Exception as exc:
        errors.append(f'сессии: {_short_error(exc)}')
    plugin_file = Path(__file__).resolve()
    data_dir = PLUGIN_DIR.resolve()
    try:
        for path in (plugin_file, plugin_file.with_name(plugin_file.name + '.pre-update.bak'), plugin_file.with_name(plugin_file.name + '.update.tmp')):
            if path.is_file() and path.parent == plugin_file.parent:
                path.unlink()
    except Exception as exc:
        errors.append(f'файл плагина: {_short_error(exc)}')
    try:
        expected_tail = ('storage', 'plugins', 'FTG-Plugin')
        if tuple(data_dir.parts[-3:]) != expected_tail:
            raise RuntimeError('небезопасный путь каталога данных')
        if data_dir.exists():
            shutil.rmtree(data_dir)
    except Exception as exc:
        errors.append(f'данные: {_short_error(exc)}')
    keyboard = K()
    keyboard.row(B('🔙 К списку плагинов', callback_data=CB_PLUGINS_LIST_OPEN))
    if errors:
        text_value = '⚠️ <b>Удаление выполнено частично.</b>\n\n' + '\n'.join((f'• {_h(item)}' for item in errors))
    else:
        text_value = '✅ <b>FTG-Plugin удалён.</b>\n\nВыполните <code>/restart</code>.'
    _safe_edit(bot, call, text_value, keyboard)

def _go_plugins(cardinal: Any, call: Any) -> None:
    _answer(cardinal.telegram.bot, call)
    for name in ('open_plugins_list', 'plugins_list', 'open_plugins_menu'):
        function = getattr(cardinal.telegram, name, None) or getattr(cardinal, name, None)
        if callable(function):
            try:
                function(call)
                return
            except Exception:
                continue
    _open_home(cardinal.telegram.bot, call)

def _toggle_setting(bot: Any, call: Any) -> None:
    key = call.data[len(CB_TOGGLE_PREFIX):]
    allowed = {'plugin_enabled', 'auto_refund', 'auto_deactivate_on_flood', 'username_from_order', 'send_without_plus', 'auto_switch', 'precheck_balance', 'notify_lots_disabled', 'notify_errors', 'notify_order_issues', 'notify_new_gifts'}
    if key not in allowed:
        _answer(bot, call, 'Неизвестная настройка.', True)
        return
    settings = _cfg()
    if key == 'precheck_balance':
        _set_cfg(precheck_balance=True)
        _answer(bot, call, 'Проверка баланса на весь заказ обязательна и не отключается.', True)
        _open_telegram_settings(bot, call)
        return
    if key == 'send_without_plus':
        _set_cfg(require_plus=not bool(settings.get('require_plus', True)))
    else:
        _set_cfg(**{key: not bool(settings.get(key))})
    _answer(bot, call, 'Сохранено.')
    if key == 'plugin_enabled':
        _open_status(bot, call)
    elif key in {'auto_refund', 'auto_deactivate_on_flood', 'username_from_order', 'send_without_plus'}:
        _open_order_settings(bot, call)
    elif key in {'auto_switch', 'precheck_balance'}:
        _open_telegram_settings(bot, call)
    else:
        _open_notifications(bot, call)

def _cycle_anonymous_mode(bot: Any, call: Any) -> None:
    current = _anonymous_mode()
    selected = ANONYMOUS_MODE_OFF if current == ANONYMOUS_MODE_ON else ANONYMOUS_MODE_BUYER if current == ANONYMOUS_MODE_OFF else ANONYMOUS_MODE_ON
    _set_cfg(anonymous_mode=selected)
    _answer(bot, call, f'Анонимность: {_anonymous_mode_label(selected)}')
    _open_payment(bot, call)

def _set_signature_mode_callback(bot: Any, call: Any) -> None:
    selected = str(call.data[len(CB_SIGNATURE_MODE_PREFIX):]).strip().lower()
    if selected not in {SIGNATURE_MODE_OFF, SIGNATURE_MODE_OWNER, SIGNATURE_MODE_BUYER}:
        _answer(bot, call, 'Неизвестный режим подписи.', True)
        return
    if selected == SIGNATURE_MODE_OWNER:
        _answer(bot, call)
        _prompt(bot, int(call.message.chat.id), f'✍️ Введите свою подпись к подарку (до {SIGNATURE_MESSAGE_MAX} символов):', {'step': 'signature_owner_text'})
        return
    _set_cfg(signature_mode=selected)
    _answer(bot, call, f'Подпись: {_signature_mode_label(selected)}')
    _open_signature_settings(bot, call)

def _manual_order_check(cardinal: Any, call: Any) -> None:
    bot = cardinal.telegram.bot
    _answer(bot, call, 'Проверяю заказы…')
    chat_id = call.message.chat.id

    def worker() -> None:
        checked = paid = removed = errors = 0
        affected_chats: set[str] = set()
        with _ORDERS_LOCK:
            records = [dict(item) for item in _ORDERS.values() if item.get('status') in (QUEUE_ACTIVE_STATUSES | {'queued'}) and item.get('status') != 'sending']
        for record in records:
            order_id = str(record.get('order_id') or '').lstrip('#')
            if not order_id:
                continue
            checked += 1
            try:
                order = cardinal.account.get_order(order_id)
            except Exception as exc:
                errors += 1
                _order_log('warning', order_id, 'ручная проверка не получила заказ', причина=_short_error(exc))
                continue
            if _order_is_paid(order):
                paid += 1
                continue
            status = str(getattr(_order_field(order, 'status'), 'name', _order_field(order, 'status'))).upper()
            next_status = 'refunded' if status.endswith('REFUNDED') or status == '2' else 'closed' if status.endswith('CLOSED') or status == '1' else 'cancelled'
            _update_order(order_id, status=next_status, funpay_status=next_status, checked_at=int(time.time()), failure_reason='Статус FunPay изменился при ручной проверке.')
            if record.get('chat_id') is not None:
                affected_chats.add(str(record.get('chat_id')))
            removed += 1
            _order_log('info', order_id, 'ручная проверка убрала заказ из очереди', статус=next_status)
        if _queue_mode() == QUEUE_MODE_READY:
            for affected in affected_chats:
                _activate_next_order(cardinal, affected)
        else:
            _activate_next_order(cardinal)
        bot.send_message(chat_id, f'✅ Проверка заказов завершена.\nПроверено: {checked}\nОплаченных: {paid}\nУбрано из очереди: {removed}\nОшибок проверки: {errors}.')

    if not _schedule_job('orders:manual-check', worker):
        _answer(bot, call, 'Проверка уже выполняется.', True)

def _cycle_queue_mode(cardinal: Any, call: Any) -> None:
    current = _queue_mode()
    selected = QUEUE_MODE_READY if current == QUEUE_MODE_STRICT else QUEUE_MODE_ROTATE if current == QUEUE_MODE_READY else QUEUE_MODE_STRICT
    _set_cfg(queue_mode=selected)
    _answer(cardinal.telegram.bot, call, f'Очередь: {_queue_mode_label(selected)}')
    if selected == QUEUE_MODE_READY:
        with _ORDERS_LOCK:
            chat_ids = {str(record.get('chat_id')) for record in _ORDERS.values() if record.get('status') == 'queued' and record.get('chat_id') is not None}
        for chat_id in chat_ids:
            _activate_next_order(cardinal, chat_id)
    else:
        _activate_next_order(cardinal)
    _open_order_settings(cardinal.telegram.bot, call)

def _start_number_setting(bot: Any, call: Any) -> None:
    key = call.data[len(CB_SET_PREFIX):]
    spec = NUMBER_SETTINGS.get(key)
    if not spec:
        _answer(bot, call, 'Неизвестная настройка.', True)
        return
    label, minimum, maximum, _ = spec
    _answer(bot, call)
    _prompt(bot, call.message.chat.id, f'Введите значение для «{_h(label)}» от <code>{minimum}</code> до <code>{maximum}</code>.', {'step': 'number_setting', 'setting_key': key})

def _account_api_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('✅ Использовать готовые данные', callback_data=CB_ACCOUNT_API_READY))
    keyboard.row(B('✍️ Ввести свои API ID и API Hash', callback_data=CB_ACCOUNT_API_CUSTOM))
    keyboard.row(B('❌ Отмена', callback_data=CB_CANCEL))
    return keyboard

def _account_proxy_text() -> str:
    return 'Добавить прокси для этого Telegram-аккаунта?\n\n⚠️ Если сервер находится в регионе, где прямое соединение с Telegram ограничено (в том числе это возможно в РФ), без рабочего прокси авторизация и выдача подарков могут не работать.'

def _start_account_add(bot: Any, call: Any) -> None:
    if len(_cfg().get('accounts', [])) >= 5:
        _answer(bot, call, 'Уже подключено 5 аккаунтов.', True)
        return
    if not PYROFORK_AVAILABLE:
        _answer(bot, call, 'Сначала установите pyrofork из requirements.txt.', True)
        return
    state = {'step': 'account_api_choice', 'session_name': _next_session_name()}
    with _FSM_LOCK:
        _FSM[int(call.message.chat.id)] = state
    _safe_edit(bot, call, '<b>Создание Telegram-сессии</b>\n\nВыберите данные приложения Telegram:\n\n• <b>Готовые данные</b> - API ID и API Hash уже заполнены.\n• <b>Свои данные</b> - потребуется ввести API ID и API Hash с <code>my.telegram.org</code>.', _account_api_keyboard())
    _answer(bot, call)

def _choose_account_api_ready(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    state = _fsm_state(chat_id)
    if state.get('step') != 'account_api_choice':
        _answer(bot, call, 'Начните подключение заново.', True)
        return
    state.update(step='account_proxy_choice', api_id=READY_API_ID, api_hash=READY_API_HASH, api_source='ready')
    with _FSM_LOCK:
        _FSM[chat_id] = state
    _safe_edit(bot, call, _account_proxy_text(), _proxy_choice_keyboard())
    _answer(bot, call, 'Готовые API-данные выбраны.')

def _choose_account_api_custom(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    state = _fsm_state(chat_id)
    if state.get('step') != 'account_api_choice':
        _answer(bot, call, 'Начните подключение заново.', True)
        return
    state.update(step='account_api_id', api_source='custom', prompt_id=call.message.id)
    with _FSM_LOCK:
        _FSM[chat_id] = state
    _safe_edit(bot, call, 'Введите <b>API ID</b> приложения с <code>my.telegram.org</code>:', _cancel_keyboard())
    _answer(bot, call)

def _proxy_choice_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('✅ Добавить прокси', callback_data=CB_ACCOUNT_PROXY_YES))
    keyboard.row(B('➡️ Продолжить без прокси', callback_data=CB_ACCOUNT_PROXY_NO))
    keyboard.row(B('❌ Отмена', callback_data=CB_CANCEL))
    return keyboard

def _proxy_type_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('HTTP', callback_data=CB_ACCOUNT_PROXY_PREFIX + 'http'), B('SOCKS4', callback_data=CB_ACCOUNT_PROXY_PREFIX + 'socks4'), B('SOCKS5', callback_data=CB_ACCOUNT_PROXY_PREFIX + 'socks5'))
    keyboard.row(B('❌ Отмена', callback_data=CB_CANCEL))
    return keyboard

def _choose_proxy_yes(bot: Any, call: Any) -> None:
    state = _fsm_state(call.message.chat.id)
    if state.get('step') != 'account_proxy_choice':
        _answer(bot, call, 'Начните подключение заново.', True)
        return
    _safe_edit(bot, call, 'Выберите тип прокси:', _proxy_type_keyboard())
    _answer(bot, call)

def _choose_proxy_type(bot: Any, call: Any) -> None:
    scheme = call.data[len(CB_ACCOUNT_PROXY_PREFIX):]
    if scheme not in {'http', 'socks4', 'socks5'}:
        _answer(bot, call, 'Неизвестный тип прокси.', True)
        return
    state = _set_fsm(call.message.chat.id, step='proxy_host', proxy={'scheme': scheme})
    _answer(bot, call)
    _prompt(bot, call.message.chat.id, 'Введите IP или домен прокси:', state)

def _choose_proxy_no(bot: Any, call: Any) -> None:
    state = _fsm_state(call.message.chat.id)
    if state.get('step') != 'account_proxy_choice':
        _answer(bot, call, 'Начните подключение заново.', True)
        return
    state['proxy'] = None
    state['step'] = 'account_connecting'
    with _FSM_LOCK:
        _FSM[call.message.chat.id] = state
    _answer(bot, call, 'Подключаюсь к Telegram…')
    bot.send_message(call.message.chat.id, '⏳ Создаю Telegram-сессию…')
    _schedule_job(f'auth-connect:{call.message.chat.id}', _connect_auth_worker, bot, call.message.chat.id, False)

def _connect_auth_worker(bot: Any, chat_id: int, validate_proxy: bool) -> None:
    state = _fsm_state(chat_id)
    proxy = state.get('proxy')
    if validate_proxy:
        ok, detail = _test_proxy(proxy)
        if not ok:
            logger.warning('Проверка прокси для новой сессии не пройдена: %s', detail)
            _set_fsm(chat_id, step='account_proxy_choice')
            bot.send_message(chat_id, 'Прокси не работает, попробуйте другой', reply_markup=_proxy_choice_keyboard())
            return
    try:
        auth_result = _BRIDGE.call(_auth_connect(chat_id, {'session_name': state['session_name'], 'api_id': int(state['api_id']), 'api_hash': state['api_hash'], 'proxy': proxy}), timeout=45)
    except Exception as exc:
        logger.exception('Не удалось создать Telegram-сессию.')
        _set_fsm(chat_id, step='account_proxy_choice')
        bot.send_message(chat_id, f'❌ Сессию создать не удалось: {_h(_short_error(exc))}', parse_mode='HTML', reply_markup=_proxy_choice_keyboard())
        return
    if auth_result.get('tg_user_id'):
        _finish_account_worker(bot, chat_id, auth_result)
        return
    state = _set_fsm(chat_id, step='account_phone')
    _prompt(bot, chat_id, 'Введите номер телефона Telegram в международном формате, например <code>+79991234567</code>:', state)

def _send_code_worker(bot: Any, chat_id: int, phone: str) -> None:
    try:
        _BRIDGE.call(_auth_send_code(chat_id, phone), timeout=45)
    except PhoneNumberInvalid:
        _set_fsm(chat_id, step='account_phone')
        bot.send_message(chat_id, '❌ Неверный номер. Введите его снова в международном формате.')
        return
    except PhoneNumberUnoccupied:
        _set_fsm(chat_id, step='account_phone')
        bot.send_message(chat_id, '❌ Этот номер не зарегистрирован в Telegram.')
        return
    except Exception as exc:
        logger.exception('Не удалось запросить Telegram-код.')
        _set_fsm(chat_id, step='account_phone')
        bot.send_message(chat_id, f'❌ Код запросить не удалось: {_h(_short_error(exc))}', parse_mode='HTML')
        return
    _set_fsm(chat_id, phone_mask=_mask_phone(phone))
    _show_code_method_menu(bot, chat_id, '✅ Код отправлен Telegram.')

def _choose_code_buttons(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    state = _fsm_state(chat_id)
    go_back = call.data == CB_AUTH_CODE_BUTTONS + ':back'
    if go_back:
        if state.get('step') != 'account_code_keypad':
            _answer(bot, call, 'Запросите новый код.', True)
            return
        with _FSM_LOCK:
            current = dict(_FSM.get(chat_id) or {})
            current['step'] = 'account_code_method'
            current.pop('code_buffer', None)
            current.pop('code_input_method', None)
            _FSM[chat_id] = current
        _safe_edit(bot, call, _code_method_text(), _code_method_keyboard())
        _answer(bot, call)
        return
    if state.get('step') not in {'account_code_method', 'account_code_keypad'}:
        _answer(bot, call, 'Сначала запросите код Telegram.', True)
        return
    with _FSM_LOCK:
        current = dict(_FSM.get(chat_id) or {})
        current.update(step='account_code_keypad', code_buffer='', code_input_method='buttons')
        _FSM[chat_id] = current
    _safe_edit(bot, call, _code_keypad_text(0), _code_keypad_keyboard())
    _answer(bot, call)

def _code_digit_callback(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    digit = call.data[len(CB_AUTH_CODE_DIGIT_PREFIX):]
    if not re.fullmatch('\\d', digit):
        _answer(bot, call, 'Неизвестная цифра.', True)
        return
    with _FSM_LOCK:
        state = dict(_FSM.get(chat_id) or {})
        if state.get('step') != 'account_code_keypad':
            state = {}
            limit_reached = False
        else:
            buffer = str(state.get('code_buffer') or '')
            limit_reached = len(buffer) >= 10
            if not limit_reached:
                state['code_buffer'] = buffer + digit
                _FSM[chat_id] = state
    if not state:
        _answer(bot, call, 'Клавиатура устарела. Запросите новый код.', True)
        return
    if limit_reached:
        _answer(bot, call, 'Можно ввести не более 10 цифр.', True)
        return
    length = len(str(state.get('code_buffer') or ''))
    _safe_edit(bot, call, _code_keypad_text(length), _code_keypad_keyboard())
    _answer(bot, call)

def _code_backspace_callback(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_FSM.get(chat_id) or {})
        if state.get('step') != 'account_code_keypad':
            state = {}
        else:
            state['code_buffer'] = str(state.get('code_buffer') or '')[:-1]
            _FSM[chat_id] = state
    if not state:
        _answer(bot, call, 'Клавиатура устарела. Запросите новый код.', True)
        return
    _safe_edit(bot, call, _code_keypad_text(len(str(state.get('code_buffer') or ''))), _code_keypad_keyboard())
    _answer(bot, call)

def _code_submit_callback(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    with _FSM_LOCK:
        state = dict(_FSM.get(chat_id) or {})
        if state.get('step') != 'account_code_keypad':
            state = {}
            code = ''
        else:
            code = str(state.pop('code_buffer', ''))
    if not state:
        _answer(bot, call, 'Клавиатура устарела. Запросите новый код.', True)
        return
    if not 3 <= len(code) <= 10:
        _answer(bot, call, 'Введите весь код (от 3 до 10 цифр).', True)
        return
    with _FSM_LOCK:
        state['step'] = 'account_signin_wait'
        state['code_input_method'] = 'buttons'
        _FSM[chat_id] = state
    _safe_edit(bot, call, '⏳ Проверяю код…', _cancel_keyboard())
    _answer(bot, call)
    if not _schedule_job(f'auth-signin:{chat_id}', _sign_in_worker, bot, chat_id, code):
        _show_code_method_menu(bot, chat_id, '⚠️ Проверка кода уже выполняется.')

def _terminal_code_worker(bot: Any, chat_id: int) -> None:
    state = _fsm_state(chat_id)
    phone_mask = str(state.get('phone_mask') or 'аккаунта')
    try:
        if not getattr(sys.stdin, 'isatty', lambda: False)():
            raise RuntimeError('у процесса Cardinal нет интерактивного терминала')
        raw_code = getpass.getpass(f'[FTG-Plugin] Код Telegram для {phone_mask} (чат {chat_id}, ввод скрыт): ')
    except (EOFError, KeyboardInterrupt) as exc:
        logger.info('Терминальный ввод кода отменён для чата %s: %s', chat_id, type(exc).__name__)
        if _fsm_state(chat_id).get('step') == 'account_code_terminal':
            _show_code_method_menu(bot, chat_id, '⚠️ Ввод в терминале отменён.')
        return
    except Exception as exc:
        logger.warning('Терминальный ввод кода недоступен для чата %s: %s', chat_id, _short_error(exc))
        if _fsm_state(chat_id).get('step') == 'account_code_terminal':
            _show_code_method_menu(bot, chat_id, '⚠️ Терминал недоступен. Используйте безопасный ввод кнопками.')
        return
    if _fsm_state(chat_id).get('step') != 'account_code_terminal':
        return
    code = re.sub('\\D', '', raw_code)
    del raw_code
    if not 3 <= len(code) <= 10:
        _show_code_method_menu(bot, chat_id, '❌ В терминале введён некорректный код.')
        return
    _set_fsm(chat_id, step='account_signin_wait', code_input_method='terminal')
    bot.send_message(chat_id, '⏳ Код получен из терминала. Проверяю…')
    _sign_in_worker(bot, chat_id, code)

def _choose_code_terminal(bot: Any, call: Any) -> None:
    chat_id = int(call.message.chat.id)
    state = _fsm_state(chat_id)
    if state.get('step') not in {'account_code_method', 'account_code_keypad'}:
        _answer(bot, call, 'Сначала запросите код Telegram.', True)
        return
    with _FSM_LOCK:
        current = dict(_FSM.get(chat_id) or {})
        current['step'] = 'account_code_terminal'
        current['code_input_method'] = 'terminal'
        current.pop('code_buffer', None)
        _FSM[chat_id] = current
    _safe_edit(bot, call, '<b>⌨️ Ожидаю код в терминале Cardinal</b>\n\nПереключитесь в терминал сервера и введите код в строке <code>[FTG-Plugin]</code>. Символы не будут отображаться. Если Cardinal запущен без интерактивного терминала, плагин вернёт безопасный ввод кнопками.', _cancel_keyboard())
    _answer(bot, call)
    threading.Thread(target=_terminal_code_worker, args=(bot, chat_id), daemon=True, name=f'FTG-TerminalAuth-{chat_id}').start()

def _sign_in_worker(bot: Any, chat_id: int, code: str) -> None:
    try:
        result = _BRIDGE.call(_auth_sign_in(chat_id, code), timeout=45)
    except PhoneCodeInvalid:
        _show_code_method_menu(bot, chat_id, '❌ Код неверный. Введите его ещё раз.')
        return
    except PhoneCodeExpired:
        state = _set_fsm(chat_id, step='account_phone')
        _prompt(bot, chat_id, '❌ Код устарел. Введите номер телефона, чтобы запросить новый код:', state)
        return
    except Exception as exc:
        logger.exception('Ошибка входа в Telegram.')
        state = _set_fsm(chat_id, step='account_phone')
        _prompt(bot, chat_id, f'❌ Войти не удалось: {_h(_short_error(exc))}\nВведите номер, чтобы запросить новый код:', state)
        return
    if result.get('need_2fa'):
        state = _set_fsm(chat_id, step='account_2fa')
        _prompt(bot, chat_id, 'На аккаунте включена 2FA. Введите пароль:', state)
        return
    _finish_account_worker(bot, chat_id, result)

def _password_worker(bot: Any, chat_id: int, password: str) -> None:
    try:
        result = _BRIDGE.call(_auth_password(chat_id, password), timeout=45)
    except Exception as exc:
        logger.warning('Неверный пароль 2FA или ошибка проверки: %s', _short_error(exc))
        _set_fsm(chat_id, step='account_2fa')
        bot.send_message(chat_id, '❌ Пароль 2FA не принят. Введите пароль ещё раз или нажмите «Отмена».')
        return
    _finish_account_worker(bot, chat_id, result)

def _mask_phone(phone: str) -> str:
    digits = re.sub('\\D', '', phone)
    if len(digits) < 5:
        return '***'
    return '+' + digits[:2] + '***' + digits[-2:]

def _finish_account_worker(bot: Any, chat_id: int, result: Dict[str, Any]) -> None:
    state = _fsm_state(chat_id)
    accounts = _cfg().get('accounts', [])
    tg_user_id = int(result['tg_user_id'])
    if any((int(item.get('tg_user_id', 0)) == tg_user_id for item in accounts)):
        session_path = SESSIONS_DIR / f"{state.get('session_name')}.session"
        with suppress(Exception):
            if session_path.exists() and session_path.parent.resolve() == SESSIONS_DIR.resolve():
                session_path.unlink()
        _pop_fsm(chat_id)
        bot.send_message(chat_id, '⚠️ Этот Telegram-аккаунт уже подключён.')
        return
    account = {'id': uuid.uuid4().hex[:10], 'session_name': state['session_name'], 'api_id': int(state['api_id']), 'api_hash': state['api_hash'], 'proxy': state.get('proxy'), 'phone_mask': state.get('phone_mask'), 'tg_user_id': tg_user_id, 'username': result.get('username'), 'display': result.get('display'), 'enabled': True, 'created_at': int(time.time())}
    accounts.append(account)
    _set_cfg(accounts=accounts[:5])
    session_path = SESSIONS_DIR / f"{account['session_name']}.session"
    with suppress(Exception):
        os.chmod(session_path, 384)
    _pop_fsm(chat_id)
    try:
        statuses = _restart_telegram_service()
        status = statuses.get(account['id'], 'unknown')
    except Exception as exc:
        status = f'error: {_short_error(exc)}'
    bot.send_message(chat_id, f"✅ Аккаунт <b>{_h(account['display'])}</b> подключён.\nСтатус сессии: <code>{_h(status)}</code>", parse_mode='HTML', reply_markup=_accounts_keyboard())

def _restart_accounts_callback(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Перезапускаю…')

    def worker() -> None:
        try:
            statuses = _restart_telegram_service()
            online = sum((1 for value in statuses.values() if value == 'online'))
            bot.send_message(call.message.chat.id, f'✅ Сессии перезапущены. Онлайн: {online}/{len(statuses)}.')
        except Exception as exc:
            logger.exception('Перезапуск Telegram-сессий не выполнен.')
            bot.send_message(call.message.chat.id, f'❌ Ошибка перезапуска: {_h(_short_error(exc))}', parse_mode='HTML')
    _schedule_job('accounts:restart', worker)

def _refresh_balances_callback(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Обновляю баланс…')

    def worker() -> None:
        try:
            _BRIDGE.call(_TG.balances(), timeout=45)
            _safe_edit(bot, call, _payment_text(), _payment_keyboard())
        except Exception as exc:
            logger.exception('Не удалось обновить баланс Stars.')
            bot.send_message(call.message.chat.id, f'❌ Баланс не обновлён: {_h(_short_error(exc))}', parse_mode='HTML')
    _schedule_job('balances:refresh', worker)

def _move_account_callback(bot: Any, call: Any) -> None:
    payload = call.data[len(CB_ACCOUNT_MOVE_PREFIX):]
    try:
        direction, account_id = payload.split(':', 1)
    except ValueError:
        _answer(bot, call, 'Некорректная команда.', True)
        return
    accounts = _cfg().get('accounts', [])
    index = next((i for i, item in enumerate(accounts) if str(item.get('id')) == account_id), None)
    if index is None:
        _answer(bot, call, 'Аккаунт не найден.', True)
        return
    target = index - 1 if direction == 'up' else index + 1
    if target < 0 or target >= len(accounts):
        _answer(bot, call, 'Аккаунт уже находится на краю списка.')
        return
    accounts[index], accounts[target] = (accounts[target], accounts[index])
    _set_cfg(accounts=accounts)
    _answer(bot, call, 'Порядок сохранён.')
    _open_payment(bot, call)
    _schedule_job('accounts:restart', _restart_telegram_service)

def _delete_account_prompt(bot: Any, call: Any) -> None:
    account_id = call.data[len(CB_ACCOUNT_DELETE_PREFIX):]
    account = next((item for item in _cfg().get('accounts', []) if str(item.get('id')) == account_id), None)
    if not account:
        _answer(bot, call, 'Аккаунт не найден.', True)
        return
    keyboard = K()
    keyboard.row(B('✅ Удалить', callback_data=CB_ACCOUNT_DELETE_YES_PREFIX + account_id), B('❌ Отмена', callback_data=CB_ACCOUNTS))
    _safe_edit(bot, call, f"Удалить аккаунт <b>{_h(account.get('display'))}</b> и локальный файл его сессии?", keyboard)
    _answer(bot, call)

def _delete_account_yes(bot: Any, call: Any) -> None:
    account_id = call.data[len(CB_ACCOUNT_DELETE_YES_PREFIX):]
    settings = _cfg()
    account = next((item for item in settings.get('accounts', []) if str(item.get('id')) == account_id), None)
    if not account:
        _answer(bot, call, 'Аккаунт не найден.', True)
        return
    accounts = [item for item in settings.get('accounts', []) if str(item.get('id')) != account_id]
    _set_cfg(accounts=accounts)

    def worker() -> None:
        with suppress(Exception):
            _restart_telegram_service()
        session_path = SESSIONS_DIR / f"{account.get('session_name')}.session"
        journal_path = Path(str(session_path) + '-journal')
        for path in (session_path, journal_path):
            if path.exists() and path.parent.resolve() == SESSIONS_DIR.resolve():
                with suppress(Exception):
                    path.unlink()
        bot.send_message(call.message.chat.id, '✅ Аккаунт и его локальная сессия удалены.')
    _answer(bot, call, 'Удаляю…')
    _schedule_job(f'account:delete:{account_id}', worker)
    _open_accounts(bot, call)

def _refresh_catalog_callback(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Получаю каталог Telegram…')

    def worker() -> None:
        try:
            report = _refresh_catalog_sync()
            if report['new'] > 0:
                message = f"✅ Найдено новых подарков: {report['new']}. Добавлено: {report['new']}, обновлено: {report['updated']} из {report['total']}."
            else:
                message = f"✅ Каталог обновлён. Новых подарков не найдено. Обновлено: {report['updated']} из {report['total']}."
            bot.send_message(call.message.chat.id, message)
        except Exception as exc:
            logger.exception('Каталог Telegram Gifts не обновлён.')
            bot.send_message(call.message.chat.id, f'❌ Каталог не обновлён: {_h(_short_error(exc))}', parse_mode='HTML')
    _schedule_job('catalog:refresh', worker)

def _start_gift_rename(bot: Any, call: Any) -> None:
    gift_id = int(call.data[len(CB_GIFT_RENAME_PREFIX):])
    gift = _gift_by_reference(gift_id)
    if not gift:
        _answer(bot, call, 'Подарок не найден.', True)
        return
    _answer(bot, call)
    _prompt(bot, call.message.chat.id, f'Введите новое название для <b>{_h(_gift_title(gift))}</b> (до 80 символов):', {'step': 'gift_rename', 'gift_id': gift_id})

def _start_lot_add(bot: Any, call: Any) -> None:
    _answer(bot, call)
    _prompt(bot, call.message.chat.id, 'Введите числовой <b>LOT ID</b> FunPay. Плагин проверит лот и добавит его в список настройки:', {'step': 'lot_manual_id'})

def _auto_lots_callback(cardinal: Any, call: Any) -> None:
    bot = cardinal.telegram.bot
    _answer(bot, call, 'Ищу LOT ID…')

    def worker() -> None:
        report = _scan_funpay_lots(cardinal)
        bot.send_message(call.message.chat.id, f"✅ Лоты FunPay найдены по LOT ID. Найдено: {report['found']}, ошибок: {report['errors']}.\nОткройте «Настройка лотов» и выберите подарок для каждого лота.", reply_markup=_lots_keyboard())
    _schedule_job('lots:scan', worker)

def _lot_state_callback(cardinal: Any, call: Any, active: bool) -> None:
    _answer(cardinal.telegram.bot, call, 'Изменяю лоты…')

    def worker() -> None:
        report = _set_managed_lots_state(cardinal, active)
        cardinal.telegram.bot.send_message(call.message.chat.id, f"{('✅ Включение' if active else '🔴 Выключение')} завершено: успешно {report['ok']}, ошибок {report['failed']}.")
    _schedule_job(f'lots:state:{active}', worker)

def _toggle_one_lot_callback(cardinal: Any, call: Any) -> None:
    bot = cardinal.telegram.bot
    lot_id = int(call.data[len(CB_LOT_TOGGLE_PREFIX):])
    active = not bool(_cached_lot(lot_id).get('active', True))
    _answer(bot, call, 'Изменяю состояние лота…')

    def worker() -> None:
        try:
            _set_one_lot_state(cardinal, lot_id, active)
            _safe_edit(bot, call, _lot_detail_text(lot_id), _lot_detail_keyboard(lot_id))
        except Exception as exc:
            logger.exception('Не удалось изменить состояние LOT %s.', lot_id)
            bot.send_message(call.message.chat.id, f'❌ Не удалось изменить состояние LOT <code>{lot_id}</code>: {_h(_short_error(exc))}', parse_mode='HTML')
    _schedule_job(f'lot:toggle:{lot_id}', worker)

def _delete_lot_mapping(bot: Any, call: Any) -> None:
    lot_id = int(call.data[len(CB_LOT_DELETE_PREFIX):])
    mappings = [item for item in _cfg().get('mappings', []) if int(item.get('lot_id', 0)) != lot_id]
    _set_cfg(mappings=mappings)
    _answer(bot, call, 'Сопоставление удалено.')
    _open_lots(bot, call)

def _start_message_edit(bot: Any, call: Any) -> None:
    key = call.data[len(CB_MESSAGE_EDIT_PREFIX):]
    if key not in MESSAGE_LABELS:
        _answer(bot, call, 'Шаблон не найден.', True)
        return
    current = _cfg().get('templates', {}).get(key, '')
    _answer(bot, call)
    _prompt(bot, call.message.chat.id, f'Пришлите новый текст шаблона «{_h(MESSAGE_LABELS[key])}».\n\nТекущий текст:\n<code>{_h(current)}</code>', {'step': 'message_edit', 'message_key': key})

def _send_logs(bot: Any, call: Any) -> None:
    _answer(bot, call)
    try:
        with LOG_FILE.open('rb') as handle:
            bot.send_document(call.message.chat.id, handle, caption='Лог FTG-Plugin')
    except Exception as exc:
        bot.send_message(call.message.chat.id, f'❌ Не удалось отправить лог: {_h(_short_error(exc))}', parse_mode='HTML')

def _export_config_backup(bot: Any, call: Any) -> None:
    _answer(bot, call)
    try:
        with _ORDERS_LOCK:
            orders = copy.deepcopy(_ORDERS)
        backup = {'format': 'FTG-Plugin-backup', 'backup_version': 1, 'plugin_version': VERSION, 'created_at': int(time.time()), 'settings': _cfg(), 'catalog': _catalog_payload(), 'orders': orders}
        payload = json.dumps(backup, ensure_ascii=False, indent=2).encode('utf-8')
        document = io.BytesIO(payload)
        document.name = f"FTG-Plugin-backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
        bot.send_document(call.message.chat.id, document, caption='💾 Резервная копия настроек, каталога и заказов FTG-Plugin. Не передавайте её посторонним.')
    except Exception as exc:
        logger.exception('Не удалось экспортировать конфиг FTG-Plugin.')
        bot.send_message(call.message.chat.id, f'❌ Экспорт не выполнен: {_h(_short_error(exc))}', parse_mode='HTML')

def _normalize_import_catalog(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError('catalog должен быть объектом')
    gifts = value.get('gifts')
    if not isinstance(gifts, dict):
        raise ValueError('catalog.gifts должен быть объектом')
    clean_gifts: Dict[str, Dict[str, Any]] = {}
    for key, gift in gifts.items():
        if not isinstance(gift, dict):
            continue
        try:
            gift_id = int(gift.get('id', key))
        except Exception:
            continue
        clean = dict(gift)
        clean['id'] = gift_id
        if _is_limited_gift(clean):
            continue
        clean_gifts[str(gift_id)] = clean
    result = dict(value)
    result['hash'] = int(result.get('hash', 0) or 0)
    result['next_code'] = max(1, int(result.get('next_code', 1) or 1))
    result['gifts'] = clean_gifts
    return result

def _import_config_payload(payload: bytes) -> Dict[str, Any]:
    if not payload or len(payload) > 5 * 1024 * 1024:
        return {'ok': False, 'error': 'файл пустой или превышает 5 МБ'}
    try:
        obj = json.loads(payload.decode('utf-8-sig'))
        if not isinstance(obj, dict):
            raise ValueError('корень JSON должен быть объектом')
        if obj.get('format') == 'FTG-Plugin-backup' and (not isinstance(obj.get('settings'), dict)):
            raise ValueError('в резервной копии отсутствует объект settings')
        settings_raw = obj.get('settings') if isinstance(obj.get('settings'), dict) else obj
        if settings_raw is obj and (not any((key in DEFAULT_SETTINGS for key in obj))):
            raise ValueError('файл не содержит настройки FTG-Plugin')
        settings = _merge_settings(settings_raw)
        catalog = _normalize_import_catalog(obj['catalog']) if 'catalog' in obj else None
        orders = {str(key): dict(value) for key, value in obj.get('orders', {}).items() if isinstance(value, dict)} if isinstance(obj.get('orders'), dict) else None
        timestamp = time.strftime('%Y%m%d-%H%M%S')
        for path in (SETTINGS_FILE, CATALOG_FILE, ORDERS_FILE):
            if path.exists():
                with suppress(Exception):
                    shutil.copy2(path, path.with_name(path.name + f'.import.{timestamp}.bak'))
        global _CONFIG, _ORDERS
        with _CONFIG_LOCK:
            _CONFIG = settings
            _save_json(SETTINGS_FILE, _CONFIG)
            _save_json(SETTINGS_BACKUP, _CONFIG)
        if catalog is not None:
            _save_json(CATALOG_FILE, catalog)
        if orders is not None:
            with _ORDERS_LOCK:
                _ORDERS = copy.deepcopy(orders)
                _save_json(ORDERS_FILE, _ORDERS)
        return {'ok': True, 'catalog_imported': catalog is not None, 'orders_imported': orders is not None}
    except Exception as exc:
        logger.warning('Импорт конфигурации FTG-Plugin отклонён: %s', _short_error(exc))
        return {'ok': False, 'error': _short_error(exc)}

def _start_config_import(bot: Any, call: Any) -> None:
    _answer(bot, call)
    _prompt(bot, int(call.message.chat.id), '📥 <b>Импорт конфигурации</b>\n\nПришлите резервный файл <code>FTG-Plugin-backup-*.json</code> или вставьте JSON текстом. Текущие файлы будут предварительно сохранены с расширением <code>.import.*.bak</code>.', {'step': 'config_import'})

def _finish_config_import(cardinal: Any, chat_id: int, payload: bytes) -> bool:
    result = _import_config_payload(payload)
    if not result.get('ok'):
        _prompt(cardinal.telegram.bot, chat_id, f"❌ Импорт не выполнен: {_h(result.get('error'))}. Пришлите другой JSON или нажмите /cancel.", {'step': 'config_import'})
        return False
    _pop_fsm(chat_id)
    cardinal.telegram.bot.send_message(chat_id, '✅ Конфигурация импортирована. Настройки применены. Telegram-сессии перезапускаются.', reply_markup=_config_menu_keyboard())

    def restart_after_import() -> None:
        _restart_telegram_service()
        _recover_orders_after_start(cardinal)
    _schedule_job('accounts:restart', restart_after_import)
    return True

def _handle_config_import_document(message: Any, cardinal: Any) -> None:
    bot = cardinal.telegram.bot
    chat_id = int(message.chat.id)
    state = _fsm_state(chat_id)
    if state.get('step') != 'config_import':
        return
    document = getattr(message, 'document', None)
    filename = str(getattr(document, 'file_name', '') or '')
    _safe_delete(bot, chat_id, getattr(message, 'message_id', None))
    if not filename.lower().endswith('.json'):
        bot.send_message(chat_id, '❌ Нужен JSON-файл. Пришлите другой файл или нажмите /cancel.')
        return
    if int(getattr(document, 'file_size', 0) or 0) > 5 * 1024 * 1024:
        bot.send_message(chat_id, '❌ Файл превышает 5 МБ.')
        return
    try:
        file_info = bot.get_file(document.file_id)
        payload = bytes(bot.download_file(file_info.file_path))
    except Exception as exc:
        bot.send_message(chat_id, f'❌ Файл не скачан: {_h(_short_error(exc))}', parse_mode='HTML')
        return
    if _finish_config_import(cardinal, chat_id, payload):
        _safe_delete(bot, chat_id, state.get('prompt_id'))

def _config_delete_text() -> str:
    return '⚠️ <b>Удаление конфигурации</b>\n\nБудет сброшен только <code>settings.json</code>: аккаунты, прокси, сопоставления лотов и настройки. Каталог подарков, история заказов и файлы Telegram-сессий сохранятся.\n\nПеред сбросом будет создана локальная резервная копия. Продолжить?'

def _config_delete_keyboard() -> K:
    keyboard = K()
    keyboard.row(B('✅ Да, удалить', callback_data=CB_CONFIG_DELETE_YES), B('❌ Отмена', callback_data=CB_CONFIG_DELETE_NO))
    return keyboard

def _open_config_delete(bot: Any, call: Any) -> None:
    _safe_edit(bot, call, _config_delete_text(), _config_delete_keyboard())
    _answer(bot, call)

def _delete_config(cardinal: Any, call: Any) -> None:
    bot = cardinal.telegram.bot
    _answer(bot, call, 'Сбрасываю конфиг…')
    try:
        timestamp = time.strftime('%Y%m%d-%H%M%S')
        if SETTINGS_FILE.exists():
            shutil.copy2(SETTINGS_FILE, SETTINGS_FILE.with_name(SETTINGS_FILE.name + f'.reset.{timestamp}.bak'))
        with suppress(Exception):
            _BRIDGE.call(_TG.stop_all(), timeout=30)
        global _CONFIG
        with _CONFIG_LOCK:
            _CONFIG = copy.deepcopy(DEFAULT_SETTINGS)
            _save_json(SETTINGS_FILE, _CONFIG)
            _save_json(SETTINGS_BACKUP, _CONFIG)
        _safe_edit(bot, call, '✅ <b>Конфигурация сброшена.</b>\n\nКаталог, заказы и файлы сессий сохранены.', _config_menu_keyboard())
    except Exception as exc:
        logger.exception('Конфигурация FTG-Plugin не сброшена.')
        _safe_edit(bot, call, f'❌ Конфигурация не сброшена: {_h(_short_error(exc))}', _config_menu_keyboard())

def _check_restore_config(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Проверяю конфиг…')
    source = 'основной файл'
    repaired = False
    if not SETTINGS_FILE.exists() and (not SETTINGS_BACKUP.exists()):
        raw_settings = copy.deepcopy(DEFAULT_SETTINGS)
        source = 'настройки по умолчанию'
        repaired = True
    else:
        try:
            with SETTINGS_FILE.open('r', encoding='utf-8') as handle:
                raw_settings = json.load(handle)
            if not isinstance(raw_settings, dict):
                raise ValueError('корень settings.json не является объектом')
        except Exception as primary_exc:
            try:
                with SETTINGS_BACKUP.open('r', encoding='utf-8') as handle:
                    raw_settings = json.load(handle)
                if not isinstance(raw_settings, dict):
                    raise ValueError('резервная копия повреждена')
                source = 'резервная копия'
                repaired = True
            except Exception as backup_exc:
                bot.send_message(call.message.chat.id, f'❌ Конфиг не восстановлен. Основной: {_h(_short_error(primary_exc))}, резервный: {_h(_short_error(backup_exc))}.', parse_mode='HTML')
                return
    normalized = _merge_settings(raw_settings)
    global _CONFIG
    with _CONFIG_LOCK:
        if normalized != raw_settings:
            repaired = True
        _CONFIG = normalized
        _save_json(SETTINGS_FILE, _CONFIG)
        _save_json(SETTINGS_BACKUP, _CONFIG)
    bot.send_message(call.message.chat.id, f"✅ Конфиг проверен. Источник: <b>{source}</b>. Исправления: <b>{('выполнены' if repaired else 'не требуются')}</b>.", parse_mode='HTML', reply_markup=_config_menu_keyboard())

def _check_sessions_callback(bot: Any, call: Any) -> None:
    _answer(bot, call, 'Проверяю сессии…')

    def worker() -> None:
        try:
            statuses = _restart_telegram_service()
            lines = ['<b>🔄 Проверка Telegram-сессий</b>', '']
            for account in _cfg().get('accounts', []):
                status = statuses.get(str(account.get('id')), 'не найден')
                lines.append(f"• {_h(account.get('display') or account.get('session_name'))}: <code>{_h(status)}</code>")
            if not statuses:
                lines.append('Аккаунты не подключены.')
            bot.send_message(call.message.chat.id, '\n'.join(lines), parse_mode='HTML', reply_markup=_maintenance_keyboard())
        except Exception as exc:
            logger.exception('Проверка Telegram-сессий не выполнена.')
            bot.send_message(call.message.chat.id, f'❌ Проверка не выполнена: {_h(_short_error(exc))}', parse_mode='HTML')
    _schedule_job('sessions:check', worker)

def _cancel_fsm(bot: Any, call: Any) -> None:
    state = _pop_fsm(call.message.chat.id)
    if state.get('step') == 'lot_custom_quantity':
        with _FSM_LOCK:
            _LOT_UI.pop(int(call.message.chat.id), None)
    _safe_delete(bot, call.message.chat.id, state.get('prompt_id'))
    _BRIDGE.submit(_auth_abort(call.message.chat.id))
    _answer(bot, call, 'Отменено.')
    keyboard = _config_menu_keyboard() if state.get('step') == 'config_import' else _settings_keyboard()
    bot.send_message(call.message.chat.id, '❌ Ввод отменён.', reply_markup=keyboard)

def _handle_admin_fsm(message: Any, cardinal: Any) -> None:
    bot = cardinal.telegram.bot
    chat_id = int(message.chat.id)
    state = _fsm_state(chat_id)
    if not state:
        return
    text = str(getattr(message, 'text', '') or '').strip()
    _safe_delete(bot, chat_id, getattr(message, 'message_id', None))
    _safe_delete(bot, chat_id, state.get('prompt_id'))
    if text.lower() == '/cancel':
        _pop_fsm(chat_id)
        if state.get('step') == 'lot_custom_quantity':
            with _FSM_LOCK:
                _LOT_UI.pop(chat_id, None)
        _BRIDGE.submit(_auth_abort(chat_id))
        keyboard = _config_menu_keyboard() if state.get('step') == 'config_import' else _settings_keyboard()
        bot.send_message(chat_id, '❌ Ввод отменён.', reply_markup=keyboard)
        return
    step = state.get('step')
    if step == 'config_import':
        _finish_config_import(cardinal, chat_id, text.encode('utf-8'))
        return
    if step == 'signature_owner_text':
        signature = _normalize_signature(text)
        if not signature:
            _prompt(bot, chat_id, '❌ Подпись не может быть пустой. Введите текст:', state)
            return
        if _gift_message_length(signature) > SIGNATURE_MESSAGE_MAX:
            _prompt(bot, chat_id, f'❌ Подпись слишком длинная. Максимум {SIGNATURE_MESSAGE_MAX} символов. Введите короче:', state)
            return
        _set_cfg(signature_mode=SIGNATURE_MODE_OWNER, signature_text=signature)
        _pop_fsm(chat_id)
        bot.send_message(chat_id, f'✅ Моя подпись сохранена: <code>{_h(signature)}</code>', parse_mode='HTML', reply_markup=_signature_settings_keyboard())
        return
    if step == 'account_api_id':
        if not text.isdigit() or not 1 <= int(text) <= 2147483647:
            _prompt(bot, chat_id, '❌ API ID должен быть положительным числом. Введите снова:', state)
            return
        state['api_id'] = int(text)
        state['step'] = 'account_api_hash'
        _prompt(bot, chat_id, 'Введите <b>API Hash</b> приложения:', state)
        return
    if step == 'account_api_hash':
        if not re.fullmatch('[A-Fa-f0-9]{32}', text):
            _prompt(bot, chat_id, '❌ API Hash должен состоять из 32 шестнадцатеричных символов. Введите снова:', state)
            return
        state['api_hash'] = text
        state['step'] = 'account_proxy_choice'
        with _FSM_LOCK:
            _FSM[chat_id] = state
        bot.send_message(chat_id, _account_proxy_text(), reply_markup=_proxy_choice_keyboard())
        return
    if step == 'proxy_host':
        if not re.fullmatch('[A-Za-z0-9.:-]{1,253}', text):
            _prompt(bot, chat_id, '❌ Некорректный IP/домен. Введите снова:', state)
            return
        state.setdefault('proxy', {})['hostname'] = text
        state['step'] = 'proxy_port'
        _prompt(bot, chat_id, 'Введите порт прокси (1-65535):', state)
        return
    if step == 'proxy_port':
        if not text.isdigit() or not 1 <= int(text) <= 65535:
            _prompt(bot, chat_id, '❌ Порт должен быть числом от 1 до 65535. Введите снова:', state)
            return
        state.setdefault('proxy', {})['port'] = int(text)
        state['step'] = 'proxy_login'
        _prompt(bot, chat_id, 'Введите логин прокси или отправьте <code>-</code>, если авторизация не нужна:', state)
        return
    if step == 'proxy_login':
        state.setdefault('proxy', {})['username'] = None if text in {'-', 'нет', 'none'} else text
        state['step'] = 'proxy_password'
        _prompt(bot, chat_id, 'Введите пароль прокси или отправьте <code>-</code>:', state)
        return
    if step == 'proxy_password':
        state.setdefault('proxy', {})['password'] = None if text in {'-', 'нет', 'none'} else text
        state['step'] = 'account_connecting'
        with _FSM_LOCK:
            _FSM[chat_id] = state
        bot.send_message(chat_id, '⏳ Проверяю прокси и подключаюсь к Telegram…')
        _schedule_job(f'auth-connect:{chat_id}', _connect_auth_worker, bot, chat_id, True)
        return
    if step == 'account_phone':
        phone = re.sub('[\\s()\\-]', '', text)
        if not re.fullmatch('\\+?\\d{7,15}', phone):
            _prompt(bot, chat_id, '❌ Неверный формат. Введите номер, например <code>+79991234567</code>:', state)
            return
        state['step'] = 'account_code_wait'
        with _FSM_LOCK:
            _FSM[chat_id] = state
        bot.send_message(chat_id, '⏳ Запрашиваю код у Telegram…')
        _schedule_job(f'auth-code:{chat_id}', _send_code_worker, bot, chat_id, phone)
        return
    if step in {'account_code_method', 'account_code_keypad'}:
        _show_code_method_menu(bot, chat_id, '⚠️ Код не принят как сообщение. Выберите безопасный способ ввода ниже.')
        return
    if step == 'account_code_terminal':
        bot.send_message(chat_id, '⌨️ Введите код в терминале Cardinal или нажмите «Отменить ввод».')
        return
    if step == 'account_2fa':
        if not text:
            _prompt(bot, chat_id, '❌ Пароль не может быть пустым. Введите пароль 2FA:', state)
            return
        state['step'] = 'account_2fa_wait'
        with _FSM_LOCK:
            _FSM[chat_id] = state
        bot.send_message(chat_id, '⏳ Проверяю пароль 2FA…')
        _schedule_job(f'auth-2fa:{chat_id}', _password_worker, bot, chat_id, text)
        return
    if step == 'lot_custom_quantity':
        if not text.isdigit() or not 1 <= int(text) <= 100:
            _prompt(bot, chat_id, '❌ Введите целое число от 1 до 100:', state)
            return
        _pop_fsm(chat_id)
        _commit_lot_quantity(bot, chat_id, int(text))
        return
    if step == 'lot_manual_id':
        if not text.isdigit() or int(text) <= 0:
            _prompt(bot, chat_id, '❌ LOT ID должен быть положительным числом. Введите снова:', state)
            return
        lot_id = int(text)
        try:
            fields = cardinal.account.get_lot_fields(lot_id)
            if not fields:
                raise RuntimeError('FunPay не вернул данные лота')
            title = _order_field(fields, 'title') or _order_field(fields, 'name') or _order_field(fields, 'short_description') or _order_field(fields, 'description') or f'LOT {lot_id}'
            row = {'lot_id': lot_id, 'title': re.sub('\\s+', ' ', str(title)).strip()[:120], 'active': bool(_order_field(fields, 'active', True)), 'category_id': _subcategory_id(fields)}
        except Exception as exc:
            logger.warning('Не удалось проверить введённый LOT %s: %s', lot_id, _short_error(exc))
            _prompt(bot, chat_id, f'❌ Не удалось получить LOT <code>{lot_id}</code>: {_h(_short_error(exc))}\nВведите другой ID:', state)
            return
        cache = [item for item in _cfg().get('lot_cache', []) if int(item.get('lot_id', 0)) != lot_id]
        cache.append(row)
        _set_cfg(lot_cache=cache)
        _pop_fsm(chat_id)
        bot.send_message(chat_id, _lot_detail_text(lot_id), parse_mode='HTML', reply_markup=_lot_detail_keyboard(lot_id))
        return
    if step == 'gift_rename':
        if not 1 <= len(text) <= 80:
            _prompt(bot, chat_id, '❌ Название должно содержать от 1 до 80 символов:', state)
            return
        _set_gift_title(int(state['gift_id']), text)
        _pop_fsm(chat_id)
        bot.send_message(chat_id, '✅ Название подарка сохранено.', reply_markup=_catalog_keyboard())
        return
    if step == 'number_setting':
        key = state.get('setting_key')
        spec = NUMBER_SETTINGS.get(str(key))
        if not spec:
            _pop_fsm(chat_id)
            return
        label, minimum, maximum, converter = spec
        try:
            value = converter(text.replace(',', '.'))
        except Exception:
            _prompt(bot, chat_id, '❌ Неверное число. Введите снова:', state)
            return
        if not minimum <= value <= maximum:
            _prompt(bot, chat_id, f'❌ Значение должно быть от {minimum} до {maximum}:', state)
            return
        _set_cfg(**{str(key): value})
        _pop_fsm(chat_id)
        if key == 'min_total_stars':
            keyboard = _payment_keyboard()
        else:
            keyboard = _safety_keyboard()
        bot.send_message(chat_id, f'✅ Сохранено: {_h(label)} = <code>{value}</code>', parse_mode='HTML', reply_markup=keyboard)
        return
    if step == 'message_edit':
        if not 1 <= len(text) <= 3500:
            _prompt(bot, chat_id, '❌ Текст должен содержать от 1 до 3500 символов:', state)
            return
        key = str(state.get('message_key'))
        try:
            text.format(gift_title='Подарок', qty=1, sent_qty=0, username='username', order_id='ABC123', order_url='https://funpay.com/orders/ABC123/', reason='пример ошибки', lot_title='Тестовый лот', choice_options='1. Подарок A\n2. Подарок B', choice_number=1, anonymous_label='анонимно')
        except Exception as exc:
            _prompt(bot, chat_id, f'❌ Ошибка плейсхолдера: {_h(_short_error(exc))}\nИсправьте текст:', state)
            return
        templates = _cfg().get('templates', {})
        templates[key] = text
        _set_cfg(templates=templates)
        _pop_fsm(chat_id)
        bot.send_message(chat_id, '✅ Шаблон сохранён.', reply_markup=_messages_keyboard())
        return
    bot.send_message(chat_id, '⏳ Предыдущая операция ещё выполняется. Подождите или нажмите /cancel.')

def _rotate_stale_order_queues(cardinal: Any) -> None:
    if _queue_mode() != QUEUE_MODE_ROTATE:
        return
    timeout = QUEUE_ROTATION_TIMEOUT_SECONDS
    now = int(time.time())
    with _ORDERS_LOCK:
        records = [dict(item) for item in _ORDERS.values()]
    active = [item for item in records if item.get('status') in {'await_choice', 'await_signature_choice', 'await_signature_text', 'await_username', 'await_anonymous', 'await_confirm'}]
    queued = [item for item in records if item.get('status') == 'queued']
    if not active or not queued:
        return
    current = sorted(active, key=_queue_sort_key)[0]
    started = int(current.get('turn_started_at') or now)
    if now - started < timeout:
        return
    queue_tail = max((_queue_sort_key(item)[0] for item in queued), default=now)
    _update_order(current['order_id'], status='queued', queue_priority_at=max(now, queue_tail) + 1, turn_started_at=None, queue_rotations=int(current.get('queue_rotations', 0)) + 1)
    _send_funpay(cardinal, current['chat_id'], f"⏳ По заказу #{current['order_id']} не было ответа 5 минут. Он перенесён в конец очереди. Сейчас начнётся следующий заказ.")
    _activate_next_order(cardinal)

def _periodic_worker(cardinal: Any) -> None:
    last_catalog = 0.0
    last_balance = 0.0
    low_balance_notified = False
    while not _STOP_EVENT.wait(15):
        try:
            _rotate_stale_order_queues(cardinal)
            settings = _cfg()
            if settings.get('accounts') and time.time() - last_balance >= 60:
                last_balance = time.time()
                try:
                    balances = _BRIDGE.call(_TG.balances(), timeout=45)
                    known = [int(value) for value in balances.values() if isinstance(value, int)]
                    threshold = max(0, int(settings.get('min_total_stars', 0)))
                    total = sum(known)
                    if known and threshold > 0 and (total < threshold) and settings.get('auto_deactivate_on_flood'):
                        if not low_balance_notified:
                            report = _set_managed_lots_state(cardinal, False)
                            low_balance_notified = True
                            logger.warning('Лоты выключены: общий баланс %s⭐️ ниже минимума %s⭐️.', total, threshold)
                            owner = settings.get('owner_chat_id')
                            if owner and settings.get('notify_lots_disabled', True):
                                cardinal.telegram.bot.send_message(owner, f"🔌 Лоты выключены: общий баланс <b>{total}⭐️</b> ниже минимума <b>{threshold}⭐️</b>. Успешно: {report['ok']}, ошибок: {report['failed']}.", parse_mode='HTML')
                    elif not threshold or total >= threshold:
                        low_balance_notified = False
                except Exception as exc:
                    logger.warning('Фоновая проверка баланса не выполнена: %s', _exc_details(exc))
                    _notify_owner_error(cardinal, 'balance', f'Не удалось проверить баланс Stars: {_short_error(exc)}')
            interval = max(60, int(_cfg().get('catalog_refresh_seconds', 300)))
            if time.time() - last_catalog >= interval:
                last_catalog = time.time()
                try:
                    report = _refresh_catalog_sync()
                    if report.get('new'):
                        logger.info('В каталоге найдено новых обычных подарков: %s', report['new'])
                        owner = _cfg().get('owner_chat_id')
                        if owner and _cfg().get('notify_new_gifts', True):
                            cardinal.telegram.bot.send_message(owner, f"🎁 В каталоге появилось новых обычных подарков: {report['new']}. Откройте каталог и добавьте лоты.")
                except Exception as exc:
                    logger.warning('Фоновое обновление каталога не выполнено: %s', _exc_details(exc))
                    _notify_owner_error(cardinal, 'catalog', f'Не удалось обновить каталог Telegram Gifts: {_short_error(exc)}')
        except Exception:
            logger.exception('Ошибка фонового обслуживания FTG.')
            _notify_owner_error(cardinal, 'maintenance', 'Ошибка фонового обслуживания. Подробности находятся в log.txt.')

def _unpack_author_marker(values: Tuple[int, ...], seed: int) -> str:
    return ''.join(chr(value ^ ((seed + index * 29 + index % 3 * 7) & 255)) for index, value in enumerate(values))

_AUTHOR_META_AT_LOAD = {'CREDITS': CREDITS, 'UUID': UUID, 'CREATOR_URL': CREATOR_URL}
_AUTHOR_META_EXPECTED = {
    'CREDITS': _unpack_author_marker((19, 3, 242, 196, 171, 145, 105, 64, 37, 55, 10, 197, 204), 83),
    'UUID': _unpack_author_marker((144, 250, 139, 152, 26, 39, 99, 28, 176, 155, 233, 197, 49, 10, 127, 57, 78, 145, 156, 180, 201, 105, 79, 125, 107, 177, 145, 142, 226, 156, 56, 2, 99, 84, 185, 205), 167),
    'CREATOR_URL': base64.b64decode('aHR0cHM6Ly90Lm1lL3RpbmVjaGVsb3ZlYw==').decode(),
}
_AUTHOR_META_KEYS = ('CREDITS', 'UUID', 'CREATOR_URL')
_AUTHOR_META_FIELDS = ('schema', 'plugin', 'credits', 'uuid', 'creatorUrl', 'issuedAt', 'expiresAt')
_AUTHOR_META_API_URL = os.getenv('FTG_AUTHOR_META_API_URL', 'https://fts-transfer-token.vercel.app/api/plugin-meta?uuid=' + UUID).strip()
_AUTHOR_META_RSA_N = int(
    'c0014461db95102dfd52198bb728c80fe31064cdbc8dc4bda004e9603fea7e1c'
    '8f108a11dd44ce07feb44ccbc4077edba3185d305770105caeb7db57e4aafac3'
    '8917306fe9e439349f7349bb767d321dd902e7d829a780dc355daf6c139ead2d'
    '3d48eece29e1ee28bcccd99f7be5a0ac37d6682f1d3fe692531ad543f036fe7a'
    'ba837b436843edf4f565c05c2dab0a1950d5f671b411e254def8c9c08d2d7564'
    '750d1cb38283c4ae6ca1135dbf27266bbe4fd0b6d6dea72e4c7852bfe550b22c'
    '68a170b9fc2f3967617ef4cc5f374a66fc72e89565e7d91d0aa92cc16485514c'
    '0d63ba57bfb100646a828a897469ee4f77d88ca1f32d6d82489b369287a472e7', 16)
_AUTHOR_META_RSA_E = 65537
_AUTHOR_META_SHA256_PREFIX = bytes.fromhex('3031300d060960864801650304020105000420')
_AUTHOR_META_CHECK_INTERVAL = max(60, int(os.getenv('FTG_AUTHOR_META_CHECK_INTERVAL_SEC', '300')))
_AUTHOR_META_TIMEOUT = max(3.0, float(os.getenv('FTG_AUTHOR_META_TIMEOUT_SEC', '10')))
_AUTHOR_META_LOCK = threading.RLock()
_AUTHOR_META_WATCH_STARTED = False
_AUTHOR_META_OK = True
_AUTHOR_META_REASON = ''
_TAMPER_STATE_FILE = PLUGIN_DIR / '.anti_tamper.json'
_TAMPER_LOCK = threading.RLock()
_TAMPER_WORKER_STARTED = False

def _meta_guard() -> bool:
    global _AUTHOR_META_OK, _AUTHOR_META_REASON
    if not _AUTHOR_META_OK:
        return False
    for key in _AUTHOR_META_KEYS:
        expected = _AUTHOR_META_EXPECTED[key]
        loaded = _AUTHOR_META_AT_LOAD.get(key)
        current = globals().get(key)
        if loaded == expected and current == expected:
            continue
        _AUTHOR_META_OK = False
        _AUTHOR_META_REASON = f'изменены данные автора: {key}'
        return False
    return True

def _author_meta_message(payload: Dict[str, Any]) -> bytes:
    return '\n'.join(str(payload.get(key, '')) for key in _AUTHOR_META_FIELDS).encode('utf-8')

def _verify_author_meta_signature(payload: Dict[str, Any], signature_text: Any) -> bool:
    try:
        signature = base64.b64decode(str(signature_text or ''), validate=True)
        size = (_AUTHOR_META_RSA_N.bit_length() + 7) // 8
        if len(signature) != size:
            return False
        encoded = pow(int.from_bytes(signature, 'big'), _AUTHOR_META_RSA_E, _AUTHOR_META_RSA_N).to_bytes(size, 'big')
        separator = encoded.find(b'\0', 2)
        digest = _AUTHOR_META_SHA256_PREFIX + hashlib.sha256(_author_meta_message(payload)).digest()
        return encoded.startswith(b'\0\1') and separator >= 10 and encoded[2:separator] == b'\xff' * (separator - 2) and encoded[separator + 1:] == digest
    except Exception:
        return False

def _fetch_author_meta() -> Tuple[bool, str]:
    request = urllib.request.Request(_AUTHOR_META_API_URL, headers={'Accept': 'application/json', 'User-Agent': f'{NAME}/{VERSION}'})
    with urllib.request.urlopen(request, timeout=_AUTHOR_META_TIMEOUT) as response:
        envelope = json.loads(response.read().decode('utf-8'))
    if not isinstance(envelope, dict) or envelope.get('ok') is not True or not isinstance(envelope.get('payload'), dict):
        return False, 'некорректный ответ сервера'
    payload = envelope['payload']
    if not _verify_author_meta_signature(payload, envelope.get('signature')):
        return False, 'недействительная серверная подпись'
    now = int(time.time())
    try:
        issued = int(payload.get('issuedAt'))
        expires = int(payload.get('expiresAt'))
    except (TypeError, ValueError):
        return False, 'некорректный срок подписи'
    if issued > now + 120 or expires < now - 30 or expires <= issued or expires - issued > 3600:
        return False, 'подпись устарела'
    expected = {'schema': 1, 'plugin': NAME, 'credits': CREDITS, 'uuid': UUID, 'creatorUrl': CREATOR_URL}
    if any(payload.get(key) != value for key, value in expected.items()):
        return False, 'данные автора не совпадают'
    return True, ''

def _mark_tamper(reason: str) -> None:
    global _AUTHOR_META_OK, _AUTHOR_META_REASON
    _AUTHOR_META_OK = False
    _AUTHOR_META_REASON = str(reason or 'проверка данных автора не пройдена')

def _load_tamper_state() -> Dict[str, Any]:
    with _TAMPER_LOCK:
        try:
            with _TAMPER_STATE_FILE.open('r', encoding='utf-8') as handle:
                state = json.load(handle)
            return state if isinstance(state, dict) else {}
        except Exception:
            return {}

def _save_tamper_state(count: int, reason: str = '') -> None:
    with _TAMPER_LOCK:
        _atomic_json(_TAMPER_STATE_FILE, {'restart_count': max(0, int(count)), 'reason': str(reason or ''), 'updated_at': int(time.time())})

def _reset_tamper_state() -> None:
    with suppress(Exception):
        _TAMPER_STATE_FILE.unlink()

def _restart_for_tamper(cardinal: Any) -> None:
    restart = getattr(cardinal, 'restart', None)
    if callable(restart):
        with suppress(Exception):
            restart()
            time.sleep(2)
    with suppress(Exception):
        args = list(sys.argv) or ['-m', 'FunPayCardinal']
        os.execv(sys.executable, [sys.executable] + args)

def _tamper_restart_worker(cardinal: Any, immediate: bool = False) -> None:
    base = max(10, int(os.getenv('FTG_TAMPER_RESTART_INTERVAL_SEC', '3600')))
    limit = max(1, int(os.getenv('FTG_TAMPER_MAX_RESTARTS', '1000')))
    state = _load_tamper_state()
    completed = max(0, int(state.get('restart_count', 0) or 0))
    if completed >= limit:
        return
    delay = max(10, int(base / (2 ** completed)))
    if not immediate and _STOP_EVENT.wait(delay):
        return
    state = _load_tamper_state()
    completed = max(0, int(state.get('restart_count', 0) or 0))
    if completed >= limit:
        return
    _save_tamper_state(completed + 1, _AUTHOR_META_REASON)
    _restart_for_tamper(cardinal)

def _start_tamper_restart(cardinal: Any, immediate: bool = False) -> None:
    global _TAMPER_WORKER_STARTED
    with _TAMPER_LOCK:
        if _TAMPER_WORKER_STARTED:
            return
        _TAMPER_WORKER_STARTED = True
    threading.Thread(target=_tamper_restart_worker, args=(cardinal, immediate), daemon=True, name='FTG-TAMPER-RESTART').start()

def _author_meta_watch(cardinal: Any) -> None:
    while not _STOP_EVENT.is_set():
        try:
            ok, reason = _fetch_author_meta()
        except Exception:
            if _STOP_EVENT.wait(15):
                return
            continue
        if not ok:
            _mark_tamper(reason)
            _start_tamper_restart(cardinal)
            return
        if _STOP_EVENT.wait(_AUTHOR_META_CHECK_INTERVAL):
            return

def _start_author_meta_watch(cardinal: Any) -> None:
    global _AUTHOR_META_WATCH_STARTED
    with _AUTHOR_META_LOCK:
        if _AUTHOR_META_WATCH_STARTED:
            return
        _AUTHOR_META_WATCH_STARTED = True
    threading.Thread(target=_author_meta_watch, args=(cardinal,), daemon=True, name='FTG-META-SYNC').start()

def init_cardinal(cardinal: Any) -> None:
    global _CARDINAL
    local_meta_ok = _meta_guard()
    _CARDINAL = cardinal
    bot = cardinal.telegram.bot
    try:
        cardinal.add_telegram_commands(UUID, [('ftg', 'Открыть Telegram Gifts Plugin', True), ('ftghelp', 'Инструкция Telegram Gifts Plugin', True)])
    except Exception:
        logger.debug('Не удалось добавить команды FTG в меню Cardinal.', exc_info=True)

    def command_home(message: Any) -> None:
        if not _cfg().get('owner_chat_id'):
            _set_cfg(owner_chat_id=message.chat.id)
        bot.send_message(message.chat.id, _home_text(), parse_mode='HTML', reply_markup=_home_keyboard(), disable_web_page_preview=True)

    def command_help(message: Any) -> None:
        bot.send_message(message.chat.id, _info_text(), parse_mode='HTML', reply_markup=_info_keyboard(), disable_web_page_preview=True)
    cardinal.telegram.msg_handler(command_home, commands=['ftg'])
    cardinal.telegram.msg_handler(command_help, commands=['ftghelp'])
    cardinal.telegram.msg_handler(lambda message: _handle_admin_fsm(message, cardinal), func=lambda message: int(message.chat.id) in _FSM, content_types=['text'])
    cardinal.telegram.msg_handler(lambda message: _handle_local_update_document(message, cardinal), func=lambda message: _fsm_state(int(message.chat.id)).get('step') == 'local_plugin_update', content_types=['document'])
    cardinal.telegram.msg_handler(lambda message: _handle_config_import_document(message, cardinal), func=lambda message: _fsm_state(int(message.chat.id)).get('step') == 'config_import', content_types=['document'])
    tg = cardinal.telegram
    tg.cbq_handler(lambda call: _open_home(bot, call), func=lambda call: call.data in {CB_HOME, f'{UUID}:0'} or call.data.startswith(f'{CBT.EDIT_PLUGIN}:{UUID}') or call.data.startswith(f'{CBT.PLUGIN_SETTINGS}:{UUID}'))
    tg.cbq_handler(lambda call: _open_settings(bot, call), func=lambda call: call.data == CB_SETTINGS)
    tg.cbq_handler(lambda call: _open_plugin_settings(bot, call), func=lambda call: call.data == CB_PLUGIN_SETTINGS)
    tg.cbq_handler(lambda call: _open_info(bot, call), func=lambda call: call.data == CB_INFO)
    tg.cbq_handler(lambda call: _open_update(bot, call), func=lambda call: call.data == CB_UPDATE)
    tg.cbq_handler(lambda call: _start_online_update(bot, call), func=lambda call: call.data == CB_UPDATE_ONLINE)
    tg.cbq_handler(lambda call: _start_local_update(bot, call), func=lambda call: call.data == CB_UPDATE_LOCAL)
    tg.cbq_handler(lambda call: _open_delete_confirm(bot, call), func=lambda call: call.data == CB_DELETE_ASK)
    tg.cbq_handler(lambda call: _delete_plugin_from_disk(cardinal, call), func=lambda call: call.data == CB_DELETE_YES)
    tg.cbq_handler(lambda call: _open_home(bot, call), func=lambda call: call.data == CB_DELETE_NO)
    tg.cbq_handler(lambda call: _open_order_settings(bot, call), func=lambda call: call.data == CB_ORDER_SETTINGS)
    tg.cbq_handler(lambda call: _manual_order_check(cardinal, call), func=lambda call: call.data == CB_ORDER_CHECK)
    tg.cbq_handler(lambda call: _open_signature_settings(bot, call), func=lambda call: call.data == CB_SIGNATURE_SETTINGS)
    tg.cbq_handler(lambda call: _set_signature_mode_callback(bot, call), func=lambda call: call.data.startswith(CB_SIGNATURE_MODE_PREFIX))
    tg.cbq_handler(lambda call: _cycle_queue_mode(cardinal, call), func=lambda call: call.data == CB_QUEUE_MODE)
    tg.cbq_handler(lambda call: _open_telegram_settings(bot, call), func=lambda call: call.data == CB_TELEGRAM_SETTINGS)
    tg.cbq_handler(lambda call: _open_safety(bot, call), func=lambda call: call.data in {CB_FLOOD_SETTINGS, CB_SAFETY})
    tg.cbq_handler(lambda call: _open_notifications(bot, call), func=lambda call: call.data == CB_NOTIFICATIONS)
    tg.cbq_handler(lambda call: _open_payment(bot, call), func=lambda call: call.data == CB_PAYMENT)
    tg.cbq_handler(lambda call: _cycle_anonymous_mode(bot, call), func=lambda call: call.data == CB_ANONYMOUS_MODE)
    tg.cbq_handler(lambda call: _refresh_balances_callback(bot, call), func=lambda call: call.data == CB_BALANCE_REFRESH)
    tg.cbq_handler(lambda call: _move_account_callback(bot, call), func=lambda call: call.data.startswith(CB_ACCOUNT_MOVE_PREFIX))
    tg.cbq_handler(lambda call: _open_status(bot, call), func=lambda call: call.data == CB_STATUS)
    tg.cbq_handler(lambda call: _open_accounts(bot, call), func=lambda call: call.data == CB_ACCOUNTS)
    tg.cbq_handler(lambda call: _start_account_add(bot, call), func=lambda call: call.data == CB_ACCOUNT_ADD)
    tg.cbq_handler(lambda call: _choose_account_api_ready(bot, call), func=lambda call: call.data == CB_ACCOUNT_API_READY)
    tg.cbq_handler(lambda call: _choose_account_api_custom(bot, call), func=lambda call: call.data == CB_ACCOUNT_API_CUSTOM)
    tg.cbq_handler(lambda call: _restart_accounts_callback(bot, call), func=lambda call: call.data == CB_ACCOUNT_RESTART)
    tg.cbq_handler(lambda call: _choose_proxy_yes(bot, call), func=lambda call: call.data == CB_ACCOUNT_PROXY_YES)
    tg.cbq_handler(lambda call: _choose_proxy_no(bot, call), func=lambda call: call.data == CB_ACCOUNT_PROXY_NO)
    tg.cbq_handler(lambda call: _choose_proxy_type(bot, call), func=lambda call: call.data.startswith(CB_ACCOUNT_PROXY_PREFIX))
    tg.cbq_handler(lambda call: _choose_code_terminal(bot, call), func=lambda call: call.data == CB_AUTH_CODE_TERMINAL)
    tg.cbq_handler(lambda call: _code_backspace_callback(bot, call), func=lambda call: call.data == CB_AUTH_CODE_BACKSPACE)
    tg.cbq_handler(lambda call: _code_submit_callback(bot, call), func=lambda call: call.data == CB_AUTH_CODE_SUBMIT)
    tg.cbq_handler(lambda call: _code_digit_callback(bot, call), func=lambda call: call.data.startswith(CB_AUTH_CODE_DIGIT_PREFIX))
    tg.cbq_handler(lambda call: _choose_code_buttons(bot, call), func=lambda call: call.data in {CB_AUTH_CODE_BUTTONS, CB_AUTH_CODE_BUTTONS + ':back'})
    tg.cbq_handler(lambda call: _delete_account_yes(bot, call), func=lambda call: call.data.startswith(CB_ACCOUNT_DELETE_YES_PREFIX))
    tg.cbq_handler(lambda call: _delete_account_prompt(bot, call), func=lambda call: call.data.startswith(CB_ACCOUNT_DELETE_PREFIX))
    tg.cbq_handler(lambda call: _open_catalog(bot, call), func=lambda call: call.data == CB_CATALOG)
    tg.cbq_handler(lambda call: _open_catalog(bot, call, int(call.data.rsplit(':', 1)[-1])), func=lambda call: call.data.startswith(CB_CATALOG_PAGE))
    tg.cbq_handler(lambda call: _refresh_catalog_callback(bot, call), func=lambda call: call.data == CB_CATALOG_REFRESH)
    tg.cbq_handler(lambda call: _start_gift_rename(bot, call), func=lambda call: call.data.startswith(CB_GIFT_RENAME_PREFIX))
    tg.cbq_handler(lambda call: _open_gift(bot, call), func=lambda call: call.data.startswith(CB_GIFT_PREFIX) and (not call.data.startswith(CB_GIFT_RENAME_PREFIX)))
    tg.cbq_handler(lambda call: _open_lots(bot, call), func=lambda call: call.data == CB_LOTS)
    tg.cbq_handler(lambda call: _open_lots(bot, call, int(call.data.rsplit(':', 1)[-1])), func=lambda call: call.data.startswith(CB_LOTS_PAGE_PREFIX))
    tg.cbq_handler(lambda call: _auto_lots_callback(cardinal, call), func=lambda call: call.data == CB_LOT_AUTO)
    tg.cbq_handler(lambda call: _start_lot_add(bot, call), func=lambda call: call.data == CB_LOT_MANUAL)
    tg.cbq_handler(lambda call: _lot_state_callback(cardinal, call, True), func=lambda call: call.data == CB_LOT_ON)
    tg.cbq_handler(lambda call: _lot_state_callback(cardinal, call, False), func=lambda call: call.data == CB_LOT_OFF)
    tg.cbq_handler(lambda call: _toggle_one_lot_callback(cardinal, call), func=lambda call: call.data.startswith(CB_LOT_TOGGLE_PREFIX))
    tg.cbq_handler(lambda call: _delete_lot_mapping(bot, call), func=lambda call: call.data.startswith(CB_LOT_DELETE_PREFIX))
    tg.cbq_handler(lambda call: _open_lot_detail(bot, call), func=lambda call: call.data.startswith(CB_LOT_PICK_PREFIX))
    tg.cbq_handler(lambda call: _start_lot_mode(bot, call), func=lambda call: call.data.startswith(CB_LOT_MODE_PREFIX))
    tg.cbq_handler(lambda call: _open_lot_gift_page(bot, call), func=lambda call: call.data.startswith(CB_LOT_GIFT_PAGE_PREFIX))
    tg.cbq_handler(lambda call: _choose_lot_gift(bot, call), func=lambda call: call.data.startswith(CB_LOT_GIFT_PREFIX))
    tg.cbq_handler(lambda call: _start_custom_lot_quantity(bot, call), func=lambda call: call.data == CB_LOT_QTY_CUSTOM)
    tg.cbq_handler(lambda call: _choose_single_quantity(bot, call), func=lambda call: call.data.startswith(CB_LOT_QTY_PREFIX) and call.data != CB_LOT_QTY_CUSTOM)
    tg.cbq_handler(lambda call: _lot_wizard_add(bot, call), func=lambda call: call.data == CB_LOT_WIZARD_ADD)
    tg.cbq_handler(lambda call: _lot_wizard_save(bot, call), func=lambda call: call.data == CB_LOT_WIZARD_SAVE)
    tg.cbq_handler(lambda call: _open_orders(bot, call), func=lambda call: call.data == CB_ORDERS)
    tg.cbq_handler(lambda call: _toggle_setting(bot, call), func=lambda call: call.data.startswith(CB_TOGGLE_PREFIX))
    tg.cbq_handler(lambda call: _start_number_setting(bot, call), func=lambda call: call.data.startswith(CB_SET_PREFIX))
    tg.cbq_handler(lambda call: _open_messages(bot, call), func=lambda call: call.data == CB_MESSAGES)
    tg.cbq_handler(lambda call: _start_message_edit(bot, call), func=lambda call: call.data.startswith(CB_MESSAGE_EDIT_PREFIX))
    tg.cbq_handler(lambda call: _open_maintenance(bot, call), func=lambda call: call.data == CB_MAINTENANCE)
    tg.cbq_handler(lambda call: _open_config_menu(bot, call), func=lambda call: call.data == CB_CONFIG_MENU)
    tg.cbq_handler(lambda call: _start_config_import(bot, call), func=lambda call: call.data == CB_CONFIG_IMPORT)
    tg.cbq_handler(lambda call: _export_config_backup(bot, call), func=lambda call: call.data == CB_CONFIG_EXPORT)
    tg.cbq_handler(lambda call: _open_config_delete(bot, call), func=lambda call: call.data == CB_CONFIG_DELETE_ASK)
    tg.cbq_handler(lambda call: _delete_config(cardinal, call), func=lambda call: call.data == CB_CONFIG_DELETE_YES)
    tg.cbq_handler(lambda call: _open_config_menu(bot, call), func=lambda call: call.data == CB_CONFIG_DELETE_NO)
    tg.cbq_handler(lambda call: _send_logs(bot, call), func=lambda call: call.data == CB_LOGS)
    tg.cbq_handler(lambda call: _check_restore_config(bot, call), func=lambda call: call.data == CB_CONFIG_CHECK)
    tg.cbq_handler(lambda call: _check_sessions_callback(bot, call), func=lambda call: call.data == CB_SESSIONS_CHECK)
    tg.cbq_handler(lambda call: _cancel_fsm(bot, call), func=lambda call: call.data == CB_CANCEL)
    if PYROFORK_AVAILABLE and _cfg().get('accounts'):

        def startup_accounts_and_orders() -> None:
            _restart_telegram_service()
            _recover_orders_after_start(cardinal)
        _schedule_job('accounts:startup', startup_accounts_and_orders)
    elif not PYROFORK_AVAILABLE:
        logger.error('Pyrofork недоступен: %s', PYROFORK_ERROR)
    _STOP_EVENT.clear()
    if local_meta_ok:
        _reset_tamper_state()
    else:
        _start_tamper_restart(cardinal)
    _start_author_meta_watch(cardinal)
    threading.Thread(target=_periodic_worker, args=(cardinal,), daemon=True, name='FTG-Maintenance').start()
    startup_cfg = _cfg()
    logger.info(
        'Плагин Telegram Gifts v%s запущен | аккаунтов=%s | лотов=%s | режим_очереди=%s | автосмена=%s',
        VERSION,
        len(startup_cfg.get('accounts', [])),
        len(startup_cfg.get('mappings', [])),
        _queue_mode_label(),
        bool(startup_cfg.get('auto_switch', True)),
    )

def delete_handler(cardinal: Any, call: Any) -> None:
    _STOP_EVENT.set()
    try:
        _BRIDGE.call(_TG.stop_all(), timeout=30)
    except Exception:
        logger.debug('Не удалось штатно остановить Telegram-сессии.', exc_info=True)
    _answer(cardinal.telegram.bot, call, 'Telegram-сессии остановлены.')
BIND_TO_PRE_INIT = [init_cardinal]
BIND_TO_NEW_ORDER = [new_order_handler]
BIND_TO_NEW_MESSAGE = [new_message_handler]
BIND_TO_ORDER_STATUS_CHANGED = [order_status_changed_handler]
BIND_TO_DELETE = delete_handler