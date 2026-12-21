#!/usr/bin/env python3
"""
Bot de latín para Telegram — una lección al día, repartida en tres envíos.

  🌅 mañana -> la lección del día (explicación y ejemplos)
  ☀️ tarde  -> las 5 palabras nuevas de la lección + quiz
  🌙 noche  -> ejercicios: quizzes y frases para traducir (respuesta escondida)

Las lecciones están en contenido/bloque01.json, bloque02.json, ... y se leen en
orden: la lección 1 del bloque 1 es el día 1, y así sucesivamente. Para agregar
dos meses más basta con subir un nuevo archivo bloqueNN.json.

Uso:
  python bot.py                         -> envía lo que corresponde ahora (según la hora)
  python bot.py --momento tarde         -> envía el envío de la tarde de hoy
  python bot.py --dia 5 --momento todo  -> envía el día 5 completo
  python bot.py --dia 5 --prueba        -> muestra el día 5 en pantalla, sin enviar
  python bot.py --validar               -> revisa que el contenido no tenga errores
  python bot.py --buscar-chat           -> muestra el chat_id de los grupos del bot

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
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))

ZONA = ZoneInfo(CONFIG.get("zona_horaria", "America/Santiago"))
MODO = CONFIG.get("modo", "diferido")  # "diferido" (3 envíos) o "todo_junto" (1 envío)
PREGUNTAS_PALABRAS = CONFIG.get("preguntas_palabras", 2)
PREGUNTAS_REPASO = CONFIG.get("preguntas_repaso_vocabulario", 5)
PREGUNTAS_ESPACIADAS = CONFIG.get("preguntas_repaso_espaciado", 2)
DICCIONARIO_EN_REPASOS = CONFIG.get("diccionario_en_repasos", True)
INTERVALOS_REPASO = (2, 4, 7, 14, 30)  # días atrás de donde salen las palabras a repasar
HORA_INICIO = {
    "mañana": CONFIG.get("hora_mañana", 7),
    "tarde": CONFIG.get("hora_tarde", 12),
    "noche": CONFIG.get("hora_noche", 18),
}
REGISTRO = BASE / "estado" / "enviados.txt"
PAUSA = 3  # segundos entre mensajes (Telegram limita ~20 mensajes/minuto por grupo)
MOMENTOS = ("mañana", "tarde", "noche")


def cargar_lecciones():
    lecciones = []
    archivos = sorted((BASE / "contenido").glob("bloque*.json"))
    for archivo in archivos:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        for lec in datos:
            lec["_archivo"] = archivo.name
        lecciones += datos
    return lecciones, [a.name for a in archivos]


LECCIONES, ARCHIVOS = cargar_lecciones()


# ---------------------------------------------------------------- utilidades

def dia_de_hoy():
    hoy = datetime.now(ZONA).date()
    inicio = date.fromisoformat(CONFIG["fecha_inicio"])
    return (hoy - inicio).days + 1  # la fecha de inicio es el día 1


def momento_actual():
    hora = datetime.now(ZONA).hour
    if hora < 12:
        return "mañana"
    if hora < 18:
        return "tarde"
    return "noche"


def lema(p):
    """'puella, puellae (f.)' -> 'puella'"""
    return p.get("lema") or p["lat"].split(",")[0].strip()


def significados(texto):
    """'letra; pl. carta, literatura' -> {'letra', 'carta', 'literatura'}"""
    texto = re.sub(r"\(.*?\)", "", texto.lower())
    partes = re.split(r"[,;]", texto)
    return {re.sub(r"^pl\.\s*", "", s).strip() for s in partes if s.strip()}


def se_parecen(a, b):
    return bool(significados(a["es"]) & significados(b["es"])) or lema(a) == lema(b)


def es_obvia(p):
    """Palabras idénticas al español (rosa, poeta...) no sirven para un quiz."""
    return lema(p).lower() in significados(p["es"])


def todas_las_palabras():
    return [p for lec in LECCIONES for p in lec.get("palabras", [])]


def palabras_hasta(d):
    """Palabras de las lecciones 1..d-1 (las ya aprendidas antes del día d)."""
    return [p for lec in LECCIONES[: max(0, d - 1)] for p in lec.get("palabras", [])]


# ---------------------------------------------------------------- quizzes de vocabulario

def quiz_de_palabra(p, rng, inverso=False, pool=None):
    vocab = pool if pool and len(pool) >= 12 else todas_las_palabras()
    if inverso:
        candidatas = [q for q in vocab if "," in q["lat"] and not se_parecen(q, p)]
    else:
        candidatas = [q for q in vocab if not se_parecen(q, p)]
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
    opciones = list(dict.fromkeys(o[:100] for o in opciones))
    correcta = correcta[:100]
    rng.shuffle(opciones)
    return {
        "pregunta": pregunta[:300],
        "opciones": opciones,
        "correcta": opciones.index(correcta),
        "explicacion": f"{p['lat']} — {p['es']}"[:200],
    }


def quizzes_de_palabras(palabras, n, rng, pool=None):
    """pool = palabras ya conocidas, de donde salen las opciones falsas."""
    utiles = [p for p in palabras if not es_obvia(p)] or palabras
    elegidas = rng.sample(utiles, min(n, len(utiles)))
    return [quiz_de_palabra(p, rng, inverso=(i % 2 == 1 and "," in p["lat"]), pool=pool)
            for i, p in enumerate(elegidas)]


def repaso_espaciado(d, rng):
    """Palabras de hace 2, 4, 7, 14 y 30 días: se repasan justo cuando empiezan a olvidarse."""
    candidatas = []
    for atras in INTERVALOS_REPASO:
        if d - atras >= 1:
            candidatas += LECCIONES[d - atras - 1].get("palabras", [])
    candidatas = [p for p in candidatas if not es_obvia(p)]
    if not candidatas:
        return []
    quizzes = quizzes_de_palabras(candidatas, PREGUNTAS_ESPACIADAS, rng, pool=palabras_hasta(d))
    for q in quizzes:
        q["pregunta"] = ("🔁 Repaso · " + q["pregunta"])[:300]
    return quizzes


def clave_orden(p):
    import unicodedata
    t = unicodedata.normalize("NFD", lema(p).lower().lstrip("-"))
    return "".join(c for c in t if not unicodedata.combining(c))


def mensajes_diccionario(d):
    """Todas las palabras vistas hasta el día d, en orden alfabético, en mensajes de < 4000 caracteres."""
    palabras = sorted(palabras_hasta(d + 1), key=clave_orden)
    if not palabras:
        return []
    cabecera = (f"📖 <b>Diccionario del curso</b> (días 1–{d})\n"
                f"{len(palabras)} palabras aprendidas. ¡Guárdalo o búscalo en los mensajes fijados!\n")
    bloques, actual, letra = [], cabecera, None
    for p in palabras:
        inicial = clave_orden(p)[:1].upper()
        linea = ""
        if inicial != letra:
            linea += f"\n<b>— {inicial} —</b>\n"
            letra = inicial
        linea += f"<b>{p['lat']}</b> — {p['es']}\n"
        if len(actual) + len(linea) > 3900:
            bloques.append(actual)
            actual = f"📖 <b>Diccionario</b> (continuación)\n"
        actual += linea
    bloques.append(actual)
    return bloques


# ---------------------------------------------------------------- mensajes

def mensaje_palabras(d, palabras):
    lineas = [f"☀️ <b>Día {d} · Palabras nuevas</b>", ""]
    for i, p in enumerate(palabras, 1):
        lineas.append(f"{i}. <b>{p['lat']}</b> — {p['es']}")
        if p.get("ejemplo"):
            lineas.append(f"    <i>{p['ejemplo']}</i> → {p['traduccion']}")
    lineas += ["", "Léelas en voz alta 🗣️ y responde 👇"]
    return "\n".join(lineas)


def mensaje_practica(practica):
    lineas = ["✏️ <b>Traduce tú</b> (toca el recuadro gris para ver la respuesta)", ""]
    for i, (origen, solucion) in enumerate(practica, 1):
        lineas.append(f"{i}. {origen}")
        lineas.append(f"    → <tg-spoiler>{solucion}</tg-spoiler>")
    return "\n".join(lineas)


def envio(d, momento):
    """Lista de ('mensaje', texto) y ('quiz', dict) para el día d y el momento dado."""
    rng = random.Random(d * 10 + MOMENTOS.index(momento))
    acciones = []

    if d > len(LECCIONES):
        # Se acabaron las lecciones: solo repaso de vocabulario en la tarde.
        if momento == "tarde" and palabras_hasta(d):
            print(f"⚠️  No hay lección para el día {d}: agrega un nuevo bloque. "
                  f"Hoy solo se envía repaso de vocabulario.")
            acciones.append(("mensaje", "🔁 <b>Repaso de vocabulario</b>\n\n"
                                        "Mientras llegan nuevas lecciones, ¡a no olvidar lo aprendido!"))
            acciones += [("quiz", q) for q in quizzes_de_palabras(palabras_hasta(d), PREGUNTAS_REPASO, rng)]
        return acciones

    lec = LECCIONES[d - 1]
    es_repaso = lec.get("tipo") == "repaso"

    if momento == "mañana":
        for texto in lec["mensajes"]:
            acciones.append(("mensaje", texto))

    elif momento == "tarde":
        palabras = lec.get("palabras", [])
        if palabras:
            acciones.append(("mensaje", mensaje_palabras(d, palabras)))
            acciones += [("quiz", q) for q in quizzes_de_palabras(
                palabras, PREGUNTAS_PALABRAS, rng, pool=palabras_hasta(d + 1))]
            acciones += [("quiz", q) for q in repaso_espaciado(d, rng)]
        antiguas = palabras_hasta(d)
        if es_repaso and len(antiguas) >= 4:
            acciones.append(("mensaje", f"☀️ <b>Día {d} · Repaso de vocabulario</b>\n\n"
                                        "Hoy no hay palabras nuevas: veamos cuántas recuerdas 🧠"))
            acciones += [("quiz", q) for q in quizzes_de_palabras(antiguas, PREGUNTAS_REPASO, rng, pool=antiguas)]
        if es_repaso and DICCIONARIO_EN_REPASOS:
            bloques = mensajes_diccionario(d)
            if bloques:
                acciones.append(("fijar", bloques[0]))
                acciones += [("mensaje", b) for b in bloques[1:]]

    elif momento == "noche":
        if lec.get("quizzes"):
            acciones.append(("mensaje", f"🌙 <b>Día {d} · Ejercicios</b> — {lec['titulo']}"))
            acciones += [("quiz", q) for q in lec["quizzes"]]
        if lec.get("practica"):
            acciones.append(("mensaje", mensaje_practica(lec["practica"])))

    return acciones


def envio_completo(d):
    acciones = []
    for m in MOMENTOS:
        acciones += envio(d, m)
    return acciones


# ---------------------------------------------------------------- registro de envíos

def hoy():
    return datetime.now(ZONA).date().isoformat()


def ya_enviados():
    if not REGISTRO.exists():
        return set()
    return {l.strip() for l in REGISTRO.read_text(encoding="utf-8").splitlines() if l.strip()}


def registrar(momento, fecha=None):
    REGISTRO.parent.mkdir(exist_ok=True)
    lineas = sorted(ya_enviados() | {f"{fecha or hoy()} {momento}"})[-300:]
    REGISTRO.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def pendientes_de_hoy():
    """Envíos de hoy cuya hora ya llegó y que todavía no se han hecho, en orden."""
    hora = datetime.now(ZONA).hour
    hechos = ya_enviados()
    momentos = ["mañana"] if MODO == "todo_junto" else list(MOMENTOS)
    return [m for m in momentos
            if hora >= HORA_INICIO[m] and f"{hoy()} {m}" not in hechos]


def automatico():
    d = dia_de_hoy()
    if d < 1:
        print(f"El curso todavía no empieza (comienza el {CONFIG['fecha_inicio']}).")
        return
    pendientes = pendientes_de_hoy()
    if not pendientes:
        print(f"Día {d}: nada pendiente por ahora.")
        return
    for m in pendientes:
        acciones = envio_completo(d) if MODO == "todo_junto" else envio(d, m)
        if acciones:
            enviar(acciones)
        registrar(m)  # se anota apenas termina cada envío
        print(f"✅ Día {d} ({m}) enviado: {len(acciones)} mensajes.")


# ---------------------------------------------------------------- Telegram

def llamar_telegram(metodo, datos):
    token = os.environ["TELEGRAM_TOKEN"].strip()
    url = f"https://api.telegram.org/bot{token}/{metodo}"
    for _ in range(5):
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
    chat_id = os.environ["TELEGRAM_CHAT_ID"].strip()
    for tipo, x in acciones:
        if tipo in ("mensaje", "fijar"):
            enviado = llamar_telegram("sendMessage", {
                "chat_id": chat_id, "text": x, "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
            if tipo == "fijar":
                try:
                    llamar_telegram("pinChatMessage", {
                        "chat_id": chat_id, "message_id": enviado["message_id"],
                        "disable_notification": True,
                    })
                except RuntimeError as e:
                    print("⚠️  No se pudo fijar el mensaje (¿el bot es administrador?):", e)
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
        if tipo in ("mensaje", "fijar"):
            print(("📌 [SE FIJA] " if tipo == "fijar" else "") + x)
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
        print("No veo ningún chat. Escribe en el grupo /start@usuario_de_tu_bot y vuelve a intentar.")
    for cid, nombre in chats.items():
        print(f"{nombre}: {cid}")


# ---------------------------------------------------------------- validación

ETIQUETAS_OK = r"</?(b|i|u|s|code|pre|blockquote|tg-spoiler)>"


def validar():
    errores = []
    if not LECCIONES:
        errores.append("No hay lecciones: falta contenido/bloque01.json")

    def revisar_html(texto, donde):
        sin_etiquetas = re.sub(ETIQUETAS_OK, "", texto)
        if "<" in sin_etiquetas or ">" in sin_etiquetas:
            errores.append(f"{donde}: tiene < o > sueltos (usa &lt; y &gt;)")
        for etiqueta in ("b", "i", "pre", "tg-spoiler", "u", "code"):
            if texto.count(f"<{etiqueta}>") != texto.count(f"</{etiqueta}>"):
                errores.append(f"{donde}: etiqueta <{etiqueta}> sin cerrar")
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
            errores.append(f"{donde}: explicación de más de 200 caracteres ({len(q['explicacion'])})")

    vistas = {}
    for d, lec in enumerate(LECCIONES, 1):
        donde = f"día {d} ({lec.get('_archivo')})"
        for campo in ("titulo", "mensajes"):
            if not lec.get(campo):
                errores.append(f"{donde}: falta '{campo}'")
        for i, p in enumerate(lec.get("palabras", []), 1):
            if not p.get("lat") or not p.get("es"):
                errores.append(f"{donde}, palabra {i}: falta 'lat' o 'es'")
                continue
            if p.get("ejemplo") and not p.get("traduccion"):
                errores.append(f"{donde}, palabra {p['lat']}: ejemplo sin traducción")
            clave = p["lat"].lower()
            if clave in vistas:
                errores.append(f"{donde}: «{p['lat']}» ya estaba en el día {vistas[clave]}")
            vistas[clave] = d
        for par in lec.get("practica", []):
            if len(par) != 2:
                errores.append(f"{donde}: cada práctica debe ser [frase, solución]")
        for m in MOMENTOS:
            acciones = envio(d, m)
            if len(acciones) > 20:
                errores.append(f"{donde}: demasiados mensajes en la {m} ({len(acciones)})")
            for tipo, x in acciones:
                if tipo in ("mensaje", "fijar"):
                    revisar_html(x, f"{donde}, {m}")
                else:
                    revisar_quiz(x, f"{donde}, {m}")

    if errores:
        print("❌ Se encontraron problemas:")
        for e in errores:
            print("  -", e)
        return False
    print(f"✅ Contenido correcto: {len(LECCIONES)} lecciones en {', '.join(ARCHIVOS)}; "
          f"{len(todas_las_palabras())} palabras.")
    return True


# ---------------------------------------------------------------- principal

def main():
    ap = argparse.ArgumentParser(description="Bot de latín para Telegram")
    ap.add_argument("--dia", type=int, help="día a enviar (por defecto: hoy)")
    ap.add_argument("--momento", choices=MOMENTOS + ("todo", "auto"), default="auto",
                    help="qué envío del día (por defecto: según la hora)")
    ap.add_argument("--prueba", action="store_true", help="mostrar sin enviar")
    ap.add_argument("--validar", action="store_true", help="revisar el contenido")
    ap.add_argument("--buscar-chat", action="store_true", help="mostrar chat_id de grupos")
    ap.add_argument("--automatico", action="store_true",
                    help="enviar lo pendiente de hoy según la hora, sin repetir (lo usa GitHub cada hora)")
    args = ap.parse_args()

    if args.validar:
        sys.exit(0 if validar() else 1)
    if args.buscar_chat:
        buscar_chat()
        return
    if args.automatico:
        automatico()
        return

    d = args.dia or dia_de_hoy()
    if d < 1:
        print(f"El curso todavía no empieza (comienza el {CONFIG['fecha_inicio']}).")
        return

    momento = args.momento
    if momento == "auto":
        momento = momento_actual()
        if args.prueba:
            momento = "todo"
    if MODO == "todo_junto" and momento in MOMENTOS:
        if momento != "mañana":
            print("Modo 'todo_junto': todo se envía en la mañana. Nada que enviar ahora.")
            return
        momento = "todo"

    acciones = envio_completo(d) if momento == "todo" else envio(d, momento)
    if not acciones:
        print(f"No hay nada que enviar (día {d}, {momento}).")
        return

    if args.prueba:
        mostrar(acciones)
    else:
        enviar(acciones)
        if d == dia_de_hoy():  # para que el envío automático no lo repita
            for m in (MOMENTOS if momento == "todo" else (momento,)):
                registrar(m)
        print(f"✅ Día {d} ({momento}) enviado: {len(acciones)} mensajes.")


if __name__ == "__main__":
    main()
