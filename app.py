import os
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from google import genai
from google.genai import types
from db import get_db_connection, init_db

# Muat variabel lingkungan dari file .env
load_dotenv()

app = Flask(__name__)

# Inisiasi database otomatis saat aplikasi dijalankan
init_db()

# Inisiasi klien Gemini API
api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

SYSTEM_INSTRUCTION = (
    "Kamu adalah Nusa AI, asisten kecerdasan buatan yang cerdas, ramah, "
    "informatif, dan membantu. Gunakan bahasa Indonesia yang natural, jelas, "
    "dan terstruktur rapi saat menjawab pertanyaan pengguna."
)

@app.route("/")
def index():
    return render_template("index.html")

# Mengambil semua daftar sesi obrolan
@app.route("/api/sessions", methods=["GET"])
def get_sessions():
    conn = get_db_connection()
    sessions = conn.execute(
        "SELECT id, title, created_at FROM sessions ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return jsonify([dict(row) for row in sessions])

# Membuat sesi obrolan baru
@app.route("/api/sessions", methods=["POST"])
def create_session():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO sessions (title) VALUES (?)", ("Obrolan Baru",))
    session_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return jsonify({"id": session_id, "title": "Obrolan Baru"}), 201

# Menghapus sesi obrolan beserta seluruh pesannya
@app.route("/api/sessions/<int:session_id>", methods=["DELETE"])
def delete_session(session_id):
    conn = get_db_connection()
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})

# Mengambil seluruh riwayat pesan pada sesi tertentu
@app.route("/api/sessions/<int:session_id>/messages", methods=["GET"])
def get_messages(session_id):
    conn = get_db_connection()
    messages = conn.execute(
        "SELECT id, role, content, created_at FROM messages WHERE session_id = ? ORDER BY id ASC",
        (session_id,)
    ).fetchall()
    conn.close()
    return jsonify([dict(row) for row in messages])

# Endpoint utama untuk mengirim pesan ke Gemini Flash
@app.route("/api/chat", methods=["POST"])
def chat():
    if not client:
        return jsonify({
            "error": "GEMINI_API_KEY belum diatur di file .env."
        }), 500

    data = request.get_json()
    user_message = (data.get("message") or "").strip()
    session_id = data.get("session_id")

    if not user_message:
        return jsonify({"error": "Pesan tidak boleh kosong."}), 400

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Buat sesi baru jika belum ada session_id
        if not session_id:
            short_title = user_message[:40] + ("..." if len(user_message) > 40 else "")
            cursor.execute("INSERT INTO sessions (title) VALUES (?)", (short_title,))
            session_id = cursor.lastrowid
        else:
            # Perbarui judul jika sesi masih menggunakan judul default
            session = cursor.execute(
                "SELECT title FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if session and session["title"] == "Obrolan Baru":
                short_title = user_message[:40] + ("..." if len(user_message) > 40 else "")
                cursor.execute(
                    "UPDATE sessions SET title = ? WHERE id = ?",
                    (short_title, session_id)
                )

        # Simpan pesan pengguna ke database
        cursor.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, "user", user_message)
        )
        conn.commit()

        # Ambil seluruh riwayat percakapan pada sesi ini agar AI mengingat konteks
        rows = cursor.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,)
        ).fetchall()

        conversation_history = [
            types.Content(
                role=row["role"],
                parts=[types.Part.from_text(text=row["content"])]
            )
            for row in rows
        ]

        # Panggil model Gemini 2.5 Flash
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=conversation_history,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=0.7,
            )
        )

        ai_reply = response.text

        # Simpan balasan AI ke database
        cursor.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, "model", ai_reply)
        )
        conn.commit()

        updated_session = cursor.execute(
            "SELECT title FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()

        return jsonify({
            "session_id": session_id,
            "title": updated_session["title"],
            "reply": ai_reply
        })

    except Exception as e:
        conn.rollback()
        return jsonify({"error": f"Terjadi kesalahan pada server/API: {str(e)}"}), 500
    finally:
        conn.close()

if __name__ == "__main__":
    app.run(debug=True)