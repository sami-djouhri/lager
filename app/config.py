from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "sqlite:////app/data/app.db"

    # OpenFoodFacts
    OPENFOODFACTS_TIMEOUT_SEC: int = 3

    DEFAULT_OWNER_SUB: str = ""

    # Native Apps: HS256-Backend-JWT (aud=lager-api) vom saganta-auth-service.
    # Muss == SAGANTA_BACKEND_SECRET des auth-service sein (Wert NUR in der .env des Wirts).
    # Leer => Bearer-Auth deaktiviert (nur Header/Default-Pfad, bisheriges Verhalten).
    SAGANTA_BACKEND_SECRET: str = ""

    # Echtheitsnachweis fuer den X-Saganta-Sub-Header (app/tenant_auth.py).
    # Eigenes Geheimnis je Dienst: wer das Lager lesen darf, soll damit nicht
    # automatisch Kalender und Post lesen duerfen.
    # Leer => bisheriges Verhalten, Header gilt ungeprueft.
    # TENANT_HEADER_ENFORCE: 0 = beobachten und protokollieren, 1 = 401 erzwingen.
    # Erst scharf schalten, wenn die Protokolle ueber Tage still bleiben.
    LAGER_TENANT_SECRET: str = ""
    TENANT_HEADER_ENFORCE: int = 0

    LAGER_HEADERLOS_SCHREIBER: str = ""

    # marktdienst (node1, cross-host → Host-IP; Container-DNS gilt nur same-network)
    # Optionale Anbindung an marktdienst (Marktwert von Elektronik). Leer =
    # Merkmal aus, der Marktwert bleibt dann leer. Adresse gehoert in die .env:
    # sie zeigt auf einen Rechner, den es nur in dieser Installation gibt.
    MARKTDIENST_BASE_URL: str = ""
    MARKTDIENST_TIMEOUT_SEC: float = 30.0
    # X-API-Key für marktdienst; Wert liegt NUR in der host-kanonischen .env
    MARKTDIENST_API_KEY: str = ""
    MARKTDIENST_CACHE_TTL_MINUTES: int = 720
    # Verkaufsstelle (Engine `/api/engine/v1/verkauf`, Konsument `lager`). Token NUR
    # in der .env, angelegt von marktdienst `scripts/engine-token-anlegen.sh lager`.
    # Leer => der Knopf „zu Marktdienst" bleibt aus.
    MARKTDIENST_ENGINE_TOKEN: str = ""
    # Wohin der Verweis im Browser fuehrt (der Dienst ruft ueber MARKTDIENST_BASE_URL).
    MARKTDIENST_WEB_URL: str = "https://marktdienst.home.arpa"
    # Marktwert >= Threshold + nicht in aktiver Nutzung => Verkaufsempfehlung (Portfolio)
    RESALE_THRESHOLD_EUR: float = 50.0

    # medien-Katalog (Bereich Filme & Medien, Stufe 5). Adresse steht im
    # Homelab-Override, der Schluessel NUR in der .env (Gegenstueck in medien:
    # secrets/lager_token, beide angelegt von scripts/medien-schluessel.sh).
    # Leer => der Bereich steht ausgegraut mit einem Satz.
    MEDIEN_BASE_URL: str = ""
    MEDIEN_TOKEN: str = ""
    MEDIEN_TIMEOUT_SEC: float = 5.0
    # Wohin ein Verweis im Browser fuehrt (Titel in medien). Der Dienst selbst
    # ruft ueber MEDIEN_BASE_URL, der Browser erreicht nur den .home-Namen.
    MEDIEN_WEB_URL: str = "https://medien.home.arpa"

    # Event Spine (life-ops-api POST /api/events)
    LIFE_OPS_URL: str = "http://life-ops-api:8000"
    EVENT_SOURCE: str = "lager"
    EVENT_EMISSION_ENABLED: bool = True
    EVENT_EMIT_TIMEOUT_SEC: float = 2.0

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()
