# 🎮 ¿Qué jugamos?

Aplicación web full-stack para grupos de amigos que resuelve la eterna pregunta de cada llamada: **¿qué juegos tenemos todos en común hoy?**

Cruza automáticamente las bibliotecas de **Steam** de los miembros conectados, integra **juegos de navegador** y títulos de **otras plataformas** (Epic Games, Riot, Game Pass, etc.), y permite dejar la decisión en manos de una ruleta aleatoria.

🔗 **Demo en vivo:** [https://que-jugamos.onrender.com](https://que-jugamos.onrender.com)

---

## ✨ Funcionalidades principales

* **Autenticación con Discord (OAuth2):** inicio de sesión en un clic con detección automática de tu cuenta de Steam vinculada en Discord (o vinculación manual por SteamID / URL de perfil).
* **Grupos persistentes con consentimiento:** crea múltiples grupos, comparte enlaces de invitación (`/?join=CODIGO`) o invita directamente a tus amigos de Steam. Los usuarios invitados deben **aceptar o rechazar** antes de participar y pueden salir del grupo cuando quieran.
* **Control de "En llamada":** activa o desactiva rápidamente quién está disponible en ese momento para recalcular los juegos en común al instante.
* **Intersección de bibliotecas de Steam con caché:** calcula los juegos compartidos con desglose de horas jugadas por integrante, acceso directo para abrir el juego (`steam://run/...`) y sistema de caché en PostgreSQL para evitar saturar la Steam Web API.
* **Favoritos (★) y Ocultos (🚫) por grupo:** destaca los juegos predilectos del grupo arriba de la lista y oculta programas o títulos que no quieran volver a ver. Incluye filtros de *Solo jugados*, *Solo favoritos* y *Solo ocultos*.
* **Juegos de navegador y otras plataformas:**
  * **🌐 Web:** agrega juegos con enlace directo (Gartic Phone, Skribbl.io, Codenames, etc.) disponibles automáticamente para todos.
  * **🕹️ Otras plataformas:** suma títulos de Epic Games, Riot, Battle.net o Game Pass; cada integrante marca **"Lo tengo"** y el juego entra en la intersección solo cuando todos los que están en llamada lo poseen.
* **🎲 Ruleta aleatoria:** elige un juego al azar respetando los filtros activos, los favoritos y excluyendo automáticamente los ocultos.

---

## 🛠️ Stack tecnológico

| Capa | Tecnología |
| :--- | :--- |
| **Frontend** | HTML5, CSS3, JavaScript (Vanilla ES6+) |
| **Backend** | Python 3, FastAPI, SQLAlchemy, Pydantic, HTTPX |
| **Base de datos** | PostgreSQL (hospedada en [Neon](https://neon.tech)) |
| **APIs externas** | Steam Web API, Discord OAuth2 API |
| **Despliegue** | [Render](https://render.com) con despliegue continuo desde GitHub y HTTPS |

---

## 🧱 Arquitectura y modelo de datos

El backend actúa como proxy seguro hacia la **Steam Web API** y **Discord OAuth2**, administrando sesiones, caché de bibliotecas y persistencia en PostgreSQL mediante las siguientes entidades principales:

* `User`: perfil de Discord (`discord_id`, nombre, avatar) y `steam_id` vinculado.
* `Group` & `GroupMember`: grupos persistentes, códigos de invitación, estado de membresía (`pending` / `accepted`) y flag `in_call`.
* `GroupGamePreference`: estado de favorito (`is_favorite`) y oculto (`is_hidden`) por grupo mediante clave unificada (`steam:<appid>` o `custom:<id>`).
* `GroupCustomGame` & `CustomGameOwner`: juegos web y de otras plataformas con registro de qué miembros marcaron "Lo tengo".
* Caché de bibliotecas de Steam para reducir latencia y llamadas repetidas a la API externa (con botón manual para forzar actualización).

---

## 📁 Estructura del proyecto

```text
├── backend/
│   ├── main.py         # Punto de entrada FastAPI, rutas estáticas y arranque de tablas
│   ├── database.py     # Conexión SQLAlchemy con PostgreSQL (Neon)
│   ├── models.py       # Modelos relacionales (Users, Groups, Preferences, CustomGames)
│   ├── auth.py         # Flujo Discord OAuth2 y manejo de sesiones
│   ├── steam.py        # Integración con Steam Web API, resolución de SteamID y caché
│   └── groups.py       # Endpoints de grupos, invitaciones, preferencias e intersección
├── frontend/
│   ├── index.html      # Interfaz principal SPA
│   ├── styles.css      # Estilos dark-mode y responsive
│   └── app.js          # Estado en cliente, filtros, ruleta y consumo de la API
├── requirements.txt
└── README.md
