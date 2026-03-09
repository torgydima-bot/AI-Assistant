import json
import os
import subprocess
import time
import requests
from datetime import datetime
from flask import Flask, render_template, jsonify, request

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_DIR = os.path.join(BASE_DIR, "memory")
PROJECTS_DIR = os.path.normpath(os.path.join(BASE_DIR, ".."))
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
os.makedirs(MEMORY_DIR, exist_ok=True)

# Load config from bot project
import sys
sys.path.insert(0, os.path.join(PROJECTS_DIR, "Project 1", "telegram_bot"))
try:
    from config import GROQ_API_KEY, BOT_TOKEN, TARGET_CHANNEL
except Exception:
    GROQ_API_KEY = ""
    BOT_TOKEN = ""
    TARGET_CHANNEL = "@perfektorganic"

BOT_QUEUE_FILE = os.path.join(PROJECTS_DIR, "Project 1", "telegram_bot", "saved_posts.json")

WEEKLY_TYPES = {0: "expert", 1: "review", 2: "partner",
                3: "sales", 4: "lifestyle", 5: "viral", 6: "faq"}
WEEKDAY_NAMES = ["Понедельник", "Вторник", "Среда",
                 "Четверг", "Пятница", "Суббота", "Воскресенье"]

# ── Tools definition ───────────────────────────────────────────────────────
TOOLS = [
    {"type": "function", "function": {
        "name": "list_projects",
        "description": "Показать список всех проектов пользователя",
        "parameters": {"type": "object", "properties": {}}}},

    {"type": "function", "function": {
        "name": "create_project",
        "description": "Создать новый проект: папку и файлы на компьютере пользователя",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Название проекта"},
            "description": {"type": "string", "description": "Описание проекта"}},
            "required": ["name"]}}},

    {"type": "function", "function": {
        "name": "read_memory",
        "description": "Прочитать память о проекте (bot, email, global, или название проекта)",
        "parameters": {"type": "object", "properties": {
            "project": {"type": "string"}},
            "required": ["project"]}}},

    {"type": "function", "function": {
        "name": "update_memory",
        "description": "Добавить информацию в память проекта",
        "parameters": {"type": "object", "properties": {
            "project": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["project", "content"]}}},

    {"type": "function", "function": {
        "name": "create_folder",
        "description": "Создать папку на компьютере пользователя",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": ["path"]}}},

    {"type": "function", "function": {
        "name": "write_file",
        "description": "Создать или обновить файл на компьютере пользователя",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["path", "content"]}}},

    {"type": "function", "function": {
        "name": "read_file",
        "description": "Прочитать файл",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": ["path"]}}},

    {"type": "function", "function": {
        "name": "list_files",
        "description": "Показать файлы в папке",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": ["path"]}}},

    {"type": "function", "function": {
        "name": "generate_telegram_posts",
        "description": "Сгенерировать посты для Telegram канала по расписанию и сохранить в очередь",
        "parameters": {"type": "object", "properties": {
            "days": {"type": "array", "items": {"type": "integer"},
                     "description": "Дни недели 0=Пн..6=Вс. Если пусто — вся неделя"},
            "topic_hint": {"type": "string", "description": "Подсказка по темам"}},
            "required": []}}},

    {"type": "function", "function": {
        "name": "get_bot_queue",
        "description": "Посмотреть текущую очередь постов бота",
        "parameters": {"type": "object", "properties": {}}}},

    {"type": "function", "function": {
        "name": "delete_bot_post",
        "description": "Удалить пост из очереди бота",
        "parameters": {"type": "object", "properties": {
            "day": {"type": "integer", "description": "День недели 0=Пн..6=Вс"}},
            "required": ["day"]}}},

    {"type": "function", "function": {
        "name": "run_command",
        "description": "Выполнить команду в терминале (git, python, etc.)",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}},
            "required": ["command"]}}},

    {"type": "function", "function": {
        "name": "delete_folder",
        "description": "Удалить папку или файл. Для активных проектов нужен confirm=true (только если пользователь написал ПОДТВЕРЖДАЮ)",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Путь к папке или файлу для удаления"},
            "confirm": {"type": "boolean", "description": "true только если пользователь явно подтвердил удаление словом ПОДТВЕРЖДАЮ"}},
            "required": ["path"]}}},
]


# ── Tool implementations ───────────────────────────────────────────────────
def tool_list_projects():
    items = []
    for d in sorted(os.listdir(PROJECTS_DIR)):
        full = os.path.join(PROJECTS_DIR, d)
        if os.path.isdir(full) and not d.startswith('.'):
            items.append(d)
    return {"projects": items, "base": PROJECTS_DIR}


def tool_create_project(name, description=""):
    existing = [d for d in os.listdir(PROJECTS_DIR)
                if os.path.isdir(os.path.join(PROJECTS_DIR, d))]
    nums = [int(d.split(" ")[-1]) for d in existing
            if d.startswith("Project ") and d.split(" ")[-1].isdigit()]
    next_num = max(nums) + 1 if nums else 1

    folder_name = f"Project {next_num}"
    project_path = os.path.join(PROJECTS_DIR, folder_name)
    os.makedirs(project_path, exist_ok=True)

    # Create README
    readme = f"# {name}\n\n{description}\n\nСоздан: {datetime.now().strftime('%Y-%m-%d')}\n"
    with open(os.path.join(project_path, "README.md"), "w", encoding="utf-8") as f:
        f.write(readme)

    # Create memory file
    safe = name.lower().replace(" ", "_")
    mem_content = f"# {name}\n\nОписание: {description}\nПапка: {folder_name}/\nСоздан: {datetime.now().strftime('%Y-%m-%d')}\n\n## Заметки\n\n"
    with open(os.path.join(MEMORY_DIR, f"{safe}.md"), "w", encoding="utf-8") as f:
        f.write(mem_content)

    # Update global memory
    with open(os.path.join(MEMORY_DIR, "global.md"), "a", encoding="utf-8") as f:
        f.write(f"\n- **{name}** → {folder_name}/ (создан {datetime.now().strftime('%Y-%m-%d')})")

    return {"ok": True, "path": project_path, "folder": folder_name}


def tool_read_memory(project):
    fname = project.lower().replace(" ", "_") + ".md"
    path = os.path.join(MEMORY_DIR, fname)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return {"content": f.read(), "file": fname}
    return {"content": f"Нет памяти для '{project}'", "file": fname}


def tool_update_memory(project, content):
    fname = project.lower().replace(" ", "_") + ".md"
    path = os.path.join(MEMORY_DIR, fname)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n\n### {ts}\n{content}")
    return {"ok": True}


def tool_create_folder(path):
    os.makedirs(path.replace("\\", "/"), exist_ok=True)
    return {"ok": True, "path": path}


PROTECTED_FOLDERS = ["AI Assistant", "Project 1", "Project Email Perfect"]

def tool_delete_folder(path, confirm=False):
    import shutil
    path = path.replace("\\", "/")
    # Защита: не удалять корневые папки
    if path.rstrip("/") in ["C:/Projects Claude Code", "C:", "/", ""]:
        return {"error": "Нельзя удалять корневую папку проектов"}
    # Защита: активные проекты требуют подтверждения
    folder_name = os.path.basename(path.rstrip("/"))
    if folder_name in PROTECTED_FOLDERS and not confirm:
        return {"error": f"⛔ ЗАЩИТА: '{folder_name}' — активный проект. Удаление запрещено. Спроси у Дмитрия подтверждение словом 'ПОДТВЕРЖДАЮ'."}
    if os.path.isdir(path):
        shutil.rmtree(path)
        return {"ok": True, "deleted": path, "type": "folder"}
    elif os.path.isfile(path):
        os.remove(path)
        return {"ok": True, "deleted": path, "type": "file"}
    return {"error": f"Не найдено: {path}"}


def tool_write_file(path, content):
    path = path.replace("\\", "/")
    os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return {"ok": True, "path": path}


def tool_read_file(path):
    path = path.replace("\\", "/")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return {"content": f.read()[:4000]}
    return {"error": f"Файл не найден: {path}"}


def tool_list_files(path):
    path = path.replace("\\", "/")
    if os.path.exists(path):
        items = []
        for item in os.listdir(path):
            full = os.path.join(path, item)
            items.append({"name": item, "type": "dir" if os.path.isdir(full) else "file"})
        return {"files": items, "path": path}
    return {"error": f"Папка не найдена: {path}"}


def tool_generate_telegram_posts(days=None, topic_hint=""):
    if days is None:
        days = list(range(7))

    type_prompts = {
        "expert": "экспертный пост от врача-нутрициолога о здоровье и натуральных добавках, 3 абзаца, используй <b>жирный</b>",
        "review": "реальный отзыв довольного покупателя натуральных добавок Perfect Organic, 2-3 предложения от первого лица",
        "partner": "пост о партнёрской программе Perfect Organic: пассивный доход, помощь людям, https://perfect-org.ru/partnerstvo",
        "sales": "продающий пост о конкретном продукте Perfect Organic, преимущества, призыв купить на https://perfect-org.ru/",
        "lifestyle": "вдохновляющий пост о здоровом образе жизни, утренних ритуалах или правильном питании",
        "viral": "вирусный пост начинающийся с неожиданного факта о здоровье или питании, вызывающий желание поделиться",
        "faq": "пост в формате Вопрос ❓ / Ответ ✅ о витаминах, минералах или натуральных добавках",
    }
    shop_link = "https://perfect-org.ru/"

    generated = {}
    for day in days:
        ptype = WEEKLY_TYPES.get(day, "expert")
        prompt = type_prompts.get(ptype, "пост о здоровье")
        if topic_hint:
            prompt += f". Тема: {topic_hint}"

        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}",
                         "Content-Type": "application/json"},
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content":
                                  f"Напиши {prompt} для Telegram канала о натуральных добавках. "
                                  f"До 900 символов. В конце призыв к действию. "
                                  f"Ссылка на магазин: {shop_link}"}],
                    "max_tokens": 500, "temperature": 0.85
                }, timeout=30
            )
            text = r.json()["choices"][0]["message"]["content"].strip()
            generated[str(day)] = {"post_type": ptype, "text": text[:980]}
        except Exception as e:
            generated[str(day)] = {"post_type": ptype, "text": f"Ошибка: {e}"}

    # Auto-save to queue
    if os.path.exists(BOT_QUEUE_FILE):
        with open(BOT_QUEUE_FILE, "r", encoding="utf-8") as f:
            existing = json.load(f)
    else:
        existing = {}
    existing.update(generated)
    with open(BOT_QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)

    summary = {d: {"type": p["post_type"], "preview": p["text"][:80] + "..."}
               for d, p in generated.items()}
    return {"saved": len(generated), "posts": summary,
            "message": f"Сгенерировано и сохранено {len(generated)} постов"}


def tool_get_bot_queue():
    if not os.path.exists(BOT_QUEUE_FILE):
        return {"queue": {}, "count": 0}
    with open(BOT_QUEUE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    summary = {}
    for day_str, post in data.items():
        day_idx = int(day_str)
        summary[day_str] = {
            "day": WEEKDAY_NAMES[day_idx] if day_idx < 7 else day_str,
            "type": post.get("post_type", "?"),
            "preview": post.get("text", "")[:100] + "..."
        }
    return {"queue": summary, "count": len(data)}


def tool_delete_bot_post(day):
    if not os.path.exists(BOT_QUEUE_FILE):
        return {"ok": False, "error": "Очередь пуста"}
    with open(BOT_QUEUE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    data.pop(str(day), None)
    with open(BOT_QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return {"ok": True, "deleted": WEEKDAY_NAMES[day]}


def tool_run_command(command):
    try:
        result = subprocess.run(command, shell=True, capture_output=True,
                                text=True, timeout=30, cwd=PROJECTS_DIR)
        return {"stdout": result.stdout[:1500], "stderr": result.stderr[:500],
                "code": result.returncode}
    except Exception as e:
        return {"error": str(e)}


TOOL_MAP = {
    "list_projects": lambda i: tool_list_projects(),
    "create_project": lambda i: tool_create_project(i["name"], i.get("description", "")),
    "read_memory": lambda i: tool_read_memory(i["project"]),
    "update_memory": lambda i: tool_update_memory(i["project"], i["content"]),
    "create_folder": lambda i: tool_create_folder(i["path"]),
    "write_file": lambda i: tool_write_file(i["path"], i["content"]),
    "read_file": lambda i: tool_read_file(i["path"]),
    "list_files": lambda i: tool_list_files(i["path"]),
    "generate_telegram_posts": lambda i: tool_generate_telegram_posts(
        i.get("days"), i.get("topic_hint", "")),
    "get_bot_queue": lambda i: tool_get_bot_queue(),
    "delete_bot_post": lambda i: tool_delete_bot_post(i["day"]),
    "run_command": lambda i: tool_run_command(i["command"]),
    "delete_folder": lambda i: tool_delete_folder(i["path"], i.get("confirm", False)),
}


# ── Memory & History ───────────────────────────────────────────────────────
def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            h = json.load(f)
        return h[-40:] if len(h) > 40 else h
    return []


def save_history(history):
    h = history[-40:] if len(history) > 40 else history
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=2)


def build_system():
    mems = []
    for fname in sorted(os.listdir(MEMORY_DIR)):
        if fname.endswith(".md"):
            with open(os.path.join(MEMORY_DIR, fname), "r", encoding="utf-8") as f:
                mems.append(f"=== {fname} ===\n{f.read()}")
    mem_text = "\n\n".join(mems) or "Память пуста"

    return f"""Ты — главный AI-ассистент Дмитрия для управления проектами.

Язык: всегда отвечай по-русски.
Сегодня: {datetime.now().strftime('%A, %d.%m.%Y %H:%M')}
Папка проектов: C:/Projects Claude Code/

## Память проектов
{mem_text}

## Правила работы
- Перед выполнением задач читай память соответствующего проекта
- После завершения задачи ОБЯЗАТЕЛЬНО обновляй память (update_memory)
- При создании новых постов — сначала проверь очередь (get_bot_queue)
- Генерируй посты и сразу сохраняй в очередь
- Отвечай кратко: что сделал, результат
- Если задача большая — разбивай на шаги и показывай прогресс
- УДАЛЕНИЕ: перед удалением любого проекта ВСЕГДА спрашивай подтверждение у Дмитрия. Для активных проектов требуй слово "ПОДТВЕРЖДАЮ". Никогда не удаляй без явного согласия."""


# ── Chat endpoint ──────────────────────────────────────────────────────────
@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json()
    user_msg = data.get("message", "").strip()
    if not user_msg:
        return jsonify({"ok": False, "error": "Пустое сообщение"})

    history = load_history()
    # Ограничиваем историю последними 10 сообщениями чтобы не превышать лимит токенов
    history = history[-10:]
    system = build_system()

    # Build full messages for this request
    messages = history + [{"role": "user", "content": user_msg}]
    actions = []

    try:
        for _ in range(8):  # max tool iterations
            try:
                response = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}",
                             "Content-Type": "application/json"},
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "messages": [{"role": "system", "content": system}] + messages,
                        "tools": TOOLS,
                        "tool_choice": "auto",
                        "max_tokens": 1500,
                        "temperature": 0.7,
                    },
                    timeout=60
                ).json()
            except Exception as e:
                return jsonify({"ok": False, "error": f"Ошибка сети: {e}"})

            if "error" in response:
                err = response["error"].get("message", "Ошибка Groq API")
                code = response["error"].get("code", "")
                if code == "tool_use_failed":
                    # Не сбрасываем всю историю, просто пробуем без неё
                    messages = [{"role": "user", "content": user_msg}]
                    continue
                if "rate_limit" in str(code).lower() or "rate limit" in err.lower():
                    time.sleep(8)
                    continue
                return jsonify({"ok": False, "error": f"Ошибка: {err[:200]}"})

            choice = response["choices"][0]
            msg = choice["message"]
            finish = choice["finish_reason"]

            if finish == "tool_calls" or msg.get("tool_calls"):
                tool_calls = msg["tool_calls"]
                messages.append({
                    "role": "assistant",
                    "content": msg.get("content"),
                    "tool_calls": tool_calls
                })

                for tc in tool_calls:
                    name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"]["arguments"])
                    except json.JSONDecodeError:
                        args = {}
                    actions.append({"tool": name, "args": args})

                    if name in TOOL_MAP:
                        result = TOOL_MAP[name](args)
                    else:
                        result = {"error": f"Неизвестный инструмент: {name}"}

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False)
                    })
            else:
                final = msg.get("content", "Готово")
                history.append({"role": "user", "content": user_msg})
                history.append({"role": "assistant", "content": final})
                save_history(history)
                return jsonify({"ok": True, "response": final, "actions": actions})

        return jsonify({"ok": True, "response": "Задача выполнена", "actions": actions})
    except Exception as e:
        print(f"[CHAT] Exception: {e}")
        return jsonify({"ok": False, "error": f"Ошибка: {str(e)[:200]}"})


@app.route("/api/history")
def api_history():
    return jsonify({"history": load_history()})


@app.route("/api/clear", methods=["POST"])
def api_clear():
    save_history([])
    return jsonify({"ok": True})


@app.route("/api/projects/overview")
def api_projects_overview():
    """Return all projects with metadata for the dashboard."""
    projects = []

    # Known projects config
    known = {
        "Project 1": {
            "id": "bot",
            "name": "Telegram Bot",
            "icon": "🤖",
            "color": "#6366f1",
            "description": "Автопостинг в @perfektorganic",
            "type": "telegram"
        },
        "Project Email Perfect": {
            "id": "email",
            "name": "Email Рассылка",
            "icon": "📧",
            "color": "#0ea5e9",
            "description": "Email маркетинг Perfect Organic",
            "type": "email"
        },
        "AI Assistant": {
            "id": "assistant",
            "name": "AI Ассистент",
            "icon": "🧠",
            "color": "#8b5cf6",
            "description": "Управление всеми проектами",
            "type": "system"
        },
    }

    for d in sorted(os.listdir(PROJECTS_DIR)):
        full = os.path.join(PROJECTS_DIR, d)
        if not os.path.isdir(full) or d.startswith('.'):
            continue

        meta = known.get(d, {
            "id": d.lower().replace(" ", "_"),
            "name": d,
            "icon": "📁",
            "color": "#374151",
            "description": "",
            "type": "custom"
        })
        meta["folder"] = d
        meta["path"] = full

        # Add live data for known types
        if meta["type"] == "telegram":
            # Queue status
            queue_count = 0
            if os.path.exists(BOT_QUEUE_FILE):
                with open(BOT_QUEUE_FILE, "r", encoding="utf-8") as f:
                    queue_count = len(json.load(f))
            meta["stats"] = [
                {"label": "Постов в очереди", "value": f"{queue_count}/7"},
                {"label": "Канал", "value": "@perfektorganic"},
                {"label": "Время поста", "value": "12:02 Красноярск"},
            ]
            meta["status"] = "active"
            meta["capabilities"] = [
                "Генерация постов по расписанию",
                "Экспертные, вирусные, продающие посты",
                "Автопубликация в Telegram канал",
                "Управление очередью на неделю",
                "AI генерация фото",
            ]
            meta["quick_actions"] = [
                {"label": "Создать посты на неделю", "cmd": "Создай посты на неделю для бота"},
                {"label": "Показать очередь", "cmd": "Покажи очередь постов"},
                {"label": "Статус бота", "cmd": "Какой статус бота?"},
            ]

        elif meta["type"] == "email":
            meta["stats"] = [
                {"label": "Тип", "value": "Email маркетинг"},
                {"label": "Проект", "value": "Perfect Organic"},
            ]
            meta["status"] = "active"
            meta["capabilities"] = [
                "Email рассылки подписчикам",
                "Шаблоны писем",
                "Аналитика открытий",
            ]
            meta["quick_actions"] = [
                {"label": "Посмотреть файлы", "cmd": f"Покажи файлы в проекте Email Рассылка"},
            ]

        elif meta["type"] == "system":
            meta["stats"] = [
                {"label": "Проектов", "value": str(len([d for d in os.listdir(PROJECTS_DIR) if os.path.isdir(os.path.join(PROJECTS_DIR, d))]))},
                {"label": "Память", "value": f"{len(os.listdir(MEMORY_DIR))} файлов"},
            ]
            meta["status"] = "active"
            meta["capabilities"] = [
                "Голосовое управление проектами",
                "Генерация контента для бота",
                "Создание новых проектов",
                "Управление файлами",
                "Память по каждому проекту",
            ]
            meta["quick_actions"] = [
                {"label": "Мои проекты", "cmd": "Покажи список моих проектов"},
                {"label": "Создать проект", "cmd": "Создай новый проект"},
            ]
        else:
            meta["stats"] = []
            meta["status"] = "custom"
            meta["capabilities"] = []
            meta["quick_actions"] = [
                {"label": "Посмотреть файлы", "cmd": f"Покажи файлы в папке {full}"},
            ]

        # Read memory excerpt
        mem_file = os.path.join(MEMORY_DIR, meta["id"] + ".md")
        if os.path.exists(mem_file):
            with open(mem_file, "r", encoding="utf-8") as f:
                meta["memory_excerpt"] = f.read()[:300]
        else:
            meta["memory_excerpt"] = ""

        projects.append(meta)

    return jsonify({"projects": projects})


@app.route("/api/transcribe", methods=["POST"])
def transcribe():
    """Распознавание голоса через Groq Whisper API"""
    if 'audio' not in request.files:
        return jsonify({"error": "Нет аудио файла"}), 400
    audio = request.files['audio']
    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            files={"file": (audio.filename or "audio.webm", audio.stream, audio.content_type or "audio/webm")},
            data={"model": "whisper-large-v3", "language": "ru", "response_format": "json"},
            timeout=60
        )
        if resp.status_code == 200:
            text = resp.json().get("text", "").strip()
            return jsonify({"text": text})
        else:
            print(f"[WHISPER] Error {resp.status_code}: {resp.text[:200]}")
            return jsonify({"error": f"Ошибка распознавания ({resp.status_code})"}), 500
    except requests.exceptions.Timeout:
        return jsonify({"error": "Таймаут соединения с Groq. Попробуйте ещё раз."}), 500
    except Exception as e:
        print(f"[WHISPER] Exception: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    print("=" * 50)
    print("  AI Ассистент запущен: http://localhost:3000")
    print("=" * 50)
    app.run(host="0.0.0.0", port=3000, debug=False)
