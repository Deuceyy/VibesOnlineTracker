"""
Vibes TCG Tracker - Community Edition
Full-featured web app with user accounts, public decklists, and stats sharing
"""

from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
import json
import os
import csv
import io
import zipfile
import uuid
from datetime import datetime, timedelta
from collections import Counter

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "vibes-tracker-secret-key-change-in-production")

# Configuration
DB_FILE = os.environ.get("DB_PATH", "vibes_tracker.sqlite")

# ─────────────────────────────────────────────────────────────────────────────
# Database Helpers
# ─────────────────────────────────────────────────────────────────────────────

def get_db():
    """Get database connection with row factory"""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Initialize database schema"""
    conn = get_db()
    
    # Users table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT,
            created_at TEXT,
            last_login TEXT
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_username ON users(username);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_email ON users(email);")
    
    # Matches table (simplified for BO1)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS matches(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            date_time TEXT,
            my_deck_id INTEGER,
            my_deck_name TEXT,
            opp_name TEXT,
            opp_deck TEXT,
            opp_deck_canon TEXT,
            result_match INTEGER,
            on_play_start INTEGER,
            notes TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (my_deck_id) REFERENCES decklists(id)
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_user ON matches(user_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dt ON matches(date_time);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_deck ON matches(my_deck_id);")
    
    # Decklists table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS decklists(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            deck_name TEXT NOT NULL,
            counts TEXT NOT NULL,
            created_at TEXT,
            updated_at TEXT,
            notes TEXT,
            share_id TEXT UNIQUE,
            is_public INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_deck_user ON decklists(user_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_share ON decklists(share_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_public ON decklists(is_public);")
    
    # Opponent history table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS opponent_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            opp_name TEXT NOT NULL,
            opp_deck TEXT NOT NULL,
            times_seen INTEGER DEFAULT 1,
            last_seen TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id),
            UNIQUE(user_id, opp_name, opp_deck)
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_opp_user ON opponent_history(user_id, opp_name);")
    
    # Deck colors
    conn.execute("""
        CREATE TABLE IF NOT EXISTS deck_colors(
            user_id INTEGER NOT NULL,
            deck_name TEXT NOT NULL,
            color TEXT NOT NULL,
            PRIMARY KEY (user_id, deck_name),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    
    # Taxonomy
    conn.execute("""
        CREATE TABLE IF NOT EXISTS taxonomy(
            user_id INTEGER PRIMARY KEY,
            data TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    
    conn.commit()
    conn.close()

def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M")

# ─────────────────────────────────────────────────────────────────────────────
# Authentication
# ─────────────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            if request.is_json:
                return jsonify({"error": "Login required"}), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function

def get_current_user():
    if 'user_id' not in session:
        return None
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    conn.close()
    return dict(user) if user else None

# ─────────────────────────────────────────────────────────────────────────────
# Card Data (static mapping for display)
# ─────────────────────────────────────────────────────────────────────────────

# Card type/color mapping for visual display
CARD_DATA = {
    # Penguins (cost, type, color)
    "LilMoonlight": {"cost": 1, "type": "penguin", "color": "purple"},
    "LilWithBalloon": {"cost": 2, "type": "penguin", "color": "purple"},
    "LilSinger": {"cost": 3, "type": "penguin", "color": "purple"},
    "LilWaker": {"cost": 3, "type": "penguin", "color": "purple"},
    "PeaceOutPenguin": {"cost": 3, "type": "penguin", "color": "purple"},
    "PopcornPenguin": {"cost": 3, "type": "penguin", "color": "purple"},
    "LilBellyacher": {"cost": 4, "type": "penguin", "color": "purple"},
    "TheWardenOfWind": {"cost": 4, "type": "penguin", "color": "purple"},
    "SamanthaFeathersPopIdol": {"cost": 4, "type": "penguin", "color": "red"},
    "LilLookout": {"cost": 4, "type": "penguin", "color": "purple"},
    "LilIntrovert": {"cost": 5, "type": "penguin", "color": "purple"},
    "LilWhosDownBad": {"cost": 5, "type": "penguin", "color": "purple"},
    "LilZoomer": {"cost": 6, "type": "penguin", "color": "purple"},
    "BashfulSwordsmanPenguin": {"cost": 3, "type": "penguin", "color": "red"},
    "TinaWhoTears": {"cost": 1, "type": "penguin", "color": "red"},
    "SerenePenguin": {"cost": 2, "type": "penguin", "color": "purple"},
    # Relics
    "LayerALasagna": {"cost": 2, "type": "relic", "color": "red"},
    "SunburnaPenguin": {"cost": 2, "type": "relic", "color": "red"},
    "HeadsIWinTailsYouLose": {"cost": 1, "type": "relic", "color": "red"},
    "PotionCommotion": {"cost": 3, "type": "relic", "color": "purple"},
    "InspiringStory": {"cost": 5, "type": "relic", "color": "purple"},
    "Colosseum": {"cost": 9, "type": "relic", "color": "purple"},
    "LeaningTower": {"cost": 5, "type": "relic", "color": "purple"},
}

def get_card_info(card_name):
    """Get card info or generate defaults"""
    if card_name in CARD_DATA:
        return CARD_DATA[card_name]
    # Default for unknown cards
    return {"cost": 0, "type": "unknown", "color": "gray"}

def format_card_name(name):
    """Convert camelCase to readable format"""
    import re
    return re.sub(r'([A-Z])', r' \1', name).strip()

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Pages
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    user = get_current_user()
    return render_template("log.html", user=user, page="log")

@app.route("/search")
def search_page():
    user = get_current_user()
    return render_template("search.html", user=user, page="search")

@app.route("/stats")
def stats_page():
    user = get_current_user()
    return render_template("stats.html", user=user, page="stats")

@app.route("/decks")
def my_decks_page():
    user = get_current_user()
    return render_template("my_decks.html", user=user, page="decks")

@app.route("/browse")
def browse_page():
    user = get_current_user()
    return render_template("browse.html", user=user, page="browse")

@app.route("/deck/<share_id>")
def view_shared_deck(share_id):
    return render_template("shared_deck.html", share_id=share_id)

@app.route("/user/<username>")
def user_profile(username):
    return render_template("user_profile.html", username=username)

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Auth API
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.json
    username = data.get("username", "").strip().lower()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    display_name = data.get("display_name", "").strip() or username
    
    if not username or not email or not password:
        return jsonify({"error": "All fields required"}), 400
    
    if len(username) < 3:
        return jsonify({"error": "Username must be at least 3 characters"}), 400
    
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400
    
    conn = get_db()
    
    # Check if username or email exists
    existing = conn.execute(
        "SELECT id FROM users WHERE username = ? OR email = ?",
        (username, email)
    ).fetchone()
    
    if existing:
        conn.close()
        return jsonify({"error": "Username or email already exists"}), 400
    
    # Create user
    now = now_iso()
    conn.execute("""
        INSERT INTO users (username, email, password_hash, display_name, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (username, email, generate_password_hash(password), display_name, now))
    conn.commit()
    
    user_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    
    session['user_id'] = user_id
    return jsonify({"success": True, "user_id": user_id})

@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.json
    username = data.get("username", "").strip().lower()
    password = data.get("password", "")
    
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ? OR email = ?",
        (username, username)
    ).fetchone()
    
    if not user or not check_password_hash(user["password_hash"], password):
        conn.close()
        return jsonify({"error": "Invalid credentials"}), 401
    
    # Update last login
    conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_iso(), user["id"]))
    conn.commit()
    conn.close()
    
    session['user_id'] = user["id"]
    return jsonify({"success": True, "user": {"id": user["id"], "username": user["username"]}})

@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.pop('user_id', None)
    return jsonify({"success": True})

@app.route("/api/auth/me")
def get_me():
    user = get_current_user()
    if not user:
        return jsonify({"user": None})
    return jsonify({"user": {
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "email": user["email"]
    }})

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Match API
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/matches", methods=["GET"])
@login_required
def get_matches():
    user_id = session['user_id']
    conn = get_db()
    
    query = """
        SELECT m.*, d.deck_name as deck_display_name
        FROM matches m
        LEFT JOIN decklists d ON m.my_deck_id = d.id
        WHERE m.user_id = ?
    """
    params = [user_id]
    
    # Apply filters
    if request.args.get("date_from"):
        query += " AND m.date_time >= ?"
        params.append(request.args.get("date_from") + " 00:00")
    if request.args.get("date_to"):
        query += " AND m.date_time <= ?"
        params.append(request.args.get("date_to") + " 23:59")
    if request.args.get("my_deck_id"):
        query += " AND m.my_deck_id = ?"
        params.append(request.args.get("my_deck_id"))
    if request.args.get("opp_deck"):
        query += " AND (m.opp_deck LIKE ? OR m.opp_deck_canon LIKE ?)"
        params.extend([f"%{request.args.get('opp_deck')}%"] * 2)
    if request.args.get("opp_name"):
        query += " AND m.opp_name LIKE ?"
        params.append(f"%{request.args.get('opp_name')}%")
    if request.args.get("result") in ("Win", "Loss"):
        query += " AND m.result_match = ?"
        params.append(1 if request.args.get("result") == "Win" else 0)
    if request.args.get("start") in ("OTP", "OTD"):
        query += " AND m.on_play_start = ?"
        params.append(1 if request.args.get("start") == "OTP" else 0)
    
    query += " ORDER BY m.date_time DESC, m.id DESC"
    
    rows = conn.execute(query, params).fetchall()
    conn.close()
    
    return jsonify([dict(row) for row in rows])

@app.route("/api/matches", methods=["POST"])
@login_required
def add_match():
    user_id = session['user_id']
    data = request.json
    
    opp_name = data.get("opp_name", "").strip()
    opp_deck = data.get("opp_deck", "").strip()
    
    conn = get_db()
    
    # Get deck name if deck_id provided
    my_deck_name = ""
    if data.get("my_deck_id"):
        deck = conn.execute("SELECT deck_name FROM decklists WHERE id = ? AND user_id = ?", 
                           (data["my_deck_id"], user_id)).fetchone()
        if deck:
            my_deck_name = deck["deck_name"]
    
    conn.execute("""
        INSERT INTO matches (user_id, date_time, my_deck_id, my_deck_name, opp_name, 
                           opp_deck, opp_deck_canon, result_match, on_play_start, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        data.get("date_time", now_iso()),
        data.get("my_deck_id"),
        my_deck_name,
        opp_name,
        opp_deck,
        opp_deck,  # Could add taxonomy lookup here
        1 if data.get("result_match") else 0,
        data.get("on_play_start"),
        data.get("notes", "")
    ))
    
    # Update opponent history
    if opp_name and opp_deck:
        conn.execute("""
            INSERT INTO opponent_history (user_id, opp_name, opp_deck, times_seen, last_seen)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(user_id, opp_name, opp_deck) DO UPDATE SET
                times_seen = times_seen + 1,
                last_seen = excluded.last_seen
        """, (user_id, opp_name, opp_deck, now_iso()))
    
    conn.commit()
    match_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    
    return jsonify({"success": True, "id": match_id})

@app.route("/api/matches/<int:match_id>", methods=["PUT"])
@login_required
def update_match(match_id):
    user_id = session['user_id']
    data = request.json
    
    conn = get_db()
    
    # Get deck name if deck_id provided
    my_deck_name = ""
    if data.get("my_deck_id"):
        deck = conn.execute("SELECT deck_name FROM decklists WHERE id = ? AND user_id = ?", 
                           (data["my_deck_id"], user_id)).fetchone()
        if deck:
            my_deck_name = deck["deck_name"]
    
    conn.execute("""
        UPDATE matches SET 
            date_time = ?, my_deck_id = ?, my_deck_name = ?, opp_name = ?, 
            opp_deck = ?, opp_deck_canon = ?, result_match = ?, 
            on_play_start = ?, notes = ?
        WHERE id = ? AND user_id = ?
    """, (
        data.get("date_time"),
        data.get("my_deck_id"),
        my_deck_name,
        data.get("opp_name", ""),
        data.get("opp_deck", ""),
        data.get("opp_deck", ""),
        1 if data.get("result_match") else 0,
        data.get("on_play_start"),
        data.get("notes", ""),
        match_id,
        user_id
    ))
    conn.commit()
    conn.close()
    
    return jsonify({"success": True})

@app.route("/api/matches/<int:match_id>", methods=["DELETE"])
@login_required
def delete_match(match_id):
    user_id = session['user_id']
    conn = get_db()
    conn.execute("DELETE FROM matches WHERE id = ? AND user_id = ?", (match_id, user_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Opponent History
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/opponent/<opp_name>/decks")
@login_required
def get_opponent_decks(opp_name):
    """Get decks an opponent has played"""
    user_id = session['user_id']
    conn = get_db()
    
    rows = conn.execute("""
        SELECT opp_deck, times_seen, last_seen
        FROM opponent_history
        WHERE user_id = ? AND LOWER(opp_name) = LOWER(?)
        ORDER BY times_seen DESC
    """, (user_id, opp_name)).fetchall()
    conn.close()
    
    return jsonify([dict(row) for row in rows])

@app.route("/api/opponents")
@login_required
def get_opponents():
    """Get all opponents"""
    user_id = session['user_id']
    conn = get_db()
    
    rows = conn.execute("""
        SELECT DISTINCT opp_name FROM matches 
        WHERE user_id = ? AND opp_name IS NOT NULL AND TRIM(opp_name) <> ''
        ORDER BY LOWER(opp_name)
    """, (user_id,)).fetchall()
    conn.close()
    
    return jsonify([row[0] for row in rows])

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Stats API
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/stats")
@login_required
def get_stats():
    user_id = session['user_id']
    conn = get_db()
    
    query = "SELECT * FROM matches WHERE user_id = ?"
    params = [user_id]
    
    if request.args.get("my_deck_id"):
        query += " AND my_deck_id = ?"
        params.append(request.args.get("my_deck_id"))
    
    if request.args.get("date_from"):
        query += " AND date_time >= ?"
        params.append(request.args.get("date_from") + " 00:00")
    
    if request.args.get("date_to"):
        query += " AND date_time <= ?"
        params.append(request.args.get("date_to") + " 23:59")
    
    rows = conn.execute(query, params).fetchall()
    conn.close()
    
    total = len(rows)
    wins = sum(1 for r in rows if r["result_match"] == 1)
    losses = total - wins
    
    otp_matches = [r for r in rows if r["on_play_start"] == 1]
    otd_matches = [r for r in rows if r["on_play_start"] == 0]
    otp_wins = sum(1 for r in otp_matches if r["result_match"] == 1)
    otd_wins = sum(1 for r in otd_matches if r["result_match"] == 1)
    
    # Matchup breakdown
    matchups = {}
    for r in rows:
        opp = r["opp_deck_canon"] or r["opp_deck"] or "Unknown"
        if opp not in matchups:
            matchups[opp] = {"wins": 0, "losses": 0}
        if r["result_match"] == 1:
            matchups[opp]["wins"] += 1
        else:
            matchups[opp]["losses"] += 1
    
    sorted_matchups = sorted(
        [{"deck": k, **v} for k, v in matchups.items()],
        key=lambda x: x["wins"] + x["losses"],
        reverse=True
    )
    
    return jsonify({
        "total": total,
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / total * 100, 1) if total > 0 else 0,
        "otp_total": len(otp_matches),
        "otp_wins": otp_wins,
        "otp_rate": round(otp_wins / len(otp_matches) * 100, 1) if otp_matches else 0,
        "otd_total": len(otd_matches),
        "otd_wins": otd_wins,
        "otd_rate": round(otd_wins / len(otd_matches) * 100, 1) if otd_matches else 0,
        "matchups": sorted_matchups
    })

@app.route("/api/session")
@login_required
def get_session_info():
    user_id = session['user_id']
    today = datetime.now().strftime("%Y-%m-%d")
    conn = get_db()
    rows = conn.execute("""
        SELECT * FROM matches 
        WHERE user_id = ? AND date_time >= ?
        ORDER BY date_time DESC, id DESC
    """, (user_id, today + " 00:00")).fetchall()
    conn.close()
    
    matches = [dict(row) for row in rows]
    wins = sum(1 for m in matches if m["result_match"] == 1)
    
    return jsonify({
        "matches": matches,
        "total": len(matches),
        "wins": wins,
        "losses": len(matches) - wins,
        "win_rate": round(wins / len(matches) * 100, 1) if matches else 0
    })

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Decklists API
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/decks", methods=["GET"])
@login_required
def get_decklists():
    user_id = session['user_id']
    conn = get_db()
    rows = conn.execute("""
        SELECT * FROM decklists WHERE user_id = ? ORDER BY created_at DESC
    """, (user_id,)).fetchall()
    conn.close()
    
    result = []
    for row in rows:
        deck = dict(row)
        deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
        result.append(deck)
    
    return jsonify(result)

@app.route("/api/decks/dropdown")
@login_required
def get_decks_dropdown():
    """Get simple list of decks for dropdown"""
    user_id = session['user_id']
    conn = get_db()
    rows = conn.execute("""
        SELECT id, deck_name FROM decklists WHERE user_id = ? ORDER BY deck_name
    """, (user_id,)).fetchall()
    conn.close()
    return jsonify([{"id": row["id"], "name": row["deck_name"]} for row in rows])

@app.route("/api/decks/<int:deck_id>", methods=["GET"])
def get_decklist(deck_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM decklists WHERE id = ?", (deck_id,)).fetchone()
    conn.close()
    
    if not row:
        return jsonify({"error": "Not found"}), 404
    
    deck = dict(row)
    deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
    
    # Add card info for each card
    cards_with_info = []
    for card_name, count in deck["counts"].items():
        info = get_card_info(card_name)
        cards_with_info.append({
            "name": card_name,
            "display_name": format_card_name(card_name),
            "count": count,
            **info
        })
    deck["cards"] = sorted(cards_with_info, key=lambda x: (x["cost"], x["name"]))
    
    return jsonify(deck)

@app.route("/api/decks/<int:deck_id>/stats")
@login_required
def get_deck_stats(deck_id):
    """Get stats for a specific deck"""
    user_id = session['user_id']
    conn = get_db()
    
    # Verify ownership
    deck = conn.execute("SELECT * FROM decklists WHERE id = ? AND user_id = ?", 
                       (deck_id, user_id)).fetchone()
    if not deck:
        conn.close()
        return jsonify({"error": "Not found"}), 404
    
    # Get matches with this deck
    rows = conn.execute("""
        SELECT * FROM matches WHERE user_id = ? AND my_deck_id = ?
    """, (user_id, deck_id)).fetchall()
    conn.close()
    
    total = len(rows)
    wins = sum(1 for r in rows if r["result_match"] == 1)
    
    # Matchup breakdown
    matchups = {}
    for r in rows:
        opp = r["opp_deck_canon"] or r["opp_deck"] or "Unknown"
        if opp not in matchups:
            matchups[opp] = {"wins": 0, "losses": 0}
        if r["result_match"] == 1:
            matchups[opp]["wins"] += 1
        else:
            matchups[opp]["losses"] += 1
    
    sorted_matchups = sorted(
        [{"deck": k, **v} for k, v in matchups.items()],
        key=lambda x: x["wins"] + x["losses"],
        reverse=True
    )
    
    return jsonify({
        "deck_name": deck["deck_name"],
        "total": total,
        "wins": wins,
        "losses": total - wins,
        "win_rate": round(wins / total * 100, 1) if total > 0 else 0,
        "matchups": sorted_matchups
    })

@app.route("/api/decks", methods=["POST"])
@login_required
def add_decklist():
    user_id = session['user_id']
    data = request.json
    
    conn = get_db()
    share_id = str(uuid.uuid4())[:8]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    conn.execute("""
        INSERT INTO decklists (user_id, deck_name, counts, created_at, updated_at, notes, share_id, is_public)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        data.get("deck_name", "Unnamed Deck"),
        json.dumps(data.get("counts", {})),
        now,
        now,
        data.get("notes", ""),
        share_id,
        1 if data.get("is_public") else 0
    ))
    conn.commit()
    deck_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    
    return jsonify({"success": True, "id": deck_id, "share_id": share_id})

@app.route("/api/decks/<int:deck_id>", methods=["PUT"])
@login_required
def update_decklist(deck_id):
    user_id = session['user_id']
    data = request.json
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    conn = get_db()
    conn.execute("""
        UPDATE decklists SET 
            deck_name = ?, counts = ?, updated_at = ?, notes = ?, is_public = ?
        WHERE id = ? AND user_id = ?
    """, (
        data.get("deck_name"),
        json.dumps(data.get("counts", {})),
        now,
        data.get("notes", ""),
        1 if data.get("is_public") else 0,
        deck_id,
        user_id
    ))
    conn.commit()
    conn.close()
    
    return jsonify({"success": True})

@app.route("/api/decks/<int:deck_id>", methods=["DELETE"])
@login_required
def delete_decklist(deck_id):
    user_id = session['user_id']
    conn = get_db()
    conn.execute("DELETE FROM decklists WHERE id = ? AND user_id = ?", (deck_id, user_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route("/api/decks/share/<share_id>")
def get_shared_deck(share_id):
    conn = get_db()
    row = conn.execute("""
        SELECT d.*, u.username, u.display_name
        FROM decklists d
        JOIN users u ON d.user_id = u.id
        WHERE d.share_id = ?
    """, (share_id,)).fetchone()
    conn.close()
    
    if not row:
        return jsonify({"error": "Not found"}), 404
    
    deck = dict(row)
    deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
    
    # Add card info
    cards_with_info = []
    for card_name, count in deck["counts"].items():
        info = get_card_info(card_name)
        cards_with_info.append({
            "name": card_name,
            "display_name": format_card_name(card_name),
            "count": count,
            **info
        })
    deck["cards"] = sorted(cards_with_info, key=lambda x: (x["cost"], x["name"]))
    
    return jsonify(deck)

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Public Decks Database
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/decks/public")
def get_public_decks():
    """Get all public decklists with win rate stats"""
    conn = get_db()
    
    # Get public decks with their stats
    decks = conn.execute("""
        SELECT d.*, u.username, u.display_name,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id) as total_matches,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id AND m.result_match = 1) as wins
        FROM decklists d
        JOIN users u ON d.user_id = u.id
        WHERE d.is_public = 1
        ORDER BY total_matches DESC, d.created_at DESC
    """).fetchall()
    conn.close()
    
    result = []
    for row in decks:
        deck = dict(row)
        deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
        deck["card_count"] = sum(deck["counts"].values())
        deck["losses"] = deck["total_matches"] - deck["wins"]
        deck["win_rate"] = round(deck["wins"] / deck["total_matches"] * 100, 1) if deck["total_matches"] > 0 else None
        result.append(deck)
    
    return jsonify(result)

@app.route("/api/decks/public/search")
def search_public_decks():
    """Search public decks by name or user"""
    query = request.args.get("q", "").strip()
    
    conn = get_db()
    decks = conn.execute("""
        SELECT d.*, u.username, u.display_name,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id) as total_matches,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id AND m.result_match = 1) as wins
        FROM decklists d
        JOIN users u ON d.user_id = u.id
        WHERE d.is_public = 1 AND (d.deck_name LIKE ? OR u.username LIKE ?)
        ORDER BY total_matches DESC
    """, (f"%{query}%", f"%{query}%")).fetchall()
    conn.close()
    
    result = []
    for row in decks:
        deck = dict(row)
        deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
        deck["card_count"] = sum(deck["counts"].values())
        deck["losses"] = deck["total_matches"] - deck["wins"]
        deck["win_rate"] = round(deck["wins"] / deck["total_matches"] * 100, 1) if deck["total_matches"] > 0 else None
        result.append(deck)
    
    return jsonify(result)

# ─────────────────────────────────────────────────────────────────────────────
# Routes - User Profiles
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/user/<username>")
def get_user_profile(username):
    """Get public profile for a user"""
    conn = get_db()
    user = conn.execute("""
        SELECT id, username, display_name, created_at FROM users WHERE username = ?
    """, (username.lower(),)).fetchone()
    
    if not user:
        conn.close()
        return jsonify({"error": "User not found"}), 404
    
    # Get their public decks
    decks = conn.execute("""
        SELECT d.*,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id) as total_matches,
               (SELECT COUNT(*) FROM matches m WHERE m.my_deck_id = d.id AND m.result_match = 1) as wins
        FROM decklists d
        WHERE d.user_id = ? AND d.is_public = 1
        ORDER BY total_matches DESC
    """, (user["id"],)).fetchall()
    conn.close()
    
    deck_list = []
    for row in decks:
        deck = dict(row)
        deck["counts"] = json.loads(deck["counts"]) if deck["counts"] else {}
        deck["card_count"] = sum(deck["counts"].values())
        deck["losses"] = deck["total_matches"] - deck["wins"]
        deck["win_rate"] = round(deck["wins"] / deck["total_matches"] * 100, 1) if deck["total_matches"] > 0 else None
        deck_list.append(deck)
    
    return jsonify({
        "user": dict(user),
        "decks": deck_list
    })

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Meta
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/meta")
@login_required
def get_meta():
    user_id = session['user_id']
    conn = get_db()
    rows = conn.execute("""
        SELECT opp_deck_canon, opp_deck FROM matches WHERE user_id = ?
    """, (user_id,)).fetchall()
    conn.close()
    
    counts = Counter((r["opp_deck_canon"] or r["opp_deck"] or "Unknown") for r in rows)
    total = sum(counts.values()) or 1
    
    meta = [
        {"deck": deck, "count": count, "percent": round(count / total * 100, 1)}
        for deck, count in counts.most_common()
    ]
    
    return jsonify(meta)

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Distinct Values
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/distinct/<column>")
@login_required
def get_distinct(column):
    user_id = session['user_id']
    allowed = ("opp_name", "opp_deck", "opp_deck_canon")
    if column not in allowed:
        return jsonify([])
    
    conn = get_db()
    rows = conn.execute(f"""
        SELECT DISTINCT {column} FROM matches 
        WHERE user_id = ? AND {column} IS NOT NULL AND TRIM({column}) <> '' 
        ORDER BY LOWER({column})
    """, (user_id,)).fetchall()
    conn.close()
    
    return jsonify([row[0] for row in rows])

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Export/Backup
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/export/csv")
@login_required
def export_csv():
    user_id = session['user_id']
    conn = get_db()
    rows = conn.execute("""
        SELECT * FROM matches WHERE user_id = ? ORDER BY date_time DESC
    """, (user_id,)).fetchall()
    conn.close()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "My Deck", "Opponent", "Opp Deck", "Result", "On Play", "Notes"])
    
    for row in rows:
        writer.writerow([
            row["date_time"],
            row["my_deck_name"],
            row["opp_name"],
            row["opp_deck"],
            "Win" if row["result_match"] else "Loss",
            "OTP" if row["on_play_start"] == 1 else ("OTD" if row["on_play_start"] == 0 else ""),
            row["notes"]
        ])
    
    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode()),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"vibes_export_{datetime.now().strftime('%Y%m%d')}.csv"
    )

# ─────────────────────────────────────────────────────────────────────────────
# Routes - Card Info API
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/cards/info")
def get_all_card_info():
    """Get all known card info for frontend display"""
    return jsonify(CARD_DATA)

# ─────────────────────────────────────────────────────────────────────────────
# Initialize and Run
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
