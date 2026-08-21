import os
import json
import pickle
import base64
import re
import hashlib
import time
import threading
from datetime import datetime, timedelta
from flask import Flask, render_template_string, request, redirect, url_for, session, flash
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

# ✅ সঠিক ইম্পোর্ট (python-telegram-bot 20.7 এর জন্য)
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ConversationHandler

# ============================= কনফিগারেশন =============================
BOT_TOKEN = os.getenv("BOT_TOKEN", "8611310082:AAFnUTRI0-kWlKcOyNylNoqCQkLedsulpgA")
OWNER_ID = int(os.getenv("OWNER_ID", 8961596390))
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
FLASK_SECRET = os.getenv("FLASK_SECRET", "".join([chr(hashlib.sha256(str(time.time()).encode()).hexdigest()[i]) for i in range(10, 20)]))
RAILWAY_PUBLIC_URL = os.getenv("RAILWAY_PUBLIC_URL", "http://localhost:5000")
REDIRECT_URI = f"{RAILWAY_PUBLIC_URL}/oauth2callback"

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
VERSION = "3.1.0"

os.makedirs('data', exist_ok=True)
os.makedirs('tokens', exist_ok=True)

ACCOUNTS_FILE = 'data/accounts.json'
LOGS_FILE = 'data/logs.json'
USERS_FILE = 'data/users.json'

# ============================= ডেটা হেল্পার =============================
def load_json(file):
    try:
        with open(file, 'r') as f:
            return json.load(f)
    except:
        return {}

def save_json(file, data):
    with open(file, 'w') as f:
        json.dump(data, f, indent=4)

def load_accounts():
    return load_json(ACCOUNTS_FILE)

def save_accounts(accounts):
    save_json(ACCOUNTS_FILE, accounts)

def load_logs():
    return load_json(LOGS_FILE)

def save_logs(logs):
    save_json(LOGS_FILE, logs)

def load_users():
    return load_json(USERS_FILE)

def save_users(users):
    save_json(USERS_FILE, users)

def add_log(action, user_id, email, status, details=""):
    logs = load_logs()
    logs.append({
        'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'action': action,
        'user_id': user_id,
        'email': email,
        'status': status,
        'details': details
    })
    if len(logs) > 500:
        logs = logs[-500:]
    save_logs(logs)

def get_user_emails(user_id):
    users = load_users()
    return users.get(str(user_id), {}).get('emails', [])

def add_user_email(user_id, email):
    users = load_users()
    if str(user_id) not in users:
        users[str(user_id)] = {'emails': []}
    if email not in users[str(user_id)]['emails']:
        users[str(user_id)]['emails'].append(email)
        save_users(users)
        return True
    return False

def remove_user_email(user_id, email):
    users = load_users()
    if str(user_id) in users and email in users[str(user_id)]['emails']:
        users[str(user_id)]['emails'].remove(email)
        save_users(users)
        return True
    return False

def is_owner(user_id):
    return user_id == OWNER_ID

# ============================= Gmail API =============================
def get_flow():
    return Flow.from_client_secrets_file('credentials.json', scopes=SCOPES, redirect_uri=REDIRECT_URI)

def save_credentials(email, creds):
    with open(f'tokens/token_{email}.pickle', 'wb') as f:
        pickle.dump(creds, f)

def get_service(email):
    token_file = f'tokens/token_{email}.pickle'
    if not os.path.exists(token_file):
        return None
    with open(token_file, 'rb') as f:
        creds = pickle.load(f)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(token_file, 'wb') as f:
            pickle.dump(creds, f)
    elif not creds or not creds.valid:
        return None
    return build('gmail', 'v1', credentials=creds)

def fetch_latest_otp(service, sender_filter=None, subject_keyword='OTP'):
    query = f'subject:{subject_keyword}'
    if sender_filter:
        query += f' from:{sender_filter}'
    try:
        result = service.users().messages().list(userId='me', q=query, maxResults=1).execute()
        messages = result.get('messages', [])
        if not messages:
            return None
        msg_id = messages[0]['id']
        msg = service.users().messages().get(userId='me', id=msg_id, format='full').execute()
        body = ""
        payload = msg.get('payload')
        if not payload:
            return None
        if 'parts' in payload:
            for part in payload['parts']:
                if part['mimeType'] == 'text/plain':
                    data = part['body'].get('data')
                    if data:
                        body = base64.urlsafe_b64decode(data).decode('utf-8')
                        break
        else:
            data = payload.get('body', {}).get('data')
            if data:
                body = base64.urlsafe_b64decode(data).decode('utf-8')
        otp_match = re.search(r'(?<!\d)\d{4,6}(?!\d)', body)
        if otp_match:
            return otp_match.group(0)
        return None
    except Exception as e:
        raise e

# ============================= Flask অ্যাডমিন প্যানেল =============================
flask_app = Flask(__name__)
flask_app.secret_key = FLASK_SECRET

# HTML টেমপ্লেট (সংক্ষিপ্ত কিন্তু কার্যকরী)
BASE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head><title>Gmail OTP Admin</title>
<style>
*{box-sizing:border-box;font-family:'Segoe UI',sans-serif;}
body{margin:0;padding:20px;background:#f0f2f5;transition:0.3s;}
body.dark{background:#0d1117;color:#c9d1d9;}
.container{max-width:1300px;margin:auto;}
.card{background:white;padding:20px;border-radius:12px;box-shadow:0 4px 12px rgba(0,0,0,0.08);margin-bottom:20px;}
.dark .card{background:#161b22;border:1px solid #30363d;}
.header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;}
.btn{display:inline-block;padding:8px 18px;margin:4px;border-radius:6px;text-decoration:none;font-weight:600;border:none;cursor:pointer;font-size:14px;}
.btn-primary{background:#1f6feb;color:white;}
.btn-danger{background:#da3633;color:white;}
.btn-success{background:#238636;color:white;}
.btn-warning{background:#d29922;color:black;}
.otp-code{font-size:28px;font-weight:bold;color:#f0883e;}
table{width:100%;border-collapse:collapse;}
th,td{padding:12px;border:1px solid #ddd;text-align:left;}
.dark th,.dark td{border-color:#30363d;}
th{background:#1f6feb;color:white;}
.toggle-btn{background:#30363d;color:white;border:none;padding:8px 15px;border-radius:20px;cursor:pointer;}
</style>
</head>
<body>
<div class="container">
<div class="header">
<h1>📧 Gmail OTP Admin v3</h1>
<div>
<button class="toggle-btn" onclick="toggleDark()">🌙/☀️</button>
<a href="/logout" class="btn btn-danger">Logout</a>
</div>
</div>
<hr>
{% block content %}{% endblock %}
</div>
<script>
function toggleDark(){document.body.classList.toggle('dark');localStorage.setItem('theme',document.body.classList.contains('dark')?'dark':'light');}
window.onload=function(){if(localStorage.getItem('theme')==='dark'){document.body.classList.add('dark');}}
</script>
</body>
</html>
"""

LOGIN_PAGE = """
<!DOCTYPE html>
<html><head><title>Admin Login</title>
<style>body{font-family:Arial;background:#f4f4f4;display:flex;justify-content:center;align-items:center;height:100vh;}.card{background:white;padding:30px;border-radius:8px;box-shadow:0 4px 8px rgba(0,0,0,0.2);width:300px;}input{width:100%;padding:10px;margin:10px 0;border:1px solid #ccc;border-radius:4px;}button{width:100%;padding:10px;background:#1f6feb;color:white;border:none;border-radius:4px;cursor:pointer;}</style>
</head><body><div class="card"><h2>🔐 Admin Login</h2><form method="POST"><input type="password" name="password" placeholder="Enter password" required><button type="submit">Login</button></form></div></body></html>
"""

DASHBOARD_PAGE = """
{% extends "base" %}
{% block content %}
<div class="card">
<a href="/add" class="btn btn-primary">➕ Add Account</a>
<a href="/logs" class="btn btn-warning">📜 Logs</a>
<a href="/stats" class="btn btn-primary">📊 Stats</a>
</div>
<div class="card"><h2>📋 Accounts</h2>
<table><tr><th>Email</th><th>OTP</th><th>Last Fetch</th><th>Status</th><th>Actions</th></tr>
{% for email, data in accounts.items() %}
<tr><td>{{ email }}</td><td class="otp-code">{{ data.otp or '⏳' }}</td><td>{{ data.last_fetch or 'Never' }}</td><td>{% if data.authorized %}✅ Authorized{% else %}⏳ Pending{% endif %}</td><td><a href="/refresh/{{ email }}" class="btn btn-success">🔄</a><a href="/delete/{{ email }}" class="btn btn-danger" onclick="return confirm('Delete?')">🗑️</a></td></tr>
{% endfor %}</table></div>
<div class="card"><h3>🕒 Recent Activity</h3>
{% for log in logs %}<div>[{{ log.time }}] {{ log.action }} - {{ log.email }} ({{ log.status }})</div>{% endfor %}</div>
{% endblock %}
"""

ADD_ACCOUNT_PAGE = """
{% extends "base" %}
{% block content %}
<div class="card" style="max-width:500px;margin:auto;">
<h2>➕ Add Gmail</h2>
<form method="POST"><input type="email" name="email" placeholder="example@gmail.com" required><button type="submit" class="btn btn-primary" style="width:100%;">Authorize</button></form>
<a href="/">← Back</a>
</div>
{% endblock %}
"""

LOGS_PAGE = """
{% extends "base" %}
{% block content %}
<div class="card"><h2>📜 Full Logs</h2><a href="/">← Back</a>
<table><tr><th>Time</th><th>Action</th><th>User</th><th>Email</th><th>Status</th><th>Details</th></tr>
{% for log in logs %}<tr><td>{{ log.time }}</td><td>{{ log.action }}</td><td>{{ log.user_id }}</td><td>{{ log.email }}</td><td>{{ log.status }}</td><td>{{ log.details }}</td></tr>{% endfor %}</table></div>
{% endblock %}
"""

STATS_PAGE = """
{% extends "base" %}
{% block content %}
<div class="card"><h2>📊 Stats</h2>
<ul><li>Total Accounts: {{ total_accounts }}</li><li>Authorized: {{ auth_accounts }}</li><li>Total Users: {{ total_users }}</li><li>Total Logs: {{ total_logs }}</li><li>Uptime: {{ uptime }}</li><li>Version: {{ version }}</li></ul>
<a href="/">← Back</a></div>
{% endblock %}
"""

def admin_required(func):
    def wrapper(*args, **kwargs):
        if not session.get('logged_in'):
            return redirect(url_for('login'))
        return func(*args, **kwargs)
    wrapper.__name__ = func.__name__
    return wrapper

@flask_app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        if request.form.get('password') == ADMIN_PASSWORD:
            session['logged_in'] = True
            return redirect(url_for('dashboard'))
        else:
            return "❌ Wrong password!", 401
    return render_template_string(LOGIN_PAGE)

@flask_app.route('/logout')
def logout():
    session.pop('logged_in', None)
    return redirect(url_for('login'))

@flask_app.route('/')
@admin_required
def dashboard():
    accounts = load_accounts()
    logs = load_logs()[-20:]
    return render_template_string(DASHBOARD_PAGE, accounts=accounts, logs=logs)

@flask_app.route('/add', methods=['GET', 'POST'])
@admin_required
def add_account():
    if request.method == 'POST':
        email = request.form.get('email').strip()
        if email:
            accounts = load_accounts()
            if email not in accounts:
                accounts[email] = {'otp': 'Pending', 'last_fetch': None, 'authorized': False, 'added_on': datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
                save_accounts(accounts)
                add_log('ADD', 'admin', email, 'Initiated', 'Web')
                session['oauth_email'] = email
                flow = get_flow()
                auth_url, state = flow.authorization_url(prompt='consent', access_type='offline')
                return redirect(auth_url)
            else:
                flash('Email exists')
    return render_template_string(ADD_ACCOUNT_PAGE)

@flask_app.route('/oauth2callback')
def oauth2callback():
    email = session.get('oauth_email')
    if not email:
        return "Session expired!", 400
    try:
        flow = get_flow()
        flow.fetch_token(authorization_response=request.url)
        creds = flow.credentials
        save_credentials(email, creds)
        service = get_service(email)
        if service:
            otp = fetch_latest_otp(service)
            accounts = load_accounts()
            if email in accounts:
                accounts[email]['otp'] = otp if otp else 'No OTP'
                accounts[email]['last_fetch'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                accounts[email]['authorized'] = True
                save_accounts(accounts)
                add_log('AUTH', 'admin', email, 'Success', f'OTP: {otp}')
        return redirect(url_for('dashboard'))
    except Exception as e:
        add_log('AUTH', 'admin', email, 'Error', str(e))
        return f"Error: {str(e)}", 400

@flask_app.route('/refresh/<email>')
@admin_required
def refresh_otp(email):
    accounts = load_accounts()
    if email not in accounts:
        return "Not found", 404
    try:
        service = get_service(email)
        if not service:
            accounts[email]['otp'] = 'Re-authorize'
            save_accounts(accounts)
            return redirect(url_for('dashboard'))
        otp = fetch_latest_otp(service)
        accounts[email]['otp'] = otp or 'No OTP'
        accounts[email]['last_fetch'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        save_accounts(accounts)
        add_log('REFRESH', 'admin', email, 'Success', f'OTP: {otp}')
    except Exception as e:
        accounts[email]['otp'] = 'Error'
        save_accounts(accounts)
        add_log('REFRESH', 'admin', email, 'Error', str(e))
    return redirect(url_for('dashboard'))

@flask_app.route('/delete/<email>')
@admin_required
def delete_account(email):
    accounts = load_accounts()
    if email in accounts:
        del accounts[email]
        save_accounts(accounts)
        token_file = f'tokens/token_{email}.pickle'
        if os.path.exists(token_file):
            os.remove(token_file)
        add_log('DELETE', 'admin', email, 'Success', 'Web')
    return redirect(url_for('dashboard'))

@flask_app.route('/logs')
@admin_required
def view_logs():
    logs = load_logs()
    return render_template_string(LOGS_PAGE, logs=logs)

@flask_app.route('/stats')
@admin_required
def stats():
    accounts = load_accounts()
    users = load_users()
    logs = load_logs()
    return render_template_string(STATS_PAGE, total_accounts=len(accounts), auth_accounts=sum(1 for a in accounts.values() if a.get('authorized')), total_users=len(users), total_logs=len(logs), uptime=str(timedelta(seconds=int(time.time() - start_time))).split('.')[0], version=VERSION)

# ============================= টেলিগ্রাম বট =============================
application = ApplicationBuilder().token(BOT_TOKEN).build()

def main_menu(user_id):
    keyboard = []
    if is_owner(user_id):
        keyboard.append([InlineKeyboardButton("👑 Admin Panel", url=f"{RAILWAY_PUBLIC_URL}/")])
        keyboard.append([InlineKeyboardButton("📊 Stats", callback_data="stats")])
    keyboard.append([InlineKeyboardButton("📥 Check OTP", callback_data="check_otp")])
    keyboard.append([InlineKeyboardButton("➕ Add Email", callback_data="add_email")])
    keyboard.append([InlineKeyboardButton("📋 My Emails", callback_data="my_emails")])
    keyboard.append([InlineKeyboardButton("🗑️ Remove Email", callback_data="remove_email")])
    keyboard.append([InlineKeyboardButton("🔄 Refresh All", callback_data="refresh_all")])
    keyboard.append([InlineKeyboardButton("ℹ️ Help", callback_data="help")])
    return InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text(
        f"👋 **Welcome to Gmail OTP Bot v{VERSION}**\n\n"
        f"Add your email, authorize, and get OTP instantly.\n"
        f"🌐 Web: {RAILWAY_PUBLIC_URL}\n"
        f"🔑 Password: `{ADMIN_PASSWORD}`",
        reply_markup=main_menu(user_id),
        parse_mode="Markdown"
    )
    add_log('START', user_id, 'N/A', 'Success', '')

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "check_otp":
        emails = get_user_emails(user_id)
        if not emails:
            await query.edit_message_text("📭 No emails added.", reply_markup=main_menu(user_id))
            return
        response = "📥 **Your OTPs:**\n\n"
        for email in emails:
            service = get_service(email)
            if not service:
                response += f"❌ {email}: Not authorized.\n"
                continue
            otp = fetch_latest_otp(service)
            response += f"📧 {email} → `{otp if otp else 'No OTP'}`\n"
        await query.edit_message_text(response, reply_markup=main_menu(user_id), parse_mode="Markdown")

    elif data == "add_email":
        await query.edit_message_text(
            "✏️ Send me your email address.\nExample: `your@gmail.com`",
            reply_markup=main_menu(user_id),
            parse_mode="Markdown"
        )
        context.user_data['waiting_email'] = True

    elif data == "my_emails":
        emails = get_user_emails(user_id)
        if not emails:
            await query.edit_message_text("📭 No emails found.", reply_markup=main_menu(user_id))
        else:
            await query.edit_message_text("📋 Your emails:\n\n" + "\n".join([f"• {e}" for e in emails]), reply_markup=main_menu(user_id))

    elif data == "remove_email":
        emails = get_user_emails(user_id)
        if not emails:
            await query.edit_message_text("📭 No emails to remove.", reply_markup=main_menu(user_id))
            return
        keyboard = [[InlineKeyboardButton(f"🗑️ {e}", callback_data=f"remove_{e}")] for e in emails]
        keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="main_menu")])
        await query.edit_message_text("Select email to remove:", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("remove_"):
        email = data.replace("remove_", "")
        if remove_user_email(user_id, email):
            await query.edit_message_text(f"✅ {email} removed.", reply_markup=main_menu(user_id))
            add_log('REMOVE', user_id, email, 'Success', '')
        else:
            await query.edit_message_text(f"❌ Failed.", reply_markup=main_menu(user_id))

    elif data == "refresh_all":
        emails = get_user_emails(user_id)
        if not emails:
            await query.edit_message_text("📭 No emails.", reply_markup=main_menu(user_id))
            return
        response = "🔄 **Refreshing...**\n\n"
        for email in emails:
            service = get_service(email)
            if not service:
                response += f"❌ {email}: Not authorized.\n"
                continue
            otp = fetch_latest_otp(service)
            response += f"✅ {email} → `{otp if otp else 'No OTP'}`\n"
        await query.edit_message_text(response, reply_markup=main_menu(user_id), parse_mode="Markdown")

    elif data == "stats" and is_owner(user_id):
        accounts = load_accounts()
        users = load_users()
        logs = load_logs()
        await query.edit_message_text(
            f"📊 **Stats**\n\n"
            f"Users: {len(users)}\n"
            f"Accounts: {len(accounts)}\n"
            f"Authorized: {sum(1 for a in accounts.values() if a.get('authorized'))}\n"
            f"Logs: {len(logs)}\n"
            f"Version: {VERSION}",
            reply_markup=main_menu(user_id),
            parse_mode="Markdown"
        )

    elif data == "help":
        await query.edit_message_text(
            f"ℹ️ **Help**\n\n"
            f"1. Add email using 'Add Email'\n"
            f"2. Authorize via Google link\n"
            f"3. Use 'Check OTP' to get code\n"
            f"🌐 Web Admin: {RAILWAY_PUBLIC_URL}",
            reply_markup=main_menu(user_id),
            parse_mode="Markdown"
        )

    elif data == "main_menu":
        await query.edit_message_text("Main Menu:", reply_markup=main_menu(user_id))

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.user_data.get('waiting_email'):
        email = update.message.text.strip()
        if re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            if add_user_email(user_id, email):
                add_log('ADD', user_id, email, 'Initiated', 'User added')
                await update.message.reply_text(f"✅ {email} added!\nNow authorize:", reply_markup=main_menu(user_id))
                # অথরাইজেশন লিংক
                session['oauth_email'] = email
                flow = get_flow()
                auth_url, state = flow.authorization_url(prompt='consent', access_type='offline')
                await update.message.reply_text(f"🔗 Authorize: {auth_url}")
            else:
                await update.message.reply_text(f"⚠️ {email} already exists.", reply_markup=main_menu(user_id))
        else:
            await update.message.reply_text("❌ Invalid email format.", reply_markup=main_menu(user_id))
        context.user_data['waiting_email'] = False
    else:
        await update.message.reply_text("Use /start or buttons.", reply_markup=main_menu(user_id))

application.add_handler(CommandHandler("start", start))
application.add_handler(CallbackQueryHandler(button_handler))
application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

# ============================= মেইন লঞ্চার =============================
start_time = time.time()

def run_flask():
    port = int(os.getenv('PORT', 5000))
    flask_app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)

def run_bot():
    application.run_polling()

if __name__ == "__main__":
    print(f"🚀 Gmail OTP Bot v{VERSION} starting...")
    print(f"🌐 Web: {RAILWAY_PUBLIC_URL}")
    print(f"🔑 Password: {ADMIN_PASSWORD}")
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    time.sleep(2)
    run_bot()