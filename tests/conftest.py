import os
from cryptography.fernet import Fernet


if not os.getenv("TIKTOK_TOKEN_ENCRYPTION_KEY"):
    os.environ["TIKTOK_TOKEN_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
