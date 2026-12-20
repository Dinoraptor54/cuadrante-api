# -*- coding: utf-8 -*-
"""
Script de validación de configuración para simular un arranque en producción.

Lee los parámetros desde variables de entorno (sin credenciales incrustadas)
y nunca ejecuta nada ni abre conexiones al importarse.
"""

import os
import sys

# Asegurar que la raíz del proyecto esté en sys.path al ejecutarse directamente
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _enmascarar_url_bd(url: str) -> str:
    """Oculta la contraseña de una URL de base de datos antes de mostrarla."""
    if not url or "://" not in url or "@" not in url:
        return url or "(no definida)"
    esquema, resto = url.split("://", 1)
    credenciales, destino = resto.rsplit("@", 1)
    usuario = credenciales.split(":", 1)[0] if ":" in credenciales else credenciales
    return f"{esquema}://{usuario}:***@{destino}"


def main() -> int:
    """Valida la configuración de producción usando solo variables de entorno."""
    entorno = os.getenv("ENVIRONMENT", "production")
    database_url = os.getenv("DATABASE_URL", "")
    secret_key = os.getenv("SECRET_KEY", "")
    allowed_origins = os.getenv("ALLOWED_ORIGINS", "https://ejemplo.invalid")

    # Solo cargar valores de ejemplo no funcionales en memoria si se ejecuta este script
    os.environ["ENVIRONMENT"] = entorno
    if not database_url:
        os.environ["DATABASE_URL"] = "postgresql://usuario:clave@ejemplo.invalid:5432/cuadrante"
    if not secret_key:
        os.environ["SECRET_KEY"] = ""
    os.environ["ALLOWED_ORIGINS"] = allowed_origins

    print("Simulando validación de configuración de producción (sin conexión a BD)...")
    print("=" * 60)
    print(f"ENVIRONMENT: {os.environ['ENVIRONMENT']}")
    print(f"DATABASE_URL: {_enmascarar_url_bd(database_url) if database_url else '(no definida; usando ejemplo no funcional)'}")
    print(f"SECRET_KEY: {'definida (' + str(len(secret_key)) + ' chars)' if secret_key else '(no definida)'}")
    print(f"ALLOWED_ORIGINS: {os.environ['ALLOWED_ORIGINS']}")
    print("=" * 60)

    if not database_url or not secret_key:
        print("Define DATABASE_URL y SECRET_KEY en tu entorno antes de simular producción real.")

    try:
        from config import validate_settings

        if validate_settings():
            print("VALIDACION EXITOSA: la configuración cumple las reglas de arranque.")
            return 0
        print("VALIDACION FALLIDA: la app abortaría el arranque con esta configuración.")
        return 1
    except ImportError:
        print("Error de importación. Ejecuta este script desde la raíz del proyecto.")
        return 1
    except Exception as exc:
        print(f"Excepción inesperada: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
