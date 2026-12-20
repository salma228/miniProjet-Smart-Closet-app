from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash as _flash, send_from_directory, abort, jsonify)
from functools import wraps
from datetime import date
import calendar as pycal
import hmac
import os
import secrets
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), "src"))
import database
import email_utils
import recommender  # the file containing get_outfit_recommendation
import translations
import weather_labels
import ai_stylist
import vision

WEATHER_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "processed", "weather_en.csv")
app = Flask(__name__)


def _load_secret_key():
    """The key that signs login cookies: from the SECRET_KEY setting, or a random one saved in .secret_key."""
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app.secret_key = _load_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True     # scripts can't read the cookie
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"    # other sites can't send it along with their requests
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SECURE_COOKIES") == "1"   # https only (live site)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB uploads
database.initialize_db()


def flash(msg, category="message"):
    _flash(translations.t(msg, session.get("lang", "en")), category)


@app.context_processor
def inject_i18n():
    lang = session.get("lang", "en")
    return dict(t=lambda text, **kw: translations.t(text, lang, **kw),
                lang=lang, text_dir="rtl" if lang == "ar" else "ltr")


@app.route('/lang/<code>')
def set_lang(code):
    if code in translations.LANGS:
        session['lang'] = code
    return redirect(request.referrer or url_for('login'))


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


@app.context_processor
def inject_csrf():
    return dict(csrf_token=csrf_token)


@app.before_request
def csrf_protect():
    """Every form must carry the secret token of this browser, so other sites can't submit forms for you."""
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not hmac.compare_digest(sent, session.get("csrf_token", "")):
            abort(400)


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.errorhandler(400)
def bad_request(e):
    flash("Your session expired. Please try again.", "error")
    return redirect(url_for("login") if not session.get("logged_in") else url_for("dashboard"))


@app.errorhandler(413)
def too_large(e):
    flash("That file is too large (max 8 MB).", "error")
    return redirect(url_for("add_page") if session.get("logged_in") else url_for("login"))


def end_session():
    """Log out (keeps only language and theme)."""
    keep = {k: session[k] for k in ("lang", "dark_mode") if k in session}
    session.clear()
    session.update(keep)


def start_session(email, username):
    end_session()
    session.update(logged_in=True, email=email, username=username, stamp=database.get_stamp(email))


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        if not database.session_valid(session.get("email", ""), session.get("stamp", "")):
            end_session()      # password changed elsewhere, or the account was deleted
            flash("Your session expired. Please try again.", "error")
            return redirect(url_for("login"))
        return view(*a, **kw)
    return wrapped


# ---------- auth ----------
@app.route('/', methods=['GET', 'POST'])
def login():
    if session.get('logged_in'):
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        status, username, email = database.authenticate_user(
            request.form['login_input'], request.form['password'])
        if status == "ok":
            start_session(email, username)
            return redirect(url_for('dashboard'))
        flash("Too many attempts. Try again in a few minutes." if status == "locked"
              else "Incorrect email/username or password", "error")
    return render_template('login.html')


@app.route('/signup', methods=['POST'])
def signup():
    email = request.form['email'].strip().lower()
    username = request.form['username'].strip()
    success, message = database.register_user(email, username, request.form['password'])
    if success:
        start_session(email, username)
        flash("Welcome! Your account is ready.", "success")
        return redirect(url_for('dashboard'))
    flash(message, "error")
    return redirect(url_for('login'))


@app.route('/reset', methods=['POST'])
def reset():
    action = request.form.get('action')
    email = request.form.get('reset_email')
    if action == 'send_code':
        token = database.generate_reset_token(email or "")
        if token:
            email_utils.send_reset_email(email, token)
        # same answer whether or not the email exists, so strangers can't find out who has an account
        flash("If that email is registered, a code has been sent.", "success")
    elif action == 'reset_password':
        success, msg = database.reset_password(
            email, request.form.get('reset_code'), request.form.get('new_password'))
        flash(msg, "success" if success else "error")
    return redirect(url_for('login'))


# ---------- stylist (main page) ----------
def render_stylist(result=None, weather=None, temp=None):
    return render_template(
        'dashboard.html', result=result, weather=weather, temp=temp,
        weather_options=weather_labels.get_options(WEATHER_CSV),
        closet_count=len(database.get_closet(session['email'])),
        occasions=ai_stylist.OCCASION_LABELS, occ_names=dict(ai_stylist.OCCASION_LABELS),
        occasion=(result or {}).get('occasion'))


@app.route('/dashboard')
@login_required
def dashboard():
    return render_stylist()


@app.route('/recommend', methods=['POST'])
@login_required
def recommend():
    weather = request.form.get('weather')
    try:
        temp = float(request.form['temperature'])
    except (KeyError, ValueError):
        flash("Enter a valid temperature.", "error")
        return redirect(url_for('dashboard'))
    if not weather:
        flash("Pick the weather first.", "error")
        return redirect(url_for('dashboard'))
    temp = int(temp) if temp.is_integer() else temp
    occasion = request.form.get('occasion', 'casual')
    if occasion not in ai_stylist.DATASET_ACTIVITY:
        occasion = 'casual'
    result = recommender.get_outfit_recommendation(
        session['email'], weather_labels.to_dataset(weather), temp, occasion)
    if result.get("error"):
        flash(result["error"], "error")
        return redirect(url_for('dashboard'))
    saved = database.favorite_signatures(session['email'])
    for o in result['options']:                                  # is this exact outfit already a favourite?
        ids = [it['item_id'] for it in o['outfit'].values() if it]
        o['saved'] = bool(ids) and database.outfit_signature(ids) in saved
    result['city'] = request.form.get('city', '').strip()[:80]
    result['weather'] = weather  # show what the person picked
    result['occasion'] = occasion
    return render_stylist(result, weather, temp)


@app.route('/wear', methods=['POST'])
@login_required
def wear():
    ids = {c: request.form.get(f"{c.lower()}_id") for c in database.CATEGORIES}
    database.save_outfit(session['email'], request.form.get('weather'),
                         request.form.get('temperature'), ids)
    flash("Saved to your calendar.", "success")
    return redirect(url_for('calendar', m=date.today().strftime("%Y-%m"),
                            d=date.today().isoformat()))


# ---------- wardrobe / add ----------
@app.route('/wardrobe')
@login_required
def wardrobe():
    closet = database.get_closet(session['email']).to_dict('records')
    return render_template('wardrobe.html', closet=closet, categories=database.CATEGORIES,
                           type_labels=ai_stylist.TYPE_LABELS)


@app.route('/add')
@login_required
def add_page():
    return render_template('add_item.html', categories=database.CATEGORIES,
                           types=ai_stylist.TYPES, type_labels=ai_stylist.TYPE_LABELS)


@app.route('/closet/add', methods=['POST'])
@login_required
def closet_add():
    f = next((request.files[k] for k in ("image", "shot")
              if k in request.files and request.files[k].filename), None)
    category = request.form.get('category')
    item_type = request.form.get('type', '')
    if item_type not in ai_stylist.TYPES.get(category, []):
        item_type = ''
    ok, msg = database.add_item(session['email'], f, category, request.form.get('color', ''),
                                request.form.get('name', ''), item_type)
    flash(msg, "success" if ok else "error")
    return redirect(url_for('wardrobe' if ok else 'add_page'))


@app.route('/api/suggest', methods=['POST'])
@login_required
def api_suggest():
    """The AI looks at a photo and suggests a category and type (the person confirms)."""
    if not vision.available():
        return jsonify(suggestions=[], reason="unavailable")
    f = request.files.get('image')
    found = vision.suggest(f.read()) if f and f.filename else []
    lang = session.get('lang', 'en')
    out = []
    for s in found:
        label = translations.t(s['category'].title(), lang)
        if s['type']:
            label += ' · ' + translations.t(ai_stylist.TYPE_LABELS.get(s['type'], s['type']), lang)
        out.append({**s, 'label': label})
    return jsonify(suggestions=out, reason=None if out else "unsure")


@app.route('/edit/<item_id>', methods=['GET', 'POST'])
@login_required
def edit_item(item_id):
    closet = database.get_closet(session['email'])
    rows = closet[closet['item_id'] == item_id].to_dict('records')
    if not rows:
        abort(404)
    item = rows[0]
    if request.method == 'POST':
        category = request.form.get('category')
        item_type = request.form.get('type', '')
        if item_type not in ai_stylist.TYPES.get(category, []):
            item_type = ''
        ok, msg = database.update_item(session['email'], item_id, request.form.get('name', ''),
                                       category, request.form.get('color', ''), item_type)
        flash(msg, "success" if ok else "error")
        return redirect(url_for('wardrobe') if ok else url_for('edit_item', item_id=item_id))
    colors = ['black', 'white', 'beige', 'grey', 'navy', 'brown', 'red', 'pink', 'green', 'blue', 'purple', 'yellow']
    if item['color'] and item['color'] not in colors:
        colors.append(item['color'])                         # keep an older, free-text colour
    return render_template('edit_item.html', item=item, categories=database.CATEGORIES, colors=colors,
                           types=ai_stylist.TYPES, type_labels=ai_stylist.TYPE_LABELS,
                           current_type=ai_stylist.item_type(item, item['category']))


@app.route('/favorites')
@login_required
def favorites():
    return render_template('favorites.html', favs=database.get_favorite_outfits(session['email']))


@app.route('/favorites/remove/<fav_id>', methods=['POST'])
@login_required
def favorite_remove(fav_id):
    database.remove_favorite_outfit(session['email'], fav_id)
    return redirect(url_for('favorites'))


@app.route('/api/fav-outfit', methods=['POST'])
@login_required
def api_fav_outfit():
    ids = {c: request.form.get(f"{c.lower()}_id", "") for c in database.CATEGORIES}
    saved = database.toggle_favorite_outfit(session['email'], ids)
    return jsonify(saved=bool(saved), ok=saved is not None), (200 if saved is not None else 400)


@app.route('/api/pref', methods=['POST'])
@login_required
def api_pref():
    ok = database.set_pref(session['email'], request.form.get('item_id', ''),
                           request.form.get('pref', ''), request.form.get('value') == '1')
    return jsonify(ok=ok), (200 if ok else 400)


@app.route('/closet/delete/<item_id>', methods=['POST'])
@login_required
def closet_delete(item_id):
    database.delete_item(session['email'], item_id)
    flash("Piece removed.", "success")
    return redirect(url_for('wardrobe'))


# ---------- calendar ----------
@app.route('/calendar')
@login_required
def calendar():
    today = date.today()
    try:
        y, m = map(int, request.args.get('m', '').split('-'))
        date(y, m, 1)
    except ValueError:
        y, m = today.year, today.month
    history = database.get_history(session['email'])
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    sel = request.args.get('d')
    sel_parts = None
    try:
        if sel:
            d_ = date.fromisoformat(sel)
            sel_parts = (pycal.day_name[d_.weekday()], pycal.month_name[d_.month], d_.day)
    except ValueError:
        sel = None
    return render_template(
        'calendar.html', year=y, month=m, today=today.isoformat(),
        weeks=pycal.Calendar(firstweekday=0).monthdayscalendar(y, m),
        month_name=pycal.month_name[m], history=history,
        cur_m=f"{y:04d}-{m:02d}", prev_m=f"{py:04d}-{pm:02d}", next_m=f"{ny:04d}-{nm:02d}",
        sel=sel, sel_parts=sel_parts, sel_entry=history.get(sel) if sel else None)


# ---------- profile ----------
@app.route('/profile')
@login_required
def profile():
    return render_template('profile.html',
                           pieces=len(database.get_closet(session['email'])),
                           days_logged=len(database.get_history(session['email'])))


# ---------- misc ----------
@app.route('/profile/password', methods=['POST'])
@login_required
def change_password_view():
    new, confirm = request.form.get('new_password', ''), request.form.get('confirm_password', '')
    if new != confirm:
        flash("Passwords don't match.", "error")
        return redirect(url_for('profile'))
    ok, msg = database.change_password(session['email'], request.form.get('current_password', ''), new)
    if msg == database.LOCKED_MSG:
        end_session()
        flash(msg, "error")
        return redirect(url_for('login'))
    if ok:
        session['stamp'] = database.get_stamp(session['email'])    # stay logged in on this device
    flash(msg, "success" if ok else "error")
    return redirect(url_for('profile'))


@app.route('/profile/delete', methods=['POST'])
@login_required
def delete_account_view():
    if not request.form.get('confirm'):
        flash("Please confirm to delete your account.", "error")
        return redirect(url_for('profile'))
    ok, msg = database.delete_account(session['email'], request.form.get('password', ''))
    if ok or msg == database.LOCKED_MSG:
        end_session()
        flash(msg, "success" if ok else "error")
        return redirect(url_for('login'))
    flash(msg, "error")
    return redirect(url_for('profile'))


@app.route('/user_image/<filename>')
@login_required
def user_image(filename):
    owned = database.get_closet(session['email'])['image_path'].astype(str).values
    if filename not in owned:
        abort(404)
    return send_from_directory(database.images_dir, filename)


@app.route('/toggle_theme', methods=['POST'])
def toggle_theme():
    session['dark_mode'] = not session.get('dark_mode', False)
    return redirect(request.referrer or url_for('login'))


@app.route('/logout')
def logout():
    end_session()
    return redirect(url_for('login'))


if __name__ == '__main__':
    host = os.environ.get("HOST", "127.0.0.1")        # set HOST=0.0.0.0 to test from your phone
    app.run(host=host, debug=(host == "127.0.0.1"))   # debug mode only when it's just your own PC