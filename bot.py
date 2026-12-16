#!/usr/bin/env python3
"""
Bot de latín para Telegram.

Cada día publica 5 palabras nuevas (con un mini-quiz), cada 5 días una lección
de gramática con ejercicios, y cada 7 días un repaso de palabras antiguas.
Está pensado para ejecutarse UNA vez al día (por ejemplo con GitHub Actions).

Uso:
  python bot.py                  -> envía al grupo el contenido de hoy
  python bot.py --dia 6          -> envía el contenido del día 6
  python bot.py --dia 6 --prueba -> muestra el día 6 en pantalla, sin enviar nada
  python bot.py --validar        -> revisa que el contenido no tenga errores
  python bot.py --buscar-chat    -> muestra el chat_id de los grupos donde está el bot

Variables de entorno necesarias para enviar:
  TELEGRAM_TOKEN    token que te da @BotFather
  TELEGRAM_CHAT_ID  id del grupo (empieza con -100...)
"""

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

BASE = Path(__file__).resolve().parent


def cargar(ruta):
    return json.loads((BASE / ruta).read_text(encoding="utf-8"))


CONFIG = cargar("config.json")
VOCAB = cargar("contenido/vocabulario.json")
LECCIONES = cargar("contenido/lecciones.json")

PALABRAS_POR_DIA = CONFIG.get("palabras_por_dia", 5)
DIAS_ENTRE_LECCIONES = CONFIG.get("dias_entre_lecciones", 5)
DIAS_ENTRE_REPASOS = CONFIG.get("dias_entre_repasos", 7)
PREGUNTAS_DIARIAS = CONFIG.get("preguntas_diarias", 2)
PREGUNTAS_REPASO = CONFIG.get("preguntas_repaso", 5)
ZONA = ZoneInfo(CONFIG.get("zona_horaria", "America/Santiago"))
PAUSA = 3  # segundos entre mensajes (Telegram limita ~20 mensajes/minuto por grupo)


# ---------------------------------------------------------------- utilidades

def dia_de_hoy():
    hoy = datetime.now(ZONA).date()
    inicio = date.fromisoformat(CONFIG["fecha_inicio"])
    return (hoy - inicio).days + 1  # la fecha de inicio es el día 1


def lema(p):
    """La palabra 'principal' que se pregunta: 'puella, puellae (f.)' -> 'puella'."""
    return p.get("lema") or p["lat"].split(",")[0].strip()


def significados(texto):
    """'letra; pl. carta, literatura' -> {'letra', 'carta', 'literatura'}"""
    texto = re.sub(r"\(.*?\)", "", texto.lower())
    partes = re.split(r"[,;]", texto)
    return {re.sub(r"^pl\.\s*", "", s).strip() for s in partes if s.strip()}


def se_parecen(a, b):
    return bool(significados(a["es"]) & significados(b["es"])) or lema(a) == lema(b)


def palabras_del_dia(d):
    return VOCAB[(d - 1) * PALABRAS_POR_DIA: d * PALABRAS_POR_DIA]


def palabras_aprendidas_antes(d):
    return VOCAB[: max(0, (d - 1) * PALABRAS_POR_DIA)]


# ---------------------------------------------------------------- construir mensajes

def mensaje_palabras(d, palabras):
    lineas = [f"📜 <b>Día {d} · Palabras nuevas</b>", ""]
    for i, p in enumerate(palabras, 1):
        lineas.append(f"{i}. <b>{p['lat']}</b> — {p['es']}")
        if p.get("ejemplo"):
            lineas.append(f"    <i>{p['ejemplo']}</i> → {p['traduccion']}")
    lineas += ["", "Léelas en voz alta 🗣️ y responde el quiz de abajo 👇"]
    return "\n".join(lineas)


def quiz_de_palabra(p, rng, inverso=False):
    """Pregunta de opción múltiple: latín -> español (o al revés)."""
    if inverso:
        candidatas = [q for q in VOCAB if "," in q["lat"] and not se_parecen(q, p)]
    else:
        candidatas = [q for q in VOCAB if not se_parecen(q, p)]
    distractores = []
    for q in rng.sample(candidatas, len(candidatas)):
        if all(not se_parecen(q, x) for x in distractores):
            distractores.append(q)
        if len(distractores) == 3:
            break

    if inverso:
        pregunta = f"¿Cómo se dice «{p['es']}» en latín?"
        correcta = lema(p)
        opciones = [correcta] + [lema(q) for q in distractores]
    else:
        pregunta = f"¿Qué significa «{lema(p)}»?"
        correcta = p["es"]
        opciones = [correcta] + [q["es"] for q in distractores]
    rng.shuffle(opciones)
    return {
        "pregunta": pregunta,
        "opciones": opciones,
        "correcta": opciones.index(correcta),
        "explicacion": f"{p['lat']} — {p['es']}"[:200],
    }


def es_obvia(p):
    """Palabras idénticas al español (rosa, poeta, luna...) no sirven para un quiz."""
    return lema(p).lower() in significados(p["es"])


def quizzes_de_palabras(palabras, n, rng):
    utiles = [p for p in palabras if not es_obvia(p)] or palabras
    elegidas = rng.sample(utiles, min(n, len(utiles)))
    quizzes = []
    for i, p in enumerate(elegidas):
        inverso = (i % 2 == 1) and "," in p["lat"]
        quizzes.append(quiz_de_palabra(p, rng, inverso))
    return quizzes


def contenido_del_dia(d):
    """Devuelve una lista de ('mensaje', texto) y ('quiz', dict) para el día d."""
    rng = random.Random(d)  # mismo día -> mismas preguntas (reproducible)
    acciones = []

    es_dia_leccion = (d - 1) % DIAS_ENTRE_LECCIONES == 0
    n_leccion = (d - 1) // DIAS_ENTRE_LECCIONES
    if es_dia_leccion and n_leccion < len(LECCIONES):
        leccion = LECCIONES[n_leccion]
        for texto in leccion["mensajes"]:
            acciones.append(("mensaje", texto))
        if leccion.get("quizzes"):
            acciones.append(("mensaje", "✍️ <b>Ejercicios de la lección</b>"))
            for q in leccion["quizzes"]:
                acciones.append(("quiz", q))

    nuevas = palabras_del_dia(d)
    if nuevas:
        acciones.append(("mensaje", mensaje_palabras(d, nuevas)))
    else:
        print(f"⚠️  Se acabó el vocabulario (día {d}). Agrega más palabras a "
              f"contenido/vocabulario.json. Hoy solo se enviará repaso.")

    antiguas = palabras_aprendidas_antes(d)
    es_dia_repaso = d % DIAS_ENTRE_REPASOS == 0 and len(antiguas) >= 4
    if es_dia_repaso or (not nuevas and antiguas):
        acciones.append(("mensaje", "🔁 <b>Repaso</b> — palabras de días anteriores"))
        acciones += [("quiz", q) for q in quizzes_de_palabras(antiguas, PREGUNTAS_REPASO, rng)]
    elif nuevas and not es_dia_leccion:
        acciones += [("quiz", q) for q in quizzes_de_palabras(nuevas, PREGUNTAS_DIARIAS, rng)]
    elif nuevas and es_dia_leccion:
        acciones += [("quiz", q) for q in quizzes_de_palabras(nuevas, 1, rng)]

    return acciones


# ---------------------------------------------------------------- Telegram

def llamar_telegram(metodo, datos):
    token = os.environ["TELEGRAM_TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{metodo}"
    for intento in range(5):
        r = requests.post(url, json=datos, timeout=30)
        respuesta = r.json()
        if respuesta.get("ok"):
            return respuesta["result"]
        espera = respuesta.get("parameters", {}).get("retry_after")
        if r.status_code == 429 and espera:  # demasiados mensajes: esperar y reintentar
            time.sleep(espera + 1)
            continue
        raise RuntimeError(f"Telegram respondió con error en {metodo}: {respuesta}")
    raise RuntimeError("Telegram siguió rechazando los mensajes tras varios intentos")


def enviar(acciones):
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    for tipo, x in acciones:
        if tipo == "mensaje":
            llamar_telegram("sendMessage", {
                "chat_id": chat_id, "text": x, "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
        else:
            llamar_telegram("sendPoll", {
                "chat_id": chat_id,
                "question": x["pregunta"],
                "options": [{"text": o} for o in x["opciones"]],
                "type": "quiz",
                "correct_option_id": x["correcta"],
                "explanation": x.get("explicacion", ""),
                "is_anonymous": True,
            })
        time.sleep(PAUSA)


def mostrar(acciones):
    for tipo, x in acciones:
        print("-" * 60)
        if tipo == "mensaje":
            print(x)
        else:
            print("QUIZ:", x["pregunta"])
            for i, o in enumerate(x["opciones"]):
                print(f"   {'✅' if i == x['correcta'] else '  '} {o}")
            print("   💡", x.get("explicacion", ""))


def buscar_chat():
    updates = llamar_telegram("getUpdates", {})
    chats = {}
    for u in updates:
        for clave in ("message", "my_chat_member", "channel_post"):
            if clave in u:
                c = u[clave]["chat"]
                chats[c["id"]] = c.get("title") or c.get("username") or c.get("first_name")
    if not chats:
        print("No veo ningún chat. Agrega el bot al grupo, escribe un mensaje en el "
              "grupo (por ejemplo /start) y vuelve a ejecutar esto.")
    for cid, nombre in chats.items():
        print(f"{nombre}: {cid}")


# ---------------------------------------------------------------- validación

ETIQUETAS_OK = r"</?(b|i|u|s|code|pre|blockquote)>"


def validar():
    errores = []

    def revisar_html(texto, donde):
        sin_etiquetas = re.sub(ETIQUETAS_OK, "", texto)
        if "<" in sin_etiquetas or ">" in sin_etiquetas:
            errores.append(f"{donde}: tiene < o > sueltos (usa &lt; y &gt;)")
        if len(texto) > 4096:
            errores.append(f"{donde}: mensaje demasiado largo ({len(texto)} > 4096)")

    def revisar_quiz(q, donde):
        if not 1 <= len(q["pregunta"]) <= 300:
            errores.append(f"{donde}: la pregunta debe tener 1-300 caracteres")
        if not 2 <= len(q["opciones"]) <= 10:
            errores.append(f"{donde}: debe tener entre 2 y 10 opciones")
        if len(set(q["opciones"])) != len(q["opciones"]):
            errores.append(f"{donde}: hay opciones repetidas")
        for o in q["opciones"]:
            if not 1 <= len(o) <= 100:
                errores.append(f"{donde}: opción de largo inválido: {o!r}")
        if not 0 <= q["correcta"] < len(q["opciones"]):
            errores.append(f"{donde}: 'correcta' fuera de rango")
        if len(q.get("explicacion", "")) > 200:
            errores.append(f"{donde}: explicación de más de 200 caracteres")

    for i, p in enumerate(VOCAB, 1):
        for campo in ("lat", "es"):
            if not p.get(campo):
                errores.append(f"vocabulario #{i}: falta '{campo}'")
        if p.get("ejemplo") and not p.get("traduccion"):
            errores.append(f"vocabulario #{i} ({p.get('lat')}): ejemplo sin traducción")

    for i, lec in enumerate(LECCIONES, 1):
        for j, m in enumerate(lec["mensajes"], 1):
            revisar_html(m, f"lección {i}, mensaje {j}")
        for j, q in enumerate(lec.get("quizzes", []), 1):
            revisar_quiz(q, f"lección {i}, quiz {j}")

    dias_vocab = -(-len(VOCAB) // PALABRAS_POR_DIA)
    dias_lecc = len(LECCIONES) * DIAS_ENTRE_LECCIONES
    for d in range(1, max(dias_vocab, dias_lecc) + 1):
        for tipo, x in contenido_del_dia(d):
            if tipo == "mensaje":
                revisar_html(x, f"día {d}")
            else:
                revisar_quiz(x, f"día {d} (quiz automático)")

    if errores:
        print("❌ Se encontraron problemas:")
        for e in errores:
            print("  -", e)
        return False
    print(f"✅ Contenido correcto: {len(VOCAB)} palabras ({dias_vocab} días) y "
          f"{len(LECCIONES)} lecciones ({dias_lecc} días).")
    return True


# ---------------------------------------------------------------- principal

def main():
    ap = argparse.ArgumentParser(description="Bot de latín para Telegram")
    ap.add_argument("--dia", type=int, help="día a enviar (por defecto: hoy)")
    ap.add_argument("--prueba", action="store_true", help="mostrar sin enviar")
    ap.add_argument("--validar", action="store_true", help="revisar el contenido")
    ap.add_argument("--buscar-chat", action="store_true", help="mostrar chat_id de grupos")
    args = ap.parse_args()

    if args.validar:
        sys.exit(0 if validar() else 1)
    if args.buscar_chat:
        buscar_chat()
        return

    d = args.dia or dia_de_hoy()
    if d < 1:
        print(f"El curso todavía no empieza (comienza el {CONFIG['fecha_inicio']}).")
        return

    acciones = contenido_del_dia(d)
    if not acciones:
        print(f"No hay contenido para el día {d}.")
        return

    if args.prueba:
        mostrar(acciones)
    else:
        enviar(acciones)
        print(f"✅ Día {d} enviado ({len(acciones)} mensajes).")


if __name__ == "__main__":
    main()
