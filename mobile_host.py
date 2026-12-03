"""Start the existing bot and mount its authenticated Android interface."""
import io
import json
import secrets
import threading
import time
from types import FunctionType
from pathlib import Path
from jinja2 import FileSystemLoader, ChoiceLoader

import requests
from flask import abort, make_response, redirect, render_template, request, send_file
import bot

app = bot.flask_app
app.jinja_loader = ChoiceLoader([FileSystemLoader(str(Path(__file__).with_name("templates"))), app.jinja_loader])
BASE = "/mobile"
SESSION_COOKIE = "mellat_mobile"
DASHBOARD = "https://uvpwvhmwuklqqmhgdorx.supabase.co/functions/v1/mellat-api/v1/dashboard"
sessions = {}
registry = threading.RLock()
MAX_FILE = bot.MAX_BACKUP_COMPRESSED_BYTES
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE + 1024 * 1024


class Conversation:
    def __init__(self, user, token):
        self.lock = threading.RLock()
        self.user = user
        self.token = token
        self.chat = -secrets.randbits(60) - 1
        self.expires = time.monotonic() + 900
        self.state = {"state": "LOGGED_IN"}
        self.menu = bot.get_keyboard(user["role"], user["is_super_admin"])
        self.messages = []
        self.files = {}
        self.nonce = secrets.token_urlsafe(24)

    def get(self, chat, default=None):
        assert chat == self.chat
        return self.state

    def set(self, chat, state):
        assert chat == self.chat
        self.state = state

    def update(self, chat, fields):
        assert chat == self.chat
        self.state.update(fields)

    def delete(self, chat):
        self.set(chat, {"state": "LOGGED_OUT"})


def identity(token):
    if not token or len(token) > 512:
        abort(401)
    try:
        response = requests.get(DASHBOARD, headers={"Authorization": "Bearer " + token}, timeout=12)
    except requests.RequestException:
        abort(503)
    if response.status_code != 200:
        abort(401 if response.status_code in (401, 403) else 503)
    return response.json()["user"]


def current():
    with registry:
        for key in list(sessions):
            if sessions[key].expires <= time.monotonic():
                del sessions[key]
        session = sessions.get(request.cookies.get(SESSION_COOKIE))
    if not session:
        abort(401)
    user = identity(session.token)
    if any(user.get(k) != session.user.get(k) for k in ("id","role","is_super_admin","branch_id")):
        abort(401)
    return session


class Immediate:
    def submit(self, func, *args, **kwargs):
        return func(*args, **kwargs)


class Reply:
    status_code = 200
    def __init__(self, payload=None, content=b""):
        self.payload = payload or {"ok": True, "result": {}}
        self.content = content
        self.headers = {"Content-Length": str(len(content))}
    def json(self):
        return self.payload
    def iter_content(self, chunk_size):
        for offset in range(0, len(self.content), chunk_size):
            yield self.content[offset:offset+chunk_size]
    def close(self):
        pass


class Transport:
    def __init__(self, session, upload):
        self.session = session
        self.upload = upload
    def post(self, url, **kwargs):
        data = kwargs.get("json") or kwargs.get("data") or {}
        if str(data.get("chat_id")) != str(self.session.chat):
            return bot.get_http_session().post(url, **kwargs)
        item = {"text": data.get("text") or data.get("caption") or ""}
        keyboard = data.get("reply_markup")
        if keyboard:
            self.session.menu = json.loads(keyboard) if isinstance(keyboard, str) else keyboard
        for kind, (name, raw, mime) in kwargs.get("files", {}).items():
            raw = raw.read() if hasattr(raw, "read") else raw
            key = secrets.token_urlsafe(18)
            self.session.files[key] = (name, bytes(raw), mime)
            item.update(file=key, image=kind=="photo")
        self.session.messages.append(item)
        return Reply()
    def get(self, url, **kwargs):
        if not self.upload:
            abort(400)
        if url.endswith("/getFile") and kwargs.get("params", {}).get("file_id") == "android-upload":
            return Reply({"ok":True,"result":{"file_path":"android-upload"}})
        if url.endswith("/android-upload"):
            return Reply(content=self.upload)
        abort(400)


def dispatch(session, text, upload):
    # Rebind function globals in an isolated namespace. Bot polling, scheduled
    # jobs and other sessions keep their original transport and state.
    scope = dict(vars(bot))
    for name, obj in vars(bot).items():
        if isinstance(obj, FunctionType) and obj.__globals__ is vars(bot):
            clone = FunctionType(obj.__code__, scope, name, obj.__defaults__, obj.__closure__)
            clone.__kwdefaults__ = obj.__kwdefaults__
            scope[name] = clone
    person = session.user
    def lookup(chat, with_status=False):
        if chat != session.chat:
            return bot.find_user_by_telegram_id(chat, with_status)
        row = (person["id"], person.get("employee_number",""), person["full_name"], person["role"],
               person["title"], person["branch_id"], person["branch"], person["is_super_admin"])
        return (row, True) if with_status else row
    transport = Transport(session, upload.read(MAX_FILE+1) if upload else None)
    if transport.upload and len(transport.upload)>MAX_FILE:
        abort(413)
    scope.update(user_states=session, executor=Immediate(), get_http_session=lambda:transport,
                 find_user_by_telegram_id=lookup)
    message = {"chat":{"id":session.chat,"type":"private"},"text":text}
    if upload:
        message["document"] = {"file_id":"android-upload","mime_type":upload.mimetype,"file_name":upload.filename}
    if session.state.get("state") in ("LOGGED_OUT","WAITING_FOR_EMP_NUM","WAITING_FOR_SUPER_ADMIN_PASSWORD"):
        abort(401)
    scope["handle_message"](message)


@app.after_request
def private_headers(response):
    if request.path.startswith(BASE+"/"):
        response.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                                 "Referrer-Policy":"no-referrer","X-Frame-Options":"DENY"})
    return response


@app.post(BASE+"/open")
def open_mobile():
    token = request.form.get("token", "")
    user = identity(token)
    key = secrets.token_urlsafe(32)
    with registry:
        for old in list(sessions):
            if sessions[old].expires <= time.monotonic() or sessions[old].token == token:
                del sessions[old]
        if len(sessions) >= 256:
            abort(503)
        sessions[key] = Conversation(user, token)
    response = make_response(redirect(BASE+"/menu",303))
    response.set_cookie(SESSION_COOKIE,key,max_age=900,secure=True,httponly=True,samesite="Strict",path=BASE+"/")
    return response


@app.get(BASE+"/menu")
def mobile_menu():
    session = current()
    with session.lock:
        return render_template("mobile_menu.html", s=session)


@app.post(BASE+"/command")
def mobile_command():
    session = current()
    with session.lock:
        if not secrets.compare_digest(request.form.get("nonce",""), session.nonce):
            return redirect(BASE+"/menu",303)
        session.nonce = secrets.token_urlsafe(24)
        text = request.form.get("choice") or request.form.get("text","").strip()
        if len(text)>4096:
            abort(400)
        upload = request.files.get("attachment")
        mode = session.state.get("state")
        if mode=="LOGGED_IN" and text not in [k["text"] for row in session.menu.get("keyboard",[]) for k in row]:
            abort(400)
        if upload and mode not in ("WAITING_FOR_ACTUAL_EXCEL_FILE","WAITING_FOR_RESTORE_FILE","WAITING_FOR_CAMPAIGN_MEDIA"):
            abort(400)
        session.messages.clear()
        session.files.clear()
        dispatch(session,text,upload)
        if session.state.get("state") == "LOGGED_OUT":
            with registry:
                sessions.pop(request.cookies.get(SESSION_COOKIE), None)
            response = make_response("از مرکز عملیات خارج شدید. با دکمهٔ بازگشت به اپ برگردید.")
            response.delete_cookie(SESSION_COOKIE,path=BASE+"/")
            return response
        return redirect(BASE+"/menu",303)


@app.get(BASE+"/files/<key>")
def mobile_file(key):
    session = current()
    with session.lock:
        entry = session.files.get(key)
        if not entry:
            abort(404)
        name, content, mime = entry
        return send_file(io.BytesIO(content), mimetype=mime, download_name=name,
                         as_attachment=mime!="image/png",max_age=0)


if __name__ == "__main__":
    bot.main()
