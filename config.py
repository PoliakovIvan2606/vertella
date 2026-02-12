# config.py - ПРАВИЛЬНЫЙ ВАРИАНТ

# Способ 1: С .env файлом (если он есть)
try:
    from dotenv import load_dotenv

    load_dotenv()  # Загружает из файла .env

    import os

    BOT_TOKEN = os.getenv('BOT_TOKEN')

    if not BOT_TOKEN:
        raise ValueError("❌ Токен не найден в .env файле!")

except ImportError:
    # Способ 2: Если dotenv не установлен
    print("⚠️  Библиотека dotenv не установлена, используем прямой токен")

    # 🔐 ВСТАВЬ СВОЙ ТОКЕН ПРЯМО ЗДЕСЬ:
    BOT_TOKEN = "7123456789:AAHdqTcvz1hcsPqtr0j-mkSDiPm6YuFQNfg"