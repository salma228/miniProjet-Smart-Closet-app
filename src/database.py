import os
import uuid
import hmac
import hashlib
import secrets
import pandas as pd
from PIL import Image, ImageOps
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash

CATEGORIES = ["TOP", "BOTTOM", "DRESS", "OUTER", "FOOTWEAR", "HIJAB"]

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
data_dir = os.path.join(base_dir, "data")
images_dir = os.path.join(data_dir, "user_images")
users_csv = os.path.join(data_dir, "users.csv")

# ---- security settings ----
MIN_PASSWORD = 8          # shortest allowed password
MAX_FAILED_LOGINS = 5     # wrong passwords before the account is locked
LOCK_MINUTES = 10         # how long the lock lasts
MAX_RESET_TRIES = 5       # wrong reset codes before the code is cancelled
TIME_FMT = "%Y-%m-%d %H:%M:%S"
LOCKED_MSG = "Too many attempts. Try again in a few minutes."
BAD_PASSWORD_MSG = "Current password is incorrect."
USER_COLUMNS = ["email", "username", "password_hash", "reset_token", "token_expiry",
                "failed_logins", "locked_until", "reset_attempts", "session_stamp"]


def initialize_db():
    os.makedirs(images_dir, exist_ok=True)
    if not os.path.exists(users_csv) or os.path.getsize(users_csv) == 0:
        pd.DataFrame(columns=USER_COLUMNS).to_csv(users_csv, index=False)
        return
    df = pd.read_csv(users_csv, dtype=str, keep_default_na=False)
    missing = [c for c in USER_COLUMNS if c not in df.columns]
    if missing:                                   # older files get the new columns
        for c in missing:
            df[c] = ""
        df.to_csv(users_csv, index=False)


def _users():
    initialize_db()
    return pd.read_csv(users_csv, dtype=str, keep_default_na=False)


def _save_users(df):
    df.to_csv(users_csv, index=False)


def _row(df, email):
    """Index of the user with this email, or None."""
    hits = df.index[df["email"].str.lower() == email.strip().lower()]
    return hits[0] if len(hits) else None


def _expired(timestamp):
    try:
        return datetime.now() > datetime.strptime(timestamp, TIME_FMT)
    except ValueError:
        return True


# ---- passwords: salted + slow hashing (the old accounts are upgraded when they log in) ----
def hash_password(password):
    return generate_password_hash(password, method="pbkdf2:sha256")


_DUMMY_HASH = hash_password("dummy-password")      # used so unknown accounts cost the same time


def _is_legacy(stored):
    """Old accounts used a plain SHA-256: exactly 64 hex characters."""
    return len(stored) == 64 and all(c in "0123456789abcdef" for c in stored.lower())


def verify_password(stored, password):
    if _is_legacy(stored):
        return hmac.compare_digest(stored.lower(), hashlib.sha256(password.encode()).hexdigest())
    return check_password_hash(stored, password)


def register_user(email, username, password):
    df = _users()
    email = email.strip().lower()
    username = username.strip()
    if "@" not in email or "." not in email.split("@")[-1]:
        return False, "Enter a valid email address."
    if not username:
        return False, "Pick a username"
    if len(password) < MIN_PASSWORD:
        return False, "Password must be at least 8 characters."
    if email in df["email"].str.lower().values:
        return False, "Email already registered."
    if username.lower() in df["username"].str.lower().values:
        return False, "Username already taken."
    row = {c: "" for c in USER_COLUMNS}
    row.update(email=email, username=username, password_hash=hash_password(password),
               session_stamp=_new_stamp())
    _save_users(pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    return True, "Account created successfully!"


def _new_stamp():
    return secrets.token_hex(8)


def _is_locked(df, i):
    return bool(df.at[i, "locked_until"]) and not _expired(df.at[i, "locked_until"])


def _record_failure(df, i):
    """Count a wrong password; lock the account after too many."""
    fails = int(df.at[i, "failed_logins"] or 0) + 1
    if fails >= MAX_FAILED_LOGINS:
        df.at[i, "locked_until"] = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).strftime(TIME_FMT)
        fails = 0
    df.at[i, "failed_logins"] = str(fails)


def authenticate_user(login_input, password):
    """Returns (status, username, email) where status is 'ok', 'bad' or 'locked'."""
    df = _users()
    li = login_input.strip().lower()
    hits = df.index[(df["email"].str.lower() == li) | (df["username"].str.lower() == li)]
    if not len(hits):
        check_password_hash(_DUMMY_HASH, password)     # same work as a real check
        return "bad", None, None
    i = hits[0]
    if _is_locked(df, i):
        return "locked", None, None
    if verify_password(df.at[i, "password_hash"], password):
        if _is_legacy(df.at[i, "password_hash"]):
            df.at[i, "password_hash"] = hash_password(password)   # upgrade old account
        df.at[i, "failed_logins"] = ""
        df.at[i, "locked_until"] = ""
        _save_users(df)
        return "ok", df.at[i, "username"], df.at[i, "email"]
    _record_failure(df, i)
    _save_users(df)
    return "bad", None, None


# ---- sessions: a login stops working when the password changes or the account is deleted ----
_stamp_cache = {"key": None, "map": {}}


def get_stamp(email):
    """The account's session stamp (created on first use for older accounts)."""
    df = _users()
    i = _row(df, email)
    if i is None:
        return None
    if not df.at[i, "session_stamp"]:
        df.at[i, "session_stamp"] = _new_stamp()
        _save_users(df)
    return df.at[i, "session_stamp"]


def session_valid(email, stamp):
    try:
        st = os.stat(users_csv)
    except OSError:
        return False
    key = (st.st_mtime_ns, st.st_size)
    if _stamp_cache["key"] != key:                       # re-read the file only when it changed
        df = _users()
        _stamp_cache["map"] = {e.lower(): s for e, s in zip(df["email"], df["session_stamp"])}
        _stamp_cache["key"] = key
    stored = _stamp_cache["map"].get((email or "").lower())
    return bool(stored and stamp) and hmac.compare_digest(stored, stamp)


def change_password(email, current_password, new_password):
    df = _users()
    i = _row(df, email)
    if i is None:
        return False, BAD_PASSWORD_MSG
    if _is_locked(df, i):
        return False, LOCKED_MSG
    if not verify_password(df.at[i, "password_hash"], current_password):
        _record_failure(df, i)
        _save_users(df)
        return False, LOCKED_MSG if _is_locked(df, i) else BAD_PASSWORD_MSG
    if len(new_password) < MIN_PASSWORD:
        return False, "Password must be at least 8 characters."
    if verify_password(df.at[i, "password_hash"], new_password):
        return False, "New password must be different from the current one."
    df.at[i, "password_hash"] = hash_password(new_password)
    df.at[i, "failed_logins"] = ""
    df.at[i, "locked_until"] = ""
    df.at[i, "session_stamp"] = _new_stamp()            # logs out every other device
    _save_users(df)
    return True, "Password changed."


def delete_account(email, password):
    """Deletes the account, the wardrobe, the history and every photo."""
    df = _users()
    i = _row(df, email)
    if i is None:
        return False, BAD_PASSWORD_MSG
    if _is_locked(df, i):
        return False, LOCKED_MSG
    if not verify_password(df.at[i, "password_hash"], password):
        _record_failure(df, i)
        _save_users(df)
        return False, LOCKED_MSG if _is_locked(df, i) else BAD_PASSWORD_MSG
    closet_csv, history_csv = _user_paths(email)
    if os.path.exists(closet_csv):
        photos = pd.read_csv(closet_csv, dtype=str, keep_default_na=False).get("image_path", [])
        for name in photos:
            path = os.path.join(images_dir, os.path.basename(name))
            if name and os.path.exists(path):
                os.remove(path)
        os.remove(closet_csv)
    if os.path.exists(history_csv):
        os.remove(history_csv)
    if os.path.exists(_fav_path(email)):
        os.remove(_fav_path(email))
    _save_users(df.drop(index=i))
    return True, "Your account has been deleted."


# ---- password reset ----
def generate_reset_token(email):
    """Returns a new 6-digit code, or None (unknown email, or a code was sent less than a minute ago)."""
    df = _users()
    i = _row(df, email)
    if i is None:
        return None
    old = df.at[i, "token_expiry"]
    if old and not _expired(old):
        issued = datetime.strptime(old, TIME_FMT) - timedelta(minutes=15)
        if datetime.now() - issued < timedelta(minutes=1):
            return None
    token = f"{secrets.randbelow(10**6):06d}"                       # unpredictable, unlike random
    df.at[i, "reset_token"] = generate_password_hash(token, method="pbkdf2:sha256")   # only a hash is stored
    df.at[i, "token_expiry"] = (datetime.now() + timedelta(minutes=15)).strftime(TIME_FMT)
    df.at[i, "reset_attempts"] = "0"
    _save_users(df)
    return token


def reset_password(email, token, new_password):
    generic = (False, "Invalid or expired code.")     # never says which part was wrong
    if len(new_password or "") < MIN_PASSWORD:
        return False, "Password must be at least 8 characters."
    df = _users()
    i = _row(df, email or "")
    if i is None:
        return generic
    stored = df.at[i, "reset_token"]
    tries = int(df.at[i, "reset_attempts"] or 0)
    if not stored or _expired(df.at[i, "token_expiry"]) or tries >= MAX_RESET_TRIES:
        return generic
    if not check_password_hash(stored, (token or "").strip()):
        tries += 1
        df.at[i, "reset_attempts"] = str(tries)
        if tries >= MAX_RESET_TRIES:                   # too many guesses: cancel the code
            df.at[i, "reset_token"] = ""
        _save_users(df)
        return generic
    for col in ("reset_token", "token_expiry", "reset_attempts", "failed_logins", "locked_until"):
        df.at[i, col] = ""
    df.at[i, "session_stamp"] = _new_stamp()          # logs out every other device
    df.at[i, "password_hash"] = hash_password(new_password)
    _save_users(df)
    return True, "Password reset successfully! You can now log in."


def _user_paths(email):
    safe_email = "".join(x for x in email if x.isalnum())
    return (os.path.join(data_dir, f"closet_{safe_email}.csv"),
            os.path.join(data_dir, f"history_{safe_email}.csv"))


def get_user_files(email):
    closet_csv, history_csv = _user_paths(email)

    if not os.path.exists(closet_csv):
        pd.DataFrame(columns=["item_id", "image_path", "category", "color", "name", "date_added"]).to_csv(closet_csv, index=False)
    if not os.path.exists(history_csv):
        pd.DataFrame(columns=["date", "weather", "temperature", "top_id", "bottom_id", "dress_id", "outer_id", "footwear_id", "hijab_id"]).to_csv(history_csv, index=False)
    return closet_csv, history_csv


# ---- wardrobe and history ----
def get_closet(email):
    closet_csv, _ = get_user_files(email)
    df = pd.read_csv(closet_csv, dtype=str)
    for col in ("type", "favorite", "blocked"):      # older pieces don't have these columns yet
        if col not in df.columns:
            df[col] = ""
    return df.fillna("")


def add_item(email, file, category, color, name, item_type=""):
    if file is None or not file.filename:
        return False, "Choose a photo first."
    if category not in CATEGORIES:
        return False, "Pick a valid category."
    try:
        img = ImageOps.exif_transpose(Image.open(file.stream)).convert("RGB")
    except Exception:
        return False, "That file isn't a readable image."
    img.thumbnail((800, 800))
    item_id = uuid.uuid4().hex[:8]
    filename = f"{item_id}.jpg"
    img.save(os.path.join(images_dir, filename), "JPEG", quality=85)

    closet_csv, _ = get_user_files(email)
    df = pd.read_csv(closet_csv, dtype=str)
    row = {"item_id": item_id, "image_path": filename, "category": category,
           "color": color.strip().lower(), "name": name.strip(), "type": item_type, "favorite": "", "blocked": "",
           "date_added": datetime.now().strftime("%Y-%m-%d")}
    pd.concat([df, pd.DataFrame([row])], ignore_index=True).to_csv(closet_csv, index=False)
    return True, "Added to your closet."


def set_pref(email, item_id, pref, value):
    """Mark a piece as a favourite, or hide it from the stylist. Returns False if it isn't yours."""
    if pref not in ("favorite", "blocked"):
        return False
    closet_csv, _ = get_user_files(email)
    df = pd.read_csv(closet_csv, dtype=str, keep_default_na=False)
    for col in ("favorite", "blocked"):
        if col not in df.columns:
            df[col] = ""
    hit = df["item_id"] == str(item_id)
    if not hit.any():
        return False
    df.loc[hit, pref] = "1" if value else ""
    df.to_csv(closet_csv, index=False)
    return True


def update_item(email, item_id, name, category, color, item_type=""):
    """Change the name, category, colour or type of a piece."""
    if category not in CATEGORIES:
        return False, "Pick a valid category."
    name, color = name.strip(), color.strip().lower()
    if not name or not color:
        return False, "Please fill in the name and color."
    closet_csv, _ = get_user_files(email)
    df = pd.read_csv(closet_csv, dtype=str, keep_default_na=False)
    for col in ("type", "favorite", "blocked"):
        if col not in df.columns:
            df[col] = ""
    hit = df["item_id"] == str(item_id)
    if not hit.any():
        return False, "Piece not found."
    for col, value in (("name", name), ("category", category), ("color", color), ("type", item_type)):
        df.loc[hit, col] = value
    df.to_csv(closet_csv, index=False)
    return True, "Changes saved."


def delete_item(email, item_id):
    closet_csv, _ = get_user_files(email)
    df = pd.read_csv(closet_csv, dtype=str)
    gone = df[df["item_id"].astype(str) == str(item_id)]
    for p in gone["image_path"].astype(str):
        path = os.path.join(images_dir, p)
        if os.path.exists(path):
            os.remove(path)
    df[df["item_id"].astype(str) != str(item_id)].to_csv(closet_csv, index=False)


# ---- favourite outfits ----
# Stored in "closet_outfits_<email>.csv" so the existing .gitignore rule  data/closet_*.csv  already covers it.
FAV_COLUMNS = ["fav_id", "created", "sig"] + [f"{c.lower()}_id" for c in CATEGORIES]
FAV_ORDER = ["HIJAB", "OUTER", "DRESS", "TOP", "BOTTOM", "FOOTWEAR"]


def _fav_path(email):
    safe = "".join(x for x in email if x.isalnum())
    return os.path.join(data_dir, f"closet_outfits_{safe}.csv")


def _read_favs(email):
    path = _fav_path(email)
    if not os.path.exists(path):
        return pd.DataFrame(columns=FAV_COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for c in FAV_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    return df


def outfit_signature(ids):
    return "|".join(sorted(i for i in ids if i))


def favorite_signatures(email):
    return set(_read_favs(email)["sig"])


def toggle_favorite_outfit(email, ids):
    """ids: {'TOP': id, ...}. Saves the outfit, or removes it if it was already saved. Returns True/False/None."""
    own = set(get_closet(email)["item_id"])
    ids = {c: i for c, i in ids.items() if c in CATEGORIES and i in own}     # only this person's pieces
    if not ids:
        return None
    sig = outfit_signature(ids.values())
    df = _read_favs(email)
    if (df["sig"] == sig).any():
        df[df["sig"] != sig].to_csv(_fav_path(email), index=False)
        return False
    row = {c: "" for c in FAV_COLUMNS}
    row.update(fav_id=uuid.uuid4().hex[:8], created=datetime.now().strftime("%Y-%m-%d"), sig=sig)
    row.update({f"{c.lower()}_id": i for c, i in ids.items()})
    pd.concat([df, pd.DataFrame([row])], ignore_index=True).to_csv(_fav_path(email), index=False)
    return True


def get_favorite_outfits(email):
    closet = get_closet(email).drop_duplicates("item_id").set_index("item_id")
    out = []
    for _, r in _read_favs(email).iterrows():
        items = []
        for cat in FAV_ORDER:
            iid = r.get(f"{cat.lower()}_id", "")
            if iid and iid in closet.index:                  # pieces you deleted are skipped
                it = closet.loc[iid]
                items.append({"category": cat, "item_id": iid, "name": it["name"], "image_path": it["image_path"]})
        if items:
            out.append({"fav_id": r["fav_id"], "created": r["created"], "items": items})
    return out


def remove_favorite_outfit(email, fav_id):
    df = _read_favs(email)
    df[df["fav_id"] != str(fav_id)].to_csv(_fav_path(email), index=False)


def get_items_worn_last_3_days(email):
    _, history_csv = get_user_files(email)
    df = pd.read_csv(history_csv, dtype=str)
    if df.empty:
        return []
    cutoff = datetime.now() - timedelta(days=3)
    recent = df[pd.to_datetime(df["date"]) >= cutoff]
    id_cols = [c for c in df.columns if c.endswith("_id")]
    return [str(v) for v in recent[id_cols].values.ravel() if pd.notna(v)]


def save_outfit(email, weather, temperature, ids):
    _, history_csv = get_user_files(email)
    df = pd.read_csv(history_csv, dtype=str)
    row = {"date": datetime.now().strftime("%Y-%m-%d"), "weather": weather,
           "temperature": temperature}
    for cat in CATEGORIES:
        row[f"{cat.lower()}_id"] = ids.get(cat)
    pd.concat([df, pd.DataFrame([row])], ignore_index=True).to_csv(history_csv, index=False)



def get_history(email):
    """Returns {'YYYY-MM-DD': {'weather', 'temperature', 'items': [...]}} (last entry per day wins)."""
    closet = get_closet(email).drop_duplicates("item_id").set_index("item_id")
    _, history_csv = get_user_files(email)
    df = pd.read_csv(history_csv, dtype=str, keep_default_na=False)
    order = ["HIJAB", "OUTER", "DRESS", "TOP", "BOTTOM", "FOOTWEAR"]
    out = {}
    for _, r in df.iterrows():
        items = []
        for cat in order:
            iid = r.get(f"{cat.lower()}_id")
            if pd.notna(iid) and iid in closet.index:
                it = closet.loc[iid]
                items.append({"category": cat, "name": it["name"], "color": it["color"],
                              "image_path": it["image_path"]})
        out[str(r["date"])[:10]] = {"weather": r["weather"],
                                    "temperature": r["temperature"], "items": items}
    return out