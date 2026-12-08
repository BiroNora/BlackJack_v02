import hmac

from my_app.backend.constans import (
    ERROR_CODES,
    INITIAL_TOKENS,
    MINIMUM_BET,
    TOTAL_INITIAL_CARDS,
)
import os
import logging
import math
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from itsdangerous import URLSafeTimedSerializer
from my_app.backend.validators import is_valid_login_input, is_valid_registration_input
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timedelta, timezone

from my_app.backend.models import db, User
from my_app.backend.services.user_service import UserService
from my_app.backend.game import Game
from my_app.backend.game_serializer import GameSerializer
from my_app.backend.phase_state import PhaseState

load_dotenv()

# =========================================================================
# FLASK APPLICATION BASICS
# =========================================================================
base_dir = os.path.dirname(os.path.abspath(__file__))
static_path = os.path.join(base_dir, "my_app", "react", "dist")

app = Flask(__name__, static_folder=static_path, template_folder=static_path)
app.config["SECRET_KEY"] = os.environ.get(
    "FLASK_SECRET_KEY", "default-dev-secret-key-NEVER-USE-IN-PROD"
)
# Session permanencia beállítása
# app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=31)  # Például 31 nap
# app.config["SESSION_COOKIE_SECURE"] = False

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=31)
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("VERCEL", "False") == "True"
app.config["SESSION_COOKIE_HTTPONLY"] = True

# Flask limiter inicializálás
limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=[
        "200 per day",
        "50 per hour",
    ],  # Alapértelmezett korlátok az egész appra
    storage_uri="memory://",  # Memóriában tárolja a számlálót
)

# =========================================================================
# DATABASE SETUP (NEON POSTGRES)
# =========================================================================
APP_ENV = os.environ.get("APP_ENV", "production").strip().lower()
PROD_DB_URL = os.environ.get(
    "DATABASE_URL_SIMPLE", "postgresql://player:pass@localhost:5433/blackjack_game"
)
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://player:pass@localhost:5433/blackjack_test"
)

if APP_ENV == "test":
    DATABASE_URL = TEST_DB_URL
else:
    DATABASE_URL = PROD_DB_URL

app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

# Logging finomhangolás
log = logging.getLogger("werkzeug")
log.setLevel(logging.ERROR)

with app.app_context():
    db.create_all()


# =========================================================================
# AUTH DECORATORS
# =========================================================================
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id:
            return (
                jsonify(
                    {
                        "error": "ERROR: Invalid user session.",
                        "game_state_hint": "INVALID_USER_SESSION",
                    }
                ),
                401,
            )

        user = db.session.get(User, user_id)
        if not user:
            session.pop("user_id", None)
            return (
                jsonify(
                    {
                        "error": "ERROR: Invalid user session.",
                        "game_state_hint": "INVALID_USER_SESSION",
                    }
                ),
                401,
            )

        user.last_activity = datetime.now(timezone.utc)

        return f(user=user, *args, **kwargs)

    return decorated_function


def with_game_state(f):
    @wraps(f)
    def decorated_function(user, *args, **kwargs):
        # 1. Alapvető ellenőrzés
        if not user.current_game_state:
            return (
                jsonify(
                    {
                        "error": "Game state not initialized.",
                        "game_state_hint": "MISSING_GAME_STATE",
                    }
                ),
                400,
            )

        # 2. IDEMPOTENCIA ELLENŐRZÉS
        # Megpróbáljuk kiszedni a kulcsot a JSON body-ból
        data = request.get_json(silent=True) or {}
        ikey = data.get("idempotency_key")

        # Deszerializálunk (szükség van rá az idempotens válaszhoz is)
        game = Game.deserialize(user.current_game_state)

        if ikey and user.idempotency_key == ikey:
            # Ha a kulcs egyezik, nem futtatjuk le a függvényt (f),
            # csak visszaadjuk az aktuális állapotot.
            return (
                jsonify(
                    {
                        "status": "success",
                        "idempotent": True,
                        "current_tokens": user.tokens,
                        "game_state": GameSerializer.serialize_by_context(
                            game, request.path
                        ),
                    }
                ),
                200,
            )

        # 3. A végpont végrehajtása
        kwargs["user"] = user
        kwargs["game"] = game

        response = f(*args, **kwargs)

        # 4. Automatikus mentés és Idempotencia kulcs frissítése
        status_code = 200
        if isinstance(response, tuple):
            status_code = response[1]
        elif hasattr(response, "status_code"):
            status_code = response.status_code

        if 200 <= status_code < 300:
            user.current_game_state = game.serialize()
            # Itt mentjük el az új kulcsot, hogy a következő azonos kérést már megfogjuk
            if ikey:
                user.idempotency_key = ikey
            db.session.commit()

        return response

    return decorated_function


def with_user_service(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        db_session = db.session
        service = UserService(db_session)

        # Hozzáadjuk a user_service-t a paraméterekhez
        kwargs["user_service"] = service

        return f(*args, **kwargs)

    return decorated_function


def api_error_handler(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        try:
            return f(*args, **kwargs)  # Meghívjuk az eredeti végpont függvényt

        except ValueError as e:
            error_msg = str(e)
            db.session.rollback()

            if error_msg in ERROR_CODES:
                return jsonify({"status": error_msg}), 200

            game = kwargs.get("game")
            user = kwargs.get("user")

            response_data = {
                "status": "error",
                "message": str(e),
                "game_state_hint": "CLIENT_ERROR_SPECIFIC",
            }

            if game:
                # Hiba esetén is a kontextusnak megfelelő állapotot küldjük
                response_data["game_state"] = GameSerializer.serialize_by_context(
                    game, request.path
                )
            if user:
                response_data["current_tokens"] = user.tokens

            return jsonify(response_data), 400

        except Exception as e:
            db.session.rollback()
            print(f"Váratlan szerver hiba az API végponton: {e}")
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "CRITICAL SERVER ERROR",
                        "game_state_hint": "SERVER_ERROR_GENERIC",
                    }
                ),
                500,
            )

    return decorated_function


# =========================================================================
# HELPER FOR API's
# =========================================================================
def _load_or_init_user_game(
    user: User, user_service, commit_if_created: bool = False
) -> Game:
    raw_game = user.current_game_state
    if raw_game:
        return (
            Game.deserialize(raw_game)
            if isinstance(raw_game, (dict, str))
            else raw_game
        )

    game = Game()
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    if commit_if_created:
        user_service.db.commit()
    return game


def finalize_auth_state_response(
    state,
    user_service,
    extra_payload=None,
    include_user_identity=False,
    game_state_hint=None,
):
    if state["status"] == "CONFLICT":
        target_user = state["target_user"]
        guest_user = state["guest_user"]

        if target_user:
            session["pending_target_user_id"] = str(target_user.id)
            session.permanent = True

        target_phase = PhaseState.CONFLICT
        if guest_user and guest_user.current_game_state:
            raw_game = guest_user.current_game_state
            game = (
                Game.deserialize(raw_game)
                if isinstance(raw_game, (dict, str))
                else raw_game
            )

            game.target_phase = target_phase
            guest_user.current_game_state = game.serialize()
            flag_modified(guest_user, "current_game_state")
            user_service.db.commit()

        payload = {
            "status": state["status"],
            "game_state": {"target_phase": target_phase.value},
            "conflict_data": {
                "existing_user": {
                    "balance": target_user.tokens if target_user else 0,
                },
                "current_session": {
                    "balance": guest_user.tokens if guest_user else 0,
                },
            },
        }
        if game_state_hint:
            payload["game_state_hint"] = game_state_hint
        if extra_payload:
            payload.update(extra_payload)
        return jsonify(payload), 200

    user = state["user"]
    session["user_id"] = str(user.id)
    session.permanent = True

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    game.target_phase = PhaseState.BETTING
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    user_service.db.commit()

    payload = {
        "status": "success",
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "current_tokens": user.tokens,
        "is_guest": user.is_guest,
        "username": user.user_name,
        "client_id": user.client_id,
    }
    if include_user_identity:
        payload["username"] = user.user_name
        payload["client_id"] = user.client_id
    if game_state_hint:
        payload["game_state_hint"] = game_state_hint
    if extra_payload:
        payload.update(extra_payload)
    return jsonify(payload), 200


def _build_init_session_response(user: User) -> dict:
    raw_game = user.current_game_state
    game = (
        Game.deserialize(raw_game)
        if isinstance(raw_game, (dict, str))
        else (raw_game or Game())
    )

    return {
        "status": "success",
        "client_id": user.client_id,
        "tokens": user.tokens,
        "is_guest": user.is_guest,
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "game_state_hint": "USER_SESSION_INITIALIZED",
        "total_initial_cards": TOTAL_INITIAL_CARDS,
    }


def _build_user_success_response(
    user: User,
    game: Game,
    extra_payload: dict | None = None,
    include_user_identity: bool = False,
    game_state_hint: str | None = None,
) -> tuple:
    payload = {
        "status": "success",
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "current_tokens": user.tokens if user.tokens is not None else 0,
        "is_guest": bool(user.is_guest),
    }

    if include_user_identity:
        payload["client_id"] = user.client_id
        if not user.is_guest and user.user_name is not None:
            payload["username"] = user.user_name

    if game_state_hint is not None:
        payload["game_state_hint"] = game_state_hint

    if extra_payload:
        payload.update(extra_payload)

    return jsonify(payload), 200


@app.route("/")
def index():
    return render_template("index.html")


# =========================================================================
# GAME API ENDPOINTS
# =========================================================================
# 0/1
@app.route("/api/initialize_session", methods=["POST"])
@api_error_handler
def initialize_session():
    """
    Új, hitelesítés nélküli vendég session inicializálása.
    """
    data = request.get_json() or {}
    raw_key = data.get("idempotency_key")
    clean_key = (
        raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else None
    )

    if clean_key:
        existing_user = User.query.filter_by(idempotency_key=clean_key).first()
        if existing_user:
            session["user_id"] = str(existing_user.id)
            session.permanent = True
            return jsonify(_build_init_session_response(existing_user)), 200

    initial_game = Game()
    initial_game.is_session_init = True

    user = User(
        is_guest=True,
        tokens=INITIAL_TOKENS,
        current_game_state=initial_game.serialize(),
        idempotency_key=clean_key,
    )

    try:
        db.session.add(user)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if clean_key:
            existing_user = User.query.filter_by(idempotency_key=clean_key).first()
            if existing_user:
                session["user_id"] = str(existing_user.id)
                session.permanent = True
                return jsonify(_build_init_session_response(existing_user)), 200
        raise

    session["user_id"] = str(user.id)
    session.permanent = True
    return jsonify(_build_init_session_response(user)), 200


# 0/2
@app.route("/api/check_session", methods=["POST"])
@api_error_handler
@with_user_service
def check_session(user_service):
    user = user_service.handle_check_session(session, request)

    if not user:
        return (
            jsonify(
                {
                    "status": "not_logged_in",
                    "game_state": {"target_phase": PhaseState.LOADING.value},
                }
            ),
            200,
        )

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="SESSION_LOADED"
    )


# 0/3
@app.route("/api/register", methods=["POST"])
@api_error_handler
@with_user_service
def handle_register(user_service):
    data = request.get_json() or {}
    email = data.get("email")
    username = data.get("username")
    password = data.get("password")

    clean_email = email.strip() if isinstance(email, str) else ""
    clean_username = username.strip() if isinstance(username, str) else ""
    current_user_id = session.get("user_id")

    if not is_valid_registration_input(clean_email, clean_username, password):
        return jsonify({"status": "IC"}), 200

    try:
        user = user_service.handle_user_register(
            clean_email, clean_username, password, current_user_id
        )
    except ValueError as e:
        error_code = str(e)
        return jsonify({"status": error_code}), 200

    session["user_id"] = str(user.id)
    session.permanent = True

    game = _load_or_init_user_game(user, user_service, commit_if_created=True)
    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="REGISTER_SUCCESS"
    )


# 0/4
@app.route("/api/login", methods=["POST"])
@api_error_handler
@with_user_service
def handle_login(user_service):
    data = request.get_json() or {}
    identifier = data.get("identifier")
    password = data.get("password")

    clean_identifier = identifier.strip() if isinstance(identifier, str) else identifier

    if not is_valid_login_input(clean_identifier, password):
        return jsonify({"status": "IC"}), 200

    current_user_id = session.get("user_id")

    try:
        state = user_service.handle_user_login(
            clean_identifier, password, current_user_id
        )
    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    return finalize_auth_state_response(
        state, user_service, include_user_identity=True, game_state_hint="LOGIN_SUCCESS"
    )


# 0/5
@app.route("/api/reset_password/<token>", methods=["POST"])
@api_error_handler
@with_user_service
def reset_password(token, user_service):
    if not token or not str(token).strip():
        return jsonify({"status": "IC"}), 200

    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])

    # I. Jelszóváltoztatás
    try:
        # A token 5 percig (300 másodpercig) érvényes
        identifier = serializer.loads(token, salt="password-reset-salt", max_age=300)
    except Exception:
        return jsonify({"error": "The link is invalid or has expired."}), 400

    data = request.get_json() or {}
    new_password = data.get("password")

    if not new_password or not new_password.strip():
        return jsonify({"status": "IC"}), 200

    # régi mentett van-e
    target_user = user_service.get_user_by_identifier(identifier)
    if not target_user:
        return jsonify({"status": "IC"}), 200

    user_service.update_password(target_user, new_password)

    # II. User/ek ellenőrzése
    # jelenlegi
    current_user_id = session.get("user_id")

    try:
        state = user_service.resolve_session_and_game_on_auth(
            target_user, current_user_id
        )
    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    return finalize_auth_state_response(
        state,
        user_service,
        include_user_identity=True,
        game_state_hint="PASSWORD_SUCCESSFULLY_CHANGED",
    )


# 0/6
@app.route("/api/forgot_password", methods=["POST"])
@limiter.limit(
    "5 per minute",
    key_func=lambda: (
        val.strip()
        if isinstance(
            val := (request.get_json(silent=True) or {}).get("identifier"), str
        )
        and val.strip()
        else get_remote_address()
    ),
)
@api_error_handler
@with_user_service
def forgot_password(user_service):
    data = request.get_json(silent=True) or {}
    identifier = data.get("identifier")
    clean_identifier = identifier.strip() if isinstance(identifier, str) else ""
    if not clean_identifier:
        return jsonify({"status": "IC"}), 200

    user = user_service.get_user_by_identifier(clean_identifier)
    if not user:
        return jsonify({"status": "IC"}), 200

    raw_game = user.current_game_state

    has_game_state = raw_game is not None and raw_game != {}
    if isinstance(raw_game, dict):
        game = Game.deserialize(raw_game)
    else:
        game = Game()

    if not has_game_state:
        game.clear_up()
        game.deck = [None] * TOTAL_INITIAL_CARDS
        user.current_game_state = game.serialize()
        flag_modified(user, "current_game_state")

    db.session.commit()

    try:
        serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])
        token = serializer.dumps(clean_identifier, salt="password-reset-salt")
    except Exception:
        return jsonify({"status": "IC"}), 200

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": INITIAL_TOKENS,
                "is_guest": user.is_guest,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "token": token,
                "client_id": user.client_id,
            }
        ),
        200,
    )


# 0/7
@app.route("/api/handle_conflict", methods=["POST"])
@api_error_handler
@with_user_service
def handle_conflict(user_service):
    data = request.get_json() or {}
    version_new = data.get("version_new")

    current_user_id = session.get("user_id")
    target_user_id = session.get("pending_target_user_id")  # régi adat

    if not target_user_id or not current_user_id:
        session.pop("pending_target_user_id", None)
        return jsonify({"status": "EXPIRED_TOKEN"}), 200

    try:
        user = user_service.handle_conflict(
            current_user_id, target_user_id, version_new
        )
    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    session.pop("pending_target_user_id", None)
    session["user_id"] = str(
        user.id
    )  # Frissítjük a sessiont a végleges célfiók ID-jára

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    game.target_phase = PhaseState.BETTING
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    user_service.db.commit()

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="CONFLICT_SUCCESSFULLY_RESOLVED",
    )


# 1
@app.route("/api/bet", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def bet(user, game):
    data = request.get_json() or {}
    bet_amount = data.get("bet", 0)

    if not isinstance(bet_amount, (int, float)) or bet_amount < MINIMUM_BET:
        raise ValueError(f"Bet must be at least {MINIMUM_BET}.")

    if user.tokens < bet_amount:
        raise ValueError("Insufficient tokens.")

    game.set_bet(bet_amount)
    game.set_bet_list(bet_amount)
    user.tokens -= bet_amount

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="BET_SUCCESSFULLY_PLACED",
    )


# 2
@app.route("/api/retake_bet", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def retake_bet(user, game):
    current_bet_list = game.get_bet_list()
    if not current_bet_list:
        raise ValueError("No bet to retake.")

    amount_to_return = game.retake_bet_from_bet_list()

    if amount_to_return > 0:
        user.tokens += amount_to_return

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="BET_SUCCESSFULLY_RETAKEN",
    )


# 3
@app.route("/api/create_deck", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def create_deck(user, game):
    game.create_deck()

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="DECK_CREATED"
    )


# 4
@app.route("/api/start_game", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def start_game(user, game):
    game.initialize_new_round()

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="NEW_ROUND_INITIALIZED"
    )


# 5
@app.route("/api/ins_request", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def ins_request(user, game):
    bet = game.get_bet()
    insurance_amount = math.ceil(bet / 2)

    if user.tokens < insurance_amount:
        raise ValueError("Insufficient tokens.")

    ins = game.insurance_request()
    user.tokens += ins

    return _build_user_success_response(
        user, game, game_state_hint="INSURANCE_PROCESSED"
    )


# 6
@app.route("/api/hit", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def hit(user, game):
    game.hit(False, False)

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="HIT_RECIEVED"
    )


# 7
@app.route("/api/double_request", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def double_request(user, game):
    bet_amount_to_double = game.get_bet()

    if user.tokens < bet_amount_to_double:
        raise ValueError("Insufficient tokens.")

    amount_deducted = game.double_request()
    user.tokens -= amount_deducted
    game.hit(True, False)

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="DOUBLE_RECIEVED"
    )


# 8
@app.route("/api/stand_and_rewards", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def stand_and_rewards(user, game):
    game.stand(False)
    token_change = game.rewards()
    user.tokens = (user.tokens or 0) + token_change
    flag_modified(user, "current_game_state")

    next_pre_phase = (
        PhaseState.OUT_OF_TOKENS.value
        if (user.tokens or 0) <= 0
        else PhaseState.BETTING.value
    )

    serialized_game = GameSerializer.serialize_by_context(game, request.path)
    serialized_game["pre_phase"] = next_pre_phase

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="REWARDS_PROCESSED",
        extra_payload={"game_state": serialized_game},
    )


# SPLIT part
# 9
@app.route("/api/split_request", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def split_request(user, game):
    bet_amount = game.get_bet()

    if user.tokens < bet_amount:
        raise ValueError("Insufficient tokens.")

    if not game.can_split(game.player["hand"]) or len(game.players) > 3:
        raise ValueError("Split not possible.")

    game.split_hand()
    user.tokens = (user.tokens or 0) - bet_amount

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="SPLIT_PROCESSED"
    )


# 10
@app.route("/api/add_to_players_list_by_stand", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def add_to_players_list_by_stand(user, game):
    game.add_to_players_list_by_stand()

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="NEXT_SPLIT_HAND_ADDED"
    )


# 11
@app.route("/api/add_split_player_to_game", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def add_split_player_to_game(user, game):
    if not game.players:
        raise ValueError("No more split hands.")

    game.add_split_player_to_game()

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="NEXT_SPLIT_HAND_ACTIVATED",
    )


# 12
@app.route("/api/add_player_from_players", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def add_player_from_players(user, game):
    if not game.players:
        raise ValueError("No more split hands.")

    game.add_player_from_players()

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="NEXT_SPLIT_HAND_CAUGTH"
    )


# 13
@app.route("/api/split_hit", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def split_hit(user, game):
    game.hit(False, True)

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="SPLIT_HIT_RECIEVED"
    )


# 14
@app.route("/api/split_double_request", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def split_double_request(user, game):
    bet_amount_to_double = game.get_bet()

    if user.tokens < bet_amount_to_double:
        raise ValueError("Insufficient tokens.")

    amount_deducted = game.double_request()
    user.tokens -= amount_deducted
    game.hit(True, True)

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="SPLIT_DOUBLE_RECIEVED"
    )


# 15
@app.route("/api/split_stand_and_rewards", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def split_stand_and_rewards(user, game):
    game.stand(True)
    token_change = game.rewards()
    user.tokens = (user.tokens or 0) + token_change
    flag_modified(user, "current_game_state")

    game_data = GameSerializer.serialize_by_context(game, request.path)
    players = game_data.get("players") or []

    game_data["pre_phase"] = (
        PhaseState.OUT_OF_TOKENS.value
        if (user.tokens or 0) <= 0 and len(players) == 0
        else PhaseState.BETTING.value
    )

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="SPLIT_REWARDS_RECEIVED",
        extra_payload={"game_state": game_data},
    )


# 16
@app.route("/api/set_restart", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def set_restart(user, game):
    game.restart_game()

    user.tokens = INITIAL_TOKENS

    return _build_user_success_response(user, game, game_state_hint="HIT_RESTART")


# 17
@app.route("/api/force_restart", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def force_restart_by_client_id(user, game):
    session.clear()
    session["user_id"] = user.id
    session.permanent = True

    game.restart_game()

    user.current_game_state = game.serialize()
    user.idempotency_key = None

    db.session.commit()

    return _build_user_success_response(
        user, game, game_state_hint="FORCE_RESTART_SUCCESSFUL"
    )


# 18
@app.route("/api/recover_game_state", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def recover_game_state(user, game):
    game.is_session_init = False
    user.current_game_state = game.serialize()

    db.session.commit()

    return _build_user_success_response(
        user, game, game_state_hint="RECOVERY_DATA_LOADED"
    )


# 19
@app.route("/api/clear_game_state", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def clear_game_state(user, game):
    game.clear_game_state()

    # Idempotencia törlése, hogy az új kör tiszta lappal induljon
    user.idempotency_key = None

    return _build_user_success_response(
        user, game, game_state_hint="GAME STATE CLEARED"
    )


# 20 dedicated cron
@app.route("/api/cron/cleanup-guests", methods=["GET"])
@with_user_service
def cron_cleanup_guests(user_service):
    # Vercel Cron biztonsági ellenőrzés
    auth_header = request.headers.get("Authorization") or ""
    cron_secret = os.environ.get("CRON_SECRET")
    expected_header = f"Bearer {cron_secret}" if cron_secret else ""

    if not expected_header or not hmac.compare_digest(auth_header, expected_header):
        return jsonify({"error": "Unauthorized"}), 401

    try:
        deleted_count = user_service.delete_old_guests()
        return (
            jsonify(
                {
                    "status": "success",
                    "message": f"Successfully deleted {deleted_count} old guest accounts.",
                }
            ),
            200,
        )
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


# 21
@app.route("/api/update_username", methods=["POST"])
@api_error_handler
@with_user_service
def update_username(user_service):
    data = request.get_json() or {}
    new_username = data.get("username")
    current_user_id = session.get("user_id")

    if not current_user_id:
        return jsonify({"status": "IC"}), 200

    user = user_service.db.query(User).get(current_user_id)
    if not user:
        return jsonify({"status": "IC"}), 200

    updated_user = user_service.update_username(user, new_username)
    if not updated_user:
        return jsonify({"status": "IC"}), 200

    game = _load_or_init_user_game(user, user_service, commit_if_created=True)

    return _build_user_success_response(
        user, game, include_user_identity=True, game_state_hint="USERNAME_UPDATED"
    )


# 22
@app.route("/error_page", methods=["GET"])
def error_page():
    return render_template("error.html")
