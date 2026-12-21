# 🎮 ¿Qué jugamos?

Aplicación web full-stack para grupos de amigos que resuelve el clásico "¿qué jugamos hoy?". Permite iniciar sesión con Discord, detectar automáticamente la cuenta de Steam vinculada, armar grupos compartidos y calcular la intersección de bibliotecas de Steam entre quienes están en llamada.

## Características principales

- **Autenticación con Discord OAuth2 (Backend):** sesiones firmadas con cookies seguras y detección automática del `SteamID64` mediante el scope `connections`.
- **Grupos persistentes con invitación:** creación de grupos en PostgreSQL y enlaces de invitación (`/?join=CODIGO`) que unen al usuario automáticamente tras iniciar sesión.
- **Integración con Steam Web API + Caché:** consulta bibliotecas y lista de amigos desde el backend (protegiendo la API Key y evitando CORS) con caché de 6 horas en PostgreSQL.
- **Intersección y ruleta:** calcula juegos en común ordenados por actividad del grupo, desglose de horas por jugador, filtros en vivo y lanzamiento directo con `steam://run/<appid>`.

## Stack tecnológico

- **Frontend:** HTML5, CSS3, JavaScript Vanilla
- **Backend:** Python, FastAPI, SQLAlchemy, HTTPX
- **Base de datos:** PostgreSQL (Neon)
- **Despliegue:** Oracle Cloud (Ubuntu) + Caddy (HTTPS automático)

## Instalación local

1. Clona el repositorio:

```bash
git clone [https://github.com/TU_USUARIO/que-jugamos.git](https://github.com/TU_USUARIO/que-jugamos.git)
cd que-jugamos
```

2. Crea y activa el entorno virtual:

```bash
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / Mac:
source venv/bin/activate
```

3. Instala las dependencias:

```bash
pip install -r requirements.txt
```

4. Copia `.env.example` a `.env` y completa tus credenciales de Neon, Steam y Discord.

5. Inicia el servidor local:

```bash
uvicorn backend.main:app --reload
```

La aplicación quedará disponible en `http://localhost:8000` y la documentación interactiva de la API en `http://localhost:8000/docs`.