# Bot de latín para Telegram 🏛️

Cada día el bot publica en tu grupo:

- **5 palabras nuevas** con un mini-quiz
- **una lección de gramática** cada 5 días, con ejercicios
- **un repaso** de palabras antiguas cada 7 días

Todo es automático y gratis: GitHub ejecuta el bot una vez al día, sin que tengas un computador encendido.

Viene con **4 semanas de contenido** (140 palabras y 6 lecciones). Después se agrega más (ver el final de este archivo).

---

## Paso 1 · Crear el bot en Telegram

1. En Telegram, busca **@BotFather** y escríbele `/newbot`.
2. Elige un nombre (por ejemplo «Magister Latinus») y un usuario que termine en `bot` (por ejemplo `magister_latinus_bot`).
3. BotFather te da un **token** parecido a `123456789:AAH...`. **Guárdalo y no se lo muestres a nadie**: quien lo tenga controla tu bot.

## Paso 2 · Crear el grupo y agregar el bot

1. Crea un grupo en Telegram y agrega a tu bot como miembro.
2. Hazlo **administrador** del grupo (así puede enviar quizzes sin problemas).
3. Escribe cualquier mensaje en el grupo, por ejemplo `/start`.

## Paso 3 · Averiguar el ID del grupo

En tu computador, dentro de esta carpeta:

```bash
pip install -r requirements.txt
```

En Windows (PowerShell):
```powershell
$env:TELEGRAM_TOKEN="AQUÍ_TU_TOKEN"
python bot.py --buscar-chat
```

En Mac / Linux:
```bash
TELEGRAM_TOKEN="AQUÍ_TU_TOKEN" python bot.py --buscar-chat
```

Aparecerá algo como `Latín cada día: -1001234567890`. Ese número (con el signo menos) es tu **chat_id**.

> Si no aparece nada: escribe otro mensaje en el grupo y vuelve a ejecutarlo.

## Paso 4 · Probar en tu computador

Ver lo que se enviaría el día 1, **sin enviarlo**:
```bash
python bot.py --dia 1 --prueba
```

Enviar de verdad el día 1 al grupo (Windows):
```powershell
$env:TELEGRAM_TOKEN="AQUÍ_TU_TOKEN"
$env:TELEGRAM_CHAT_ID="-1001234567890"
python bot.py --dia 1
```

## Paso 5 · Elegir la fecha de inicio

Abre `config.json` y cambia `"fecha_inicio"` al día en que quieres que empiece el curso (formato `AAAA-MM-DD`). Ese día se envía el día 1, al siguiente el día 2, y así.

## Paso 6 · Dejarlo automático con GitHub (gratis)

1. Crea una cuenta en <https://github.com> si no tienes.
2. Crea un repositorio nuevo, **privado** (por ejemplo `bot-latin`).
3. Sube todos los archivos de esta carpeta, **incluida la carpeta oculta `.github`**. Lo más fácil es con GitHub Desktop, o arrastrando los archivos en la web.
4. En el repositorio entra a **Settings → Secrets and variables → Actions → New repository secret** y crea dos secretos:
   - `TELEGRAM_TOKEN` → tu token
   - `TELEGRAM_CHAT_ID` → el id del grupo
5. Entra a la pestaña **Actions** y, si te lo pide, actívalas.

Listo ✅ El bot publicará todos los días a las **9:17 de Chile** en verano (8:17 en invierno). Para cambiar la hora, edita la línea `cron` en `.github/workflows/latin.yml` (la hora está en UTC).

**Para enviar un día a mano** (por ejemplo, para probar o si un día falló): pestaña **Actions → Latín diario → Run workflow**. Ahí puedes escribir el número de día o dejarlo vacío para enviar el de hoy.

> Nota: GitHub a veces ejecuta las tareas programadas con algunos minutos de retraso. Es normal.

---

## Agregar más contenido

**Palabras** → `contenido/vocabulario.json`. Agrega más bloques al final, con el mismo formato:

```json
{"lat": "rex, regis (m.)", "es": "rey", "ejemplo": "Rex regnat.", "traduccion": "El rey reina."}
```

`ejemplo` y `traduccion` son opcionales. Cada 5 palabras forman un día.

**Lecciones** → `contenido/lecciones.json`. Cada lección tiene `mensajes` (textos) y `quizzes`. En los textos puedes usar `<b>negrita</b>`, `<i>cursiva</i>` y `<pre>tablas</pre>`. En los quizzes, `correcta` es la posición de la respuesta buena, empezando desde 0.

Después de editar, revisa que no haya errores:
```bash
python bot.py --validar
```
(GitHub también lo revisa antes de cada envío; si hay un error, no envía nada y te avisa por correo.)

**Material sugerido para seguir** (es de dominio público, así que puedes usarlo libremente):
- *Latin for Beginners*, de B. L. D'Ooge (1909), gratis en Project Gutenberg. Las lecciones 7 en adelante siguen su mismo orden: 2.ª conjugación, el verbo *sum*, adjetivos en -er, pronombres…
- *Dickinson College Core Latin Vocabulary*: las ~1000 palabras más frecuentes del latín.

Si en el día 29 aún no agregas palabras, el bot no se cae: sigue enviando repasos diarios con las palabras ya aprendidas, y GitHub muestra un aviso.
