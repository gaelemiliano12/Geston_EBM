#===========================================================================================================#
#  *****     Este codigo se deasarrollo con la ayuda de mis mejores amigos GTP y Copilot <3        *****    #
#  *****     Si no le sabes no le muevas porfi                                                     *****    #
#  *****     si fucnciona correctamente no le muevas x2                                            *****    #
#  *****     Como extraño a esa cabrona , Regresa valeria diria el emi XD                          *****    #
#  *****     Bueno si la ven diganle que la amo y que todas las noches la extraño                  *****    #
#  *****     bueno ya                                                                              *****    #
#  *****     con respecto al codigo , para ejecutarlo activen el .env y despues                    *****    #
#  *****     intsalen las dependencias de requirements.txt                                         *****    #
#  *****     cya despues de que se instalen entras a la carpeta con                                *****    #
#  *****     cd chatbot y despues pyhton app.py                                                    *****    #
#  *****     y ya... hasta ahora.                                                                  *****    #
#===========================================================================================================#

from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import os
import psycopg2
import psycopg2.extras
import bcrypt
import datetime
from functools import wraps
from openai import OpenAI
import chromadb
import pandas as pd
import re

# ============================
# CONFIGURACIÓN BÁSICA
# ============================
app = Flask(__name__)
app.secret_key = os.urandom(24)

# ============================
# OPENAI
# ============================
OPENAI_API_KEY = ""
client = OpenAI(api_key=OPENAI_API_KEY)

system_prompt = """
Eres un asistente para una intranet empresarial. 
Tu función es responder preguntas usando EXCLUSIVAMENTE el contexto proporcionado en cada mensaje del usuario.
Si el usuario pregunta algo general como "hola" o "cómo estás", responde normalmente.
Si te piden información de un área como "qué tienes en ventas", usa el contexto de los documentos.
Si no existe información en el contexto, dilo claramente sin inventar nada.
Responde en tono amable y profesional.
"""
# ============================
# CHROMA (PERSISTENT CLIENT)
# ============================
CHROMA_DIR = "./chroma_storage"

try:
    chroma_client = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = chroma_client.get_or_create_collection(
        name="documentos_empresa",
        metadata={"hnsw:space": "cosine"}
    )
    print("Chroma cargado. Documentos:", collection.count())
except Exception as e:
    print("Error iniciando Chroma:", e)
    collection = None

# ============================
# BD
# ============================
DB_CONFIG = {
    "dbname": "usuarios_geston",
    "user": "postgres",
    "password": "gestonebm",
    "host": "localhost",
    "port": "5432"
}

def get_db_connection():
    conn = psycopg2.connect(**DB_CONFIG)
    conn.cursor_factory = psycopg2.extras.DictCursor
    return conn

# ============================
# DECORADORES
# ============================
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"error": "Debes iniciar sesión."}), 401
        return f(*args, **kwargs)
    return decorated

def require_area(area):
    if not session.get("loggedin") or session.get("area") != area:
        return redirect(url_for("login"))
    return None

# ============================
# LOGIN
# ============================
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        if not username or not password:
            return render_template("login.html", error="Completa los campos.")

        try:
            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

            cur.execute("SELECT * FROM usuarios WHERE username=%s", (username,))
            user = cur.fetchone()

            cur.close()
            conn.close()

            if user and bcrypt.checkpw(password.encode(), user["password"].encode()):
                session["loggedin"] = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["area"] = user["area"]
                session["nivel"] = user["nivel"]

                rutas = {
                    "finanzas": "chatbot_finanzas",
                    "ventas": "chatbot_ventas",
                    "admin": "chatbot_admin",
                    "tics": "chatbot_tics",
                    "marketing": "chatbot_marketing",
                    "produccion": "chatbot_produccion",
                    "recursos_humanos": "chatbot_recursos_humanos"
                }
                return redirect(url_for(rutas.get(user["area"], "login")))

            return render_template("login.html", error="Usuario o contraseña incorrectos.")

        except Exception as e:
            print("Error login:", e)
            return render_template("login.html", error="Error en BD.")

    return render_template("login.html")

# ============================
# REGISTER
# ============================
@app.route("/register", methods=["GET", "POST"])
@login_required
def register():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        area = request.form.get("area")
        nivel = request.form.get("nivel", "1")

        if not username or not password or not area:
            return render_template("register.html", error="Faltan datos")

        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

        try:
            conn = get_db_connection()
            cur = conn.cursor()

            cur.execute("""
                INSERT INTO usuarios (username, password, area, nivel)
                VALUES (%s, %s, %s, %s)
            """, (username, hashed, area, nivel))

            conn.commit()
            cur.close()
            conn.close()
            return redirect(url_for("chatbot_admin"))
        except Exception as e:
            print("Error registro:", e)
            return render_template("register.html", error="Usuario ya existe.")

    return render_template("register.html")

# ============================
# BÚSQUEDA EN CHROMA
# ============================
def buscar_contexto(pregunta, area_usuario, k=5):
    """
    Busca documentos relevantes filtrados por área.
    Devuelve:
        - documentos (lista)
        - metadatos (lista)
    """

    resultados = collection.query(
        query_texts=[pregunta],
        n_results=k,
        where={"area": area_usuario}
    )

    documentos = resultados.get("documents", [[]])[0]
    metadatos = resultados.get("metadatas", [[]])[0]

    return documentos, metadatos

# ============================
# CHAT
# ============================
@app.route("/chat", methods=["POST"])
@login_required
def chat():
    data = request.get_json()
    mensaje_usuario = data.get("mensaje")

    if not mensaje_usuario:
        return jsonify({"error": "Mensaje vacío"}), 400

    conn = get_db_connection()
    cur = conn.cursor()


    id_historial = session.get("id_historial")

    if not id_historial:
        cur.execute("SELECT id FROM historial WHERE user_id=%s ORDER BY fecha DESC LIMIT 1",
                    (session["user_id"],))
        fila = cur.fetchone()

        if fila:
            id_historial = fila[0]
        else:
            cur.execute("INSERT INTO historial (titulo, user_id) VALUES (%s,%s) RETURNING id",
                        ("Nueva conversación", session["user_id"]))
            id_historial = cur.fetchone()[0]

        session["id_historial"] = id_historial

    cur.execute("""
        SELECT remitente, texto FROM mensajes
        WHERE id_historial=%s ORDER BY id ASC
    """, (id_historial,))
    historial = cur.fetchall()


    docs, metas = buscar_contexto(mensaje_usuario, session["area"], k=3)

    contexto = ""
    if docs:
        for d, m in zip(docs, metas):
            contexto += f"""
---
Archivo: {m.get('archivo')}
Área: {m.get('area')}
Contenido:
{d}

"""

    messages = [{"role": "system", "content": system_prompt}]

    for remitente, texto in historial:
        role = "user" if remitente == "user" else "assistant"
        messages.append({"role": role, "content": texto})

    prompt_user = f"""
    CONTEXTO DISPONIBLE:
    {contexto}

    PREGUNTA:
    {mensaje_usuario}

INSTRUCCIONES:
- Si el usuario solo saluda (“hola”, “buenas”, “cómo estás”), responde de forma natural sin depender del contexto.
- Usa el contexto únicamente si aporta información útil.
- Si no hay contexto, responde amable sin inventar datos.
- Mantén un tono profesional, amable y conversacional.


    """

    messages.append({"role": "user", "content": prompt_user})


    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            max_tokens=512,
        )
        respuesta = response.choices[0].message.content.strip()
    except Exception as e:
        print("Error IA:", e)
        respuesta = "Error con el modelo."

  
    cur.execute("INSERT INTO mensajes (id_historial, remitente, texto) VALUES (%s,%s,%s)",
                (id_historial, "user", mensaje_usuario))
    cur.execute("INSERT INTO mensajes (id_historial, remitente, texto) VALUES (%s,%s,%s)",
                (id_historial, "bot", respuesta))

    conn.commit()
    cur.close()
    conn.close()

    return jsonify({"respuesta": respuesta})


# ============================
# HISTORIAL
# ============================
@app.route("/historial_titulos")
@login_required
def historial_titulos():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, titulo, fecha FROM historial WHERE user_id=%s ORDER BY fecha DESC",
                (session["user_id"],))
    filas = cur.fetchall()
    cur.close()
    conn.close()

    return jsonify([
        {"id": f[0], "titulo": f[1], "fecha": f[2].strftime("%d/%m/%Y %H:%M")}
        for f in filas
    ])


@app.route("/historial_detalle/<int:id_historial>")
@login_required
def historial_detalle(id_historial):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT id FROM historial WHERE id=%s", (id_historial,))
    if not cur.fetchone():
        return jsonify([])

    cur.execute("""
        SELECT remitente, texto, fecha FROM mensajes
        WHERE id_historial=%s ORDER BY fecha ASC
    """, (id_historial,))
    mensajes = cur.fetchall()

    cur.close()
    conn.close()

    return jsonify([
        {
            "remitente": "usuario" if r == "user" else "bot",
            "texto": t,
            "fecha": f.strftime("%H:%M")
        }
        for r, t, f in mensajes
    ])


# ============================
# NUEVO CHAT
# ============================
@app.route("/nuevo_chat", methods=["POST"])
@login_required
def nuevo_chat():
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("INSERT INTO historial (titulo, user_id) VALUES (%s,%s) RETURNING id",
                ("Nueva conversación", session["user_id"]))
    id_historial = cur.fetchone()[0]

    conn.commit()
    cur.close()
    conn.close()

    session["id_historial"] = id_historial

    return jsonify({"id_historial": id_historial})


# ============================
# ELIMINAR HISTORIAL
# ============================
@app.route("/eliminar_historial/<int:id_historial>", methods=["DELETE"])
@login_required
def eliminar_historial(id_historial):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM historial WHERE id=%s AND user_id=%s",
                (id_historial, session["user_id"]))
    conn.commit()
    cur.close()
    conn.close()
    return "", 204



# ============================
# EDICION DE USUARIOS
# ============================

@app.route("/edit")
@login_required
def edit():
    red = require_area("admin")
    if red:
        return red

    areas = ["finanzas", "ventas", "admin", "tics", "recursos_humanos"]
    selected_area = request.args.get("area")

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

    usuarios = []
    if selected_area:
        cur.execute("SELECT * FROM usuarios WHERE area=%s ORDER BY id ASC", 
                    (selected_area,))
        usuarios = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "edit.html",
        areas=areas,
        selected_area=selected_area,
        usuarios=usuarios
    )


@app.route("/actualizar_usuario/<int:user_id>", methods=["POST"])
@login_required
def actualizar_usuario(user_id):
    red = require_area("admin")
    if red:
        return red

    nuevo_nivel = request.form.get("nivel")
    nueva_password = request.form.get("password")

    conn = get_db_connection()
    cur = conn.cursor()

    # Actualizar nivel
    cur.execute("""
        UPDATE usuarios SET nivel=%s WHERE id=%s
    """, (nuevo_nivel, user_id))

    # Actualizar contraseña si no está vacía
    if nueva_password and nueva_password.strip() != "":
        hashed = bcrypt.hashpw(nueva_password.encode(), bcrypt.gensalt()).decode()
        cur.execute("""
            UPDATE usuarios SET password=%s WHERE id=%s
        """, (hashed, user_id))

    conn.commit()
    cur.close()
    conn.close()

    area = request.args.get("area")
    return redirect(url_for('edit', area=area))


@app.route("/eliminar_usuario/<int:user_id>")
@login_required
def eliminar_usuario(user_id):
    red = require_area("admin")
    if red:
        return red

    conn = get_db_connection()
    cur = conn.cursor()

    # 🔥 Primero borramos su historial para evitar el ForeignKeyViolation
    cur.execute("DELETE FROM historial WHERE user_id=%s", (user_id,))

    # Luego eliminamos el usuario
    cur.execute("DELETE FROM usuarios WHERE id=%s", (user_id,))

    conn.commit()
    cur.close()
    conn.close()

    area = request.args.get("area")
    return redirect(url_for('edit', area=area))

# ============================
# CHATBOTS POR ÁREA
# ============================
@app.route("/chatbot_admin")
@login_required
def chatbot_admin():
    red = require_area("admin")
    if red: return red
    return render_template("index.html", username=session.get("username"))


@app.route("/chatbot_finanzas")
@login_required
def chatbot_finanzas():
    red = require_area("finanzas")
    if red: return red
    return render_template("finanzas.html", username=session.get("username"))


@app.route("/chatbot_ventas")
@login_required
def chatbot_ventas():
    red = require_area("ventas")
    if red: return red
    return render_template("ventas.html", username=session.get("username"))


@app.route("/chatbot_produccion")
@login_required
def chatbot_produccion():
    red = require_area("produccion")
    if red: return red
    return render_template("produccion.html", username=session.get("username"))


@app.route("/chatbot_tics")
@login_required
def chatbot_tics():
    red = require_area("tics")
    if red: return red
    return render_template("tics.html", username=session.get("username"))


@app.route("/chatbot_recusos_humanos")
@login_required
def chatbot_recusos_humanos():
    red = require_area("recursos_humanos")
    if red: return red
    return render_template("recursoshumanos.html", username=session.get("username"))



@app.route("/chatbot_marketing")
@login_required
def chatbot_marketing():
    red = require_area("marketing")
    if red: return red
    return render_template("marketing.html", username=session.get("username"))



# ============================
# logout
# ============================

@app.route('/logout')
def logout():
    session.clear()  
    return redirect(url_for('login'))  


# ============================
# PANEL ADMIN
# ============================
@app.route("/admin_panel")
def admin_panel():
    red = require_area("admin")
    if red: return red

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

    cur.execute("SELECT * FROM usuarios")
    usuarios = cur.fetchall()
    cur.close()
    conn.close()

    activos = sum(1 for u in usuarios if u["area"] != "inactivo")

    return render_template("admin_panel.html", usuarios=usuarios, usuarios_activos=activos)


# ============================
# EJECUTAR
# ============================
if __name__ == "__main__":
    app.run(debug=True)
    
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SECURE"] = False 