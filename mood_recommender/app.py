from flask import Flask, render_template, request, redirect, url_for
from flask_bcrypt import Bcrypt
from flask_login import (
    LoginManager, UserMixin, login_user, login_required,
    logout_user, current_user
)
import requests
import sqlite3

app = Flask(__name__)
app.secret_key = "supersecretkey"   # change this to something safe
bcrypt = Bcrypt(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

# ----------------------------
# USER SETUP (in-memory for demo)
# ----------------------------
users = {}  # {email: User}

class User(UserMixin):
    def __init__(self, id, email, password):
        self.id = id
        self.email = email
        self.password = password

@login_manager.user_loader
def load_user(user_id):
    return users.get(user_id)

# ----------------------------
# DB (SQLite) for SAVED ITEMS
# ----------------------------
DB_PATH = "data.db"

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS saved_items (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT NOT NULL,
               item_type TEXT NOT NULL,
               title TEXT NOT NULL,
               url TEXT,
               poster TEXT,
               meta TEXT
           )"""
    )
    conn.commit()
    conn.close()

init_db()

# ----------------------------
# API KEYS
# ----------------------------
TMDB_KEY = "b91652e95b52429d9ecd6e8719b2249d"   # replace with your real key

# ----------------------------
# HELPERS: MOVIES, SONGS, BOOKS
# ----------------------------
def get_movies(genres):
    url = (
        "https://api.themoviedb.org/3/discover/movie"
        f"?api_key={TMDB_KEY}"
        f"&with_genres={','.join(map(str, genres))}"
        "&sort_by=vote_average.desc&vote_count.gte=200&language=en-US"
    )
    r = requests.get(url).json()
    movies = []
    for m in r.get("results", [])[:8]:
        movies.append({
            "title": m.get("title", "Untitled"),
            "year": (m.get("release_date") or "—")[:4],
            "rating": m.get("vote_average", 0),
            "poster": f"https://image.tmdb.org/t/p/w300{m['poster_path']}" if m.get("poster_path") else None,
            "url": f"https://www.themoviedb.org/movie/{m.get('id')}"
        })
    return movies

def get_songs(keyword):
    """Fetch songs from iTunes API"""
    url = f"https://itunes.apple.com/search?term={keyword}&media=music&limit=5"
    try:
        r = requests.get(url).json()
    except Exception:
        return []
    results = []
    for s in r.get("results", []):
        results.append({
            "title": s.get("trackName", "Unknown"),
            "artist": s.get("artistName", "Unknown"),
            "url": s.get("previewUrl") or s.get("trackViewUrl")
        })
    return results

def get_books(keyword):
    """Fetch books from Google Books API"""
    url = f"https://www.googleapis.com/books/v1/volumes?q={keyword}&maxResults=5"
    try:
        r = requests.get(url).json()
    except Exception:
        return []
    results = []
    for item in r.get("items", []):
        info = item.get("volumeInfo", {})
        results.append({
            "title": info.get("title", "Unknown"),
            "authors": ", ".join(info.get("authors", ["Unknown"])),
            "thumbnail": info.get("imageLinks", {}).get("thumbnail"),
            "url": info.get("infoLink")
        })
    return results

# ----------------------------
# ROUTES: AUTH
# ----------------------------
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        if email in users:
            return render_template("signup.html", error="User already exists.")
        password_hash = bcrypt.generate_password_hash(request.form["password"]).decode("utf-8")
        user = User(id=email, email=email, password=password_hash)
        users[email] = user
        return redirect(url_for("login"))
    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        user = users.get(email)
        if user and bcrypt.check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for("home"))
        return render_template("login.html", error="Invalid credentials.")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

# ----------------------------
# ROUTES: HOME / RECOMMENDER
# ----------------------------
MOOD_MAP = {
    "😊 Happy":   {"keyword": "Happy",   "genres": [35, 10751, 16]},
    "😢 Sad":     {"keyword": "Sad",     "genres": [18]},
    "🤩 Excited": {"keyword": "Excited", "genres": [28, 12, 878]},
    "😌 Relaxed": {"keyword": "Relaxed", "genres": [10402, 14]},
    "💖 Romantic":{"keyword": "Romantic","genres": [10749, 18]},
}

@app.route("/", methods=["GET", "POST"])
@login_required
def home():
    if request.method == "POST":
        # This is the emoji label, e.g. "😊 Happy"
        selected_label = request.form["mood"]

        choice = MOOD_MAP[selected_label]   # {'keyword': 'Happy', 'genres': [...]}

        movies = get_movies(choice["genres"])       # 🎬 by genre
        songs  = get_songs(choice["keyword"])       # 🎵 by keyword
        books  = get_books(choice["keyword"])       # 📚 by keyword

        return render_template(
            "index.html",
            moods=MOOD_MAP,                 # pass the dict
            selected_mood=selected_label,   # keep the emoji label selected in UI
            movies=movies,
            songs=songs,
            books=books,
            user=current_user
        )

    return render_template("index.html", moods=MOOD_MAP, user=current_user)

# ----------------------------
# ROUTES: SAVE / VIEW / DELETE
# ----------------------------
@app.route("/save", methods=["POST"])
@login_required
def save_item():
    item_type = request.form.get("item_type")
    title     = request.form.get("title")
    url       = request.form.get("url", "")
    poster    = request.form.get("poster", "")
    meta      = request.form.get("meta", "")

    if not title or not item_type:
        return redirect(url_for("home"))

    conn = get_db()
    conn.execute(
        "INSERT INTO saved_items (user_id, item_type, title, url, poster, meta) VALUES (?, ?, ?, ?, ?, ?)",
        (current_user.id, item_type, title, url, poster, meta)
    )
    conn.commit()
    conn.close()
    return redirect(url_for("saved"))

@app.route("/saved")
@login_required
def saved():
    conn = get_db()
    cur = conn.execute(
        "SELECT id, item_type, title, url, poster, meta FROM saved_items WHERE user_id = ? ORDER BY id DESC",
        (current_user.id,)
    )
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    movies = [r for r in rows if r["item_type"] == "movie"]
    songs  = [r for r in rows if r["item_type"] == "song"]
    books  = [r for r in rows if r["item_type"] == "book"]

    return render_template("saved.html", movies=movies, songs=songs, books=books, user=current_user)

@app.route("/delete", methods=["POST"])
@login_required
def delete_item():
    item_id = request.form.get("id")
    if item_id:
        conn = get_db()
        conn.execute("DELETE FROM saved_items WHERE id = ? AND user_id = ?", (item_id, current_user.id))
        conn.commit()
        conn.close()
    return redirect(url_for("saved"))

# ----------------------------
if __name__ == "__main__":
    app.run(debug=True)
