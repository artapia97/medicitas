# MediCitas

Aplicación web para gestionar las citas de un centro médico con varias especialidades. Un administrador registra especialidades, médicos, pacientes y citas, y el personal del centro puede consultar la agenda del día desde una vista pública, sin iniciar sesión, disponible solo desde la red interna.

El código de la aplicación fue generado con un asistente de IA a partir del diseño que está en `docs/diseno.md`.

## Tecnologías

- **Backend:** Python 3.14, FastAPI, SQLAlchemy 2, Pydantic v2, SQLite, PyJWT y bcrypt.
- **Frontend:** HTML, CSS y JavaScript sin frameworks.

El mismo servidor expone la API REST en `/api` y sirve las pantallas web.

## Funcionalidades

- Inicio de sesión del administrador con JWT.
- Gestión de especialidades, médicos y pacientes (crear, editar, activar y desactivar).
- Registro de citas en turnos de 30 minutos, de lunes a sábado: mañana de 08:00 a 13:00 y tarde de 14:00 a 17:00.
- Control de estado de las citas: agendada, cancelada, atendida o no asistió, con observaciones.
- Agenda pública por fecha (hoy por defecto) y filtrable por médico, accesible solo desde las redes internas configuradas.

## Requisitos

- Windows con PowerShell.
- Python 3.14 o superior.
- Git.

Para verificar la versión de Python:

```powershell
python --version