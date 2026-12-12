"""Create local-only database and session credentials on first setup."""
from pathlib import Path
from secrets import token_hex


def main():
    path = Path(__file__).resolve().parents[1] / ".env"
    try:
        with path.open("x", encoding="utf-8") as env:
            password = token_hex(20)
            env.write(f"ORVIA_DB_PASSWORD={password}\n")
            env.write(f"DATABASE_URL=postgresql+psycopg://orvia:{password}@127.0.0.1:55438/orvia\n")
            env.write(f"ORVIA_SESSION_SECRET={token_hex(32)}\n")
            env.write("OPENROUTER_MODEL=openai/gpt-6-luna\nOPENROUTER_FALLBACK_MODEL=openai/gpt-6-luna\n"
                      "OPENROUTER_SPECIALIST_MODEL=openai/gpt-6-luna\n")
    except FileExistsError:
        print("El proyecto ya tiene su configuración local.")
    else:
        print("Configuración local creada.")


if __name__ == "__main__":
    main()
