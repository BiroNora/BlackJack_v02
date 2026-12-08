import os

os.environ["APP_ENV"] = "test"

from my_app.backend.constans import INITIAL_TOKENS
from my_app.backend.phase_state import PhaseState
import pytest
from my_app.backend.app import app as flask_app, db
from my_app.backend.app import User
from my_app.backend.services.user_service import UserService
from itsdangerous import URLSafeTimedSerializer

@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    flask_app.config.update({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
    })
    with flask_app.app_context():
        db.engine.dispose()
    yield flask_app


@pytest.fixture
def db_session(app):
    """Létrehoz egy tiszta, izolált adatbázist minden egyes teszthez."""
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if not (uri.startswith("sqlite") or "blackjack_test" in uri):
        raise RuntimeError(f"Tiltott adatbázis a tesztben: {uri}")
    
    with app.app_context():
        db.engine.dispose()
        db.create_all()
        yield db.session
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture
def user_service(db_session):
    return UserService(db_session)


@pytest.fixture
def client(app, db_session):
    """Flask test client, amely megosztja a teszt db_session-jét."""
    return app.test_client()


# 0/1
def test_initialize_session_creates_guest_user(client, db_session):
    resp = client.post("/api/initialize_session", json={"idempotency_key": "idem-1"})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data is not None

    user = User.query.filter_by(idempotency_key="idem-1").first()
    assert user is not None
    assert user.is_guest is True
    assert user.tokens == INITIAL_TOKENS
    assert user.current_game_state is not None

    with client.session_transaction() as sess:
        assert sess.get("user_id") == str(user.id)
        assert sess.permanent is True


def test_initialize_session_idempotent_key_returns_existing_user(client, db_session):
    first_resp = client.post(
        "/api/initialize_session", json={"idempotency_key": "  idem-same  "}
    )
    assert first_resp.status_code == 200
    first_user = User.query.filter_by(idempotency_key="idem-same").first()
    assert first_user is not None

    # Új klienssel vagy tiszta sessionnel is ugyanazt a usert kell visszaadnia
    second_resp = client.post(
        "/api/initialize_session", json={"idempotency_key": "idem-same"}
    )
    assert second_resp.status_code == 200
    assert User.query.filter_by(idempotency_key="idem-same").count() == 1

    with client.session_transaction() as sess:
        assert sess.get("user_id") == str(first_user.id)


def test_initialize_session_without_idempotency_key(client, db_session):
    r1 = client.post("/api/initialize_session", json={})
    r2 = client.post("/api/initialize_session", json={})

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert User.query.filter_by(is_guest=True).count() == 2


# 0/2
def test_check_session_not_logged_in(client, db_session):
    resp = client.post("/api/check_session", json={})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "not_logged_in"
    assert data["game_state"] == {"target_phase": PhaseState.LOADING.value}


def test_check_session_logged_in_user_loads_game_and_identity(client, db_session):
    user = User(
        email="player@example.com",
        user_name="player1",
        password_hash="hashed_pw",
        is_guest=False,
        tokens=1500,
    )
    db_session.add(user)
    db_session.commit()

    with client.session_transaction() as sess:
        sess["user_id"] = str(user.id)

    resp = client.post("/api/check_session", json={})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["game_state_hint"] == "SESSION_LOADED"
    assert data["current_tokens"] == 1500
    assert data["is_guest"] is False
    assert data["username"] == "player1"
    assert "client_id" in data
    assert "game_state" in data


def test_check_session_guest_user_omits_username(client, db_session):
    guest = User(
        is_guest=True,
        tokens=1000,
    )
    db_session.add(guest)
    db_session.commit()

    with client.session_transaction() as sess:
        sess["user_id"] = str(guest.id)

    resp = client.post("/api/check_session", json={})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["is_guest"] is True
    assert data["current_tokens"] == 1000
    assert "client_id" in data
    assert "username" not in data


# 0/3
def test_register_invalid_input_returns_ic(client, db_session):
    resp = client.post(
        "/api/register",
        json={
            "email": "nem-jo-email",
            "username": "ab",  # túl rövid
            "password": "weak",  # nem felel meg az erősségi szabálynak
        },
    )

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}
    assert User.query.count() == 0


def test_register_success_sets_session_and_returns_user_data(client, db_session):
    resp = client.post(
        "/api/register",
        json={
            "email": "  newuser@example.com  ",
            "username": "  newuser_01  ",
            "password": "StrongPassword123",
        },
    )

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["game_state_hint"] == "REGISTER_SUCCESS"
    assert data["is_guest"] is False
    assert data["username"] == "newuser_01"
    assert "client_id" in data
    assert "current_tokens" in data
    assert "game_state" in data

    user = User.query.filter_by(email="newuser@example.com").first()
    assert user is not None
    assert user.user_name == "newuser_01"
    assert user.is_guest is False

    with client.session_transaction() as sess:
        assert sess.get("user_id") == str(user.id)
        assert sess.permanent is True


def test_register_duplicate_raises_value_error_code(app, db_session):
    payload = {
        "email": "dup@example.com",
        "username": "dup_user",
        "password": "StrongPassword123",
    }

    client1 = app.test_client()
    first = client1.post("/api/register", json=payload)
    assert first.status_code == 200
    assert first.get_json()["status"] == "success"

    client2 = app.test_client()
    second = client2.post("/api/register", json=payload)
    assert second.status_code == 200
    assert second.get_json() == {"status": "UAE"}


# 0/4
def test_login_invalid_input_returns_ic(client, db_session):
    resp = client.post(
        "/api/login",
        json={"identifier": "", "password": ""},
    )

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}


def test_login_success_with_email_and_username(app, db_session):
    password = "StrongPassword123"

    # Akár regisztráción keresztül is felveheted, hogy biztosan a modell/service saját mezőit használja:
    reg_client = app.test_client()
    reg_resp = reg_client.post(
        "/api/register",
        json={
            "email": "loginuser@example.com",
            "username": "login_user_01",
            "password": password,
        },
    )
    assert reg_resp.status_code == 200
    assert reg_resp.get_json()["status"] == "success"

    # Bejelentkezés emaillel
    client_email = app.test_client()
    resp_email = client_email.post(
        "/api/login",
        json={"identifier": "  loginuser@example.com  ", "password": password},
    )
    assert resp_email.status_code == 200
    data_email = resp_email.get_json()
    assert data_email["status"] == "success"
    assert data_email["game_state_hint"] == "LOGIN_SUCCESS"
    assert data_email["is_guest"] is False

    # Bejelentkezés felhasználónévvel
    client_user = app.test_client()
    resp_user = client_user.post(
        "/api/login",
        json={"identifier": "login_user_01", "password": password},
    )
    assert resp_user.status_code == 200
    data_user = resp_user.get_json()
    assert data_user["status"] == "success"
    assert data_user["game_state_hint"] == "LOGIN_SUCCESS"


def test_login_wrong_password_returns_value_error_code(app, db_session):
    reg_client = app.test_client()
    reg_client.post(
        "/api/register",
        json={
            "email": "wrongpw@example.com",
            "username": "wrongpw_user",
            "password": "CorrectPassword123",
        },
    )

    client = app.test_client()
    resp = client.post(
        "/api/login",
        json={"identifier": "wrongpw@example.com", "password": "BadPassword999"},
    )

    assert resp.status_code == 200
    assert resp.get_json()["status"] in {"IC", "IU"}


# 0/5
def _make_reset_token(app, identifier: str, salt: str = "password-reset-salt") -> str:
    secret_key = app.config.get("SECRET_KEY") or "dev-secret-key"
    app.config["SECRET_KEY"] = secret_key
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(identifier, salt=salt)


def test_reset_password_invalid_token_returns_400(client, db_session):
    resp = client.post(
        "/api/reset_password/not-a-valid-token",
        json={"password": "NewStrongPassword123"},
    )

    assert resp.status_code == 400
    assert resp.get_json() == {"error": "The link is invalid or has expired."}


def test_reset_password_expired_token_returns_400(app, client, db_session, monkeypatch):
    token = _make_reset_token(app, "resetuser@example.com")

    # 301 másodpercet szimulálunk a token kiadása után
    import time as time_mod

    real_time = time_mod.time()
    monkeypatch.setattr(time_mod, "time", lambda: real_time + 301)

    resp = client.post(
        f"/api/reset_password/{token}",
        json={"password": "NewStrongPassword123"},
    )

    assert resp.status_code == 400
    assert resp.get_json() == {"error": "The link is invalid or has expired."}


def test_reset_password_missing_password_returns_ic(app, client, db_session):
    token = _make_reset_token(app, "resetuser@example.com")

    resp = client.post(
        f"/api/reset_password/{token}",
        json={"password": "   "},
    )

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}


def test_reset_password_unknown_user_returns_ic(app, client, db_session):
    token = _make_reset_token(app, "nonexistent@example.com")

    resp = client.post(
        f"/api/reset_password/{token}",
        json={"password": "NewStrongPassword123"},
    )

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}


def test_reset_password_success_updates_password_and_returns_state(app, db_session):
    old_password = "OldPassword123"
    new_password = "NewPassword456"
    email = "reset_ok@example.com"

    reg_client = app.test_client()
    reg_resp = reg_client.post(
        "/api/register",
        json={
            "email": email,
            "username": "reset_ok_user",
            "password": old_password,
        },
    )
    assert reg_resp.status_code == 200
    assert reg_resp.get_json()["status"] == "success"

    token = _make_reset_token(app, email)

    reset_client = app.test_client()
    resp = reset_client.post(
        f"/api/reset_password/{token}",
        json={"password": new_password},
    )

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["game_state_hint"] == "PASSWORD_SUCCESSFULLY_CHANGED"
    assert data["is_guest"] is False

    # Ellenőrizzük, hogy az új jelszóval már működik a login
    login_client = app.test_client()
    login_resp = login_client.post(
        "/api/login",
        json={"identifier": email, "password": new_password},
    )
    assert login_resp.status_code == 200
    assert login_resp.get_json()["status"] == "success"


# 0/6
def test_forgot_password_empty_identifier_returns_ic(client, db_session):
    resp = client.post("/api/forgot_password", json={"identifier": "   "})

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}


def test_forgot_password_unknown_user_returns_ic(client, db_session):
    resp = client.post(
        "/api/forgot_password", json={"identifier": "nobody@example.com"}
    )

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "IC"}


def test_forgot_password_success_generates_valid_token_and_initializes_game(
    app, db_session
):
    secret_key = app.config.get("SECRET_KEY") or "dev-secret-key"
    app.config["SECRET_KEY"] = secret_key

    email = "forgot_ok@example.com"
    reg_client = app.test_client()
    reg_resp = reg_client.post(
        "/api/register",
        json={
            "email": email,
            "username": "forgot_ok_user",
            "password": "StrongPassword123",
        },
    )
    assert reg_resp.status_code == 200
    assert reg_resp.get_json()["status"] == "success"

    fp_client = app.test_client()
    resp = fp_client.post("/api/forgot_password", json={"identifier": f"  {email}  "})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["current_tokens"] == INITIAL_TOKENS
    assert data["is_guest"] is False
    assert "client_id" in data
    assert "game_state" in data
    assert isinstance(data["token"], str) and len(data["token"]) > 0

    serializer = URLSafeTimedSerializer(secret_key)
    decoded_identifier = serializer.loads(
        data["token"], salt="password-reset-salt", max_age=300
    )
    assert decoded_identifier == email


def test_forgot_password_rate_limit_exceeded(app, db_session):
    email = "ratelimit@example.com"
    reg_client = app.test_client()
    reg_client.post(
        "/api/register",
        json={
            "email": email,
            "username": "ratelimit_user",
            "password": "StrongPassword123",
        },
    )

    fp_client = app.test_client()
    statuses = [
        fp_client.post("/api/forgot_password", json={"identifier": email}).status_code
        for _ in range(6)
    ]

    assert statuses[:5] == [200, 200, 200, 200, 200]
    assert statuses[5] == 429


# 0/7
def test_handle_conflict_missing_session_ids_returns_expired_token(client, db_session):
    with client.session_transaction() as sess:
        sess["pending_target_user_id"] = "some-target-id"

    resp = client.post("/api/handle_conflict", json={"version_new": True})

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "EXPIRED_TOKEN"}

    with client.session_transaction() as sess:
        assert "pending_target_user_id" not in sess


def test_handle_conflict_success_updates_session_and_sets_betting_phase(
    app, db_session, user_service, monkeypatch
):
    c1 = app.test_client()
    r1 = c1.post(
        "/api/register",
        json={
            "email": "current_conflict@example.com",
            "username": "current_conflict_u",
            "password": "StrongPassword123",
        },
    )
    assert r1.status_code == 200

    c2 = app.test_client()
    r2 = c2.post(
        "/api/register",
        json={
            "email": "target_conflict@example.com",
            "username": "target_conflict_u",
            "password": "StrongPassword123",
        },
    )
    assert r2.status_code == 200

    with c1.session_transaction() as s1:
        current_id = s1["user_id"]
    with c2.session_transaction() as s2:
        target_id = s2["user_id"]

    target_user = (
        db_session.query(User)
        .filter_by(id=int(target_id) if str(target_id).isdigit() else target_id)
        .first()
        or db_session.query(User).filter_by(email="target_conflict@example.com").first()
    )
    assert target_user is not None

    monkeypatch.setattr(
        user_service.__class__,
        "handle_conflict",
        lambda self, cur_id, tgt_id, ver_new: target_user,
    )

    with c1.session_transaction() as sess:
        sess["user_id"] = current_id
        sess["pending_target_user_id"] = str(target_user.id)

    resp = c1.post("/api/handle_conflict", json={"version_new": True})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["game_state_hint"] == "CONFLICT_SUCCESSFULLY_RESOLVED"
    assert data["is_guest"] is False
    assert "game_state" in data
    assert "client_id" in data

    with c1.session_transaction() as sess:
        assert "pending_target_user_id" not in sess
        assert sess.get("user_id") == str(target_user.id)


def test_handle_conflict_service_value_error_returns_status_code(
    app, db_session, user_service, monkeypatch
):
    monkeypatch.setattr(
        user_service.__class__,
        "handle_conflict",
        lambda self, cur_id, tgt_id, ver_new: (_ for _ in ()).throw(
            ValueError("CONFLICT")
        ),
    )

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = "user-1"
        sess["pending_target_user_id"] = "user-2"

    resp = client.post("/api/handle_conflict", json={"version_new": False})

    assert resp.status_code == 200
    assert resp.get_json() == {"status": "CONFLICT"}
