import { test, expect, Page } from "@playwright/test";

const BASE_URL = "http://localhost:5173";
const TOTAL_INITIAL_CARDS = 104;
const INITIAL_TOKENS = 1000;

let userCounter = 0;

function makeFreshUser(prefix = "player") {
  userCounter += 1;
  const suffix = `${Date.now()}_${userCounter}`;
  return {
    username: `${prefix}_${suffix}`,
    email: `${prefix}_${suffix}@example.com`,
    initialPassword: "Password123",
    resetPassword: "Auth2026",
  };
}

async function createFreshUser(page: Page, prefix = "player") {
  const user = makeFreshUser(prefix);

  await page.context().clearCookies();
  await page.goto(BASE_URL, { waitUntil: "networkidle" });

  const loginOrSaveBtn = page.getByRole("button", {
    name: /log in to save your scores/i,
  });
  await expect(loginOrSaveBtn).toBeVisible({ timeout: 5000 });
  await loginOrSaveBtn.click();

  const signUpSwitch = page.getByText(/don't have an account\?\s*sign up!/i);
  await expect(signUpSwitch).toBeVisible();
  await signUpSwitch.click();

  await page.getByLabel(/^email$/i).fill(user.email);
  await page.getByLabel(/^password$/i).fill(user.initialPassword);
  await page.getByLabel(/^user name$/i).fill(user.username);

  const registerResponsePromise = page.waitForResponse(
    (res) =>
      res.url().includes("/api/register") &&
      res.request().method() === "POST",
  );

  await page.getByRole("button", { name: /^register$/i }).click();
  const response = await registerResponsePromise;
  expect(response.status()).toBe(200);

  await expect(page.locator(".auth-card")).toBeHidden();

  return user;
}


test.describe("Initial check_session", () => {
  test("megnyitáskor lefut a check_session és not_logged_in / LOADING állapotot ad vissza", async ({
    page,
  }) => {
    await page.context().clearCookies();

    const checkSessionPromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/check_session") &&
        res.request().method() === "POST",
    );

    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    const response = await checkSessionPromise;
    expect(response.status()).toBe(200);

    const body = await response.json();
    expect(body).toEqual({
      status: "not_logged_in",
      game_state: {
        target_phase: "LOADING",
      },
    });

    await expect(
      page.getByRole("button", { name: /log in to save your scores/i }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: /no, thanks/i }),
    ).toBeVisible();
  });
});

test.describe("Guest session via No, thanks", () => {
  test("No, thanks kattintásra lefut az initialize_session és betölt a BETTING nézet", async ({
    page,
  }) => {
    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // A Loading komponens 350 ms után jeleníti meg a gombokat (+ fade animáció)
    const noThanksBtn = page.getByRole("button", { name: /no, thanks/i });
    await expect(noThanksBtn).toBeVisible({ timeout: 5000 });

    const initSessionPromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/initialize_session") &&
        res.request().method() === "POST",
    );

    await noThanksBtn.click();

    const response = await initSessionPromise;
    expect(response.status()).toBe(200);

    const body = await response.json();
    expect(body.status).toBe("success");
    expect(body.is_guest).toBe(true);
    expect(body.tokens).toBe(1000);
    expect(body.total_initial_cards).toBe(104);
    expect(body.game_state?.target_phase).toBe("BETTING");
    expect(body.game_state?.deck_len).toBe(104);

    await expect(page.getByText(/player's bank:\s*1,000/i)).toBeVisible();
    await expect(page.getByText(/cards:\s*104/i)).toBeVisible();
    await expect(page.getByText(/log in\s*\/\s*sign up/i)).toBeVisible();
  });
});

test.describe("Registration flow via Log in to save your scores", () => {
  test("Log in gombra kattintva megnyílik az AuthModal, Sign up-ra váltva regisztrál és lefut a /api/register", async ({
    page,
  }) => {
    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. Kattintás a 'Log in to save your scores' gombra
    const loginOrSaveBtn = page.getByRole("button", {
      name: /log in to save your scores/i,
    });
    await expect(loginOrSaveBtn).toBeVisible({ timeout: 5000 });
    await loginOrSaveBtn.click();

    // 2. Váltás regisztrációs módra a "Don't have an account? Sign up!" szövegen
    const signUpSwitch = page.getByText(/don't have an account\?\s*sign up!/i);
    await expect(signUpSwitch).toBeVisible();
    await signUpSwitch.click();

    // Egyedi adatok, hogy ismételt futtatásnál ne ütközzön már létező userrel
    const uniqueSuffix = Date.now();
    const testEmail = `player_${uniqueSuffix}@example.com`;
    const testUsername = `player_${uniqueSuffix}`;
    const testPassword = "Password123";

    // 3. Regisztrációs mezők kitöltése
    await page.getByLabel(/^email$/i).fill(testEmail);
    await page.getByLabel(/^password$/i).fill(testPassword);
    await page.getByLabel(/^user name$/i).fill(testUsername);

    const registerResponsePromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/register") &&
        res.request().method() === "POST",
    );

    // 4. Regisztráció elküldése a 'Register' gombra kattintva
    await page.getByRole("button", { name: /^register$/i }).click();

    const response = await registerResponsePromise;
    expect(response.status()).toBe(200);

    const body = await response.json();
    expect(body.status).toBe("success");
    expect(body.is_guest).toBe(false);
    expect(body.username).toBe(testUsername);
    expect(body.game_state_hint).toBe("REGISTER_SUCCESS");
    expect(body.game_state?.target_phase).toBe("BETTING");

    // 5. Ellenőrizzük, hogy a modál bezárult és megjelenik a felhasználónév a BETTING nézetben (Cards)
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = testUsername.slice(0, 12);
    const profileLink = page.getByRole("link", {
      name: new RegExp(expectedPrefix, "i"),
    });
    await expect(profileLink).toBeVisible();
    await expect(profileLink).toContainText("'s profile");
  });
});

test.describe("Auth flows (Register & Login) on blackjack_test", () => {
  const uniqueSuffix = Date.now();
  const testEmail = `player_${uniqueSuffix}@example.com`;
  const testUsername = `player_${uniqueSuffix}`;
  const testPassword = "Password123";

  test("Új felhasználó regisztrációja az AuthModal regisztrációs nézetén (/api/register)", async ({
    page,
  }) => {
    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    const loginOrSaveBtn = page.getByRole("button", {
      name: /log in to save your scores/i,
    });
    await expect(loginOrSaveBtn).toBeVisible({ timeout: 5000 });
    await loginOrSaveBtn.click();

    const signUpSwitch = page.getByText(/don't have an account\?\s*sign up!/i);
    await expect(signUpSwitch).toBeVisible();
    await signUpSwitch.click();

    await page.getByLabel(/^email$/i).fill(testEmail);
    await page.getByLabel(/^password$/i).fill(testPassword);
    await page.getByLabel(/^user name$/i).fill(testUsername);

    const registerResponsePromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/register") &&
        res.request().method() === "POST",
    );

    await page.getByRole("button", { name: /^register$/i }).click();

    const response = await registerResponsePromise;
    expect(response.status()).toBe(200);

    const body = await response.json();
    expect(body.status).toBe("success");
    expect(body.is_guest).toBe(false);
    expect(body.username).toBe(testUsername);
    expect(body.game_state_hint).toBe("REGISTER_SUCCESS");
    expect(body.game_state?.target_phase).toBe("BETTING");

    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = testUsername.slice(0, 12);
    const profileLink = page.getByRole("link", {
      name: new RegExp(expectedPrefix, "i"),
    });
    await expect(profileLink).toBeVisible();
    await expect(profileLink).toContainText("'s profile");
  });

  test("Bejelentkezés meglévő fiókkal tiszta sessionből (/api/login)", async ({
    page,
  }) => {
    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    const loginOrSaveBtn = page.getByRole("button", {
      name: /log in to save your scores/i,
    });
    await expect(loginOrSaveBtn).toBeVisible({ timeout: 5000 });
    await loginOrSaveBtn.click();

    await page.getByLabel(/email or user name/i).fill(testUsername);
    await page.getByLabel(/^password$/i).fill(testPassword);

    const loginResponsePromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/login") && res.request().method() === "POST",
    );

    await page.getByRole("button", { name: /^log in$/i }).click();

    const response = await loginResponsePromise;
    expect(response.status()).toBe(200);

    const body = await response.json();
    expect(body.status).toBe("success");
    expect(body.is_guest).toBe(false);
    expect(body.username).toBe(testUsername);

    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = testUsername.slice(0, 12);
    const profileLink = page.getByRole("link", {
      name: new RegExp(expectedPrefix, "i"),
    });
    await expect(profileLink).toBeVisible();
    await expect(profileLink).toContainText("'s profile");
  });
});

test.describe("Forgot password flow (no conflict)", () => {
  test("Létező felhasználó elfelejtett jelszavának cseréje után azonnal beenged", async ({
    page,
  }) => {
    const user = await createFreshUser(page, "fp_clean");

    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. AuthModal megnyitása
    const loginOrSaveBtn = page.getByRole("button", {
      name: /log in to save your scores/i,
    });
    await expect(loginOrSaveBtn).toBeVisible({ timeout: 5000 });
    await loginOrSaveBtn.click();

    // 2. Azonosító kitöltése és 'Forgot password?' indítása
    await page
      .getByRole("textbox", { name: /email or user name/i })
      .fill(user.username);
    await page.getByText(/forgot password\?/i).click();

    // 3. Új jelszó mezők kitöltése és megerősítése
    await page
      .getByRole("textbox", { name: /^new password$/i })
      .fill(user.resetPassword);
    const reenterInput = page.getByRole("textbox", {
      name: /re-enter new password/i,
    });
    await reenterInput.fill(user.resetPassword);

    // Ha a jelszócsere külön API végpontra megy, érdemes megvárni a válaszát
    const resetResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    await reenterInput.press("Enter");
    const response = await resetResponsePromise;
    const body = await response.json();

    expect(body.status).toBe("success");
    expect(body.is_guest).toBe(false);

    // 4. Konfliktus nélkül bezárul a modál, és már bent is van a profil linkkel
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = user.username.slice(0, 12);
    const profileLink = page.getByRole("link", {
      name: new RegExp(expectedPrefix, "i"),
    });
    await expect(profileLink).toBeVisible();
    await expect(profileLink).toContainText("'s profile");
  });
});

test.describe("Login with CONFLICT and decision ('No')", () => {
  test("Aktív vendégállapot melletti bejelentkezés CONFLICT-ot dob, és a 'No' döntés után a megfelelő állapottal enged tovább", async ({
    page,
  }) => {
    const user = await createFreshUser(page, "lc_no");

    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. Vendég session + nem-alapállapot létrehozása (tét + kör indítás + opcionális Stand)
    await page.getByRole("button", { name: /^no, thanks$/i }).click();
    await page.getByRole("button", { name: /^100$/i }).click();
    await page.getByRole("button", { name: /start game/i }).click();

    const standBtn = page.getByRole("button", { name: /^stand$/i });
    await expect(standBtn).toBeVisible();
    await standBtn.click();

    // 2. Auth megnyitása a BETTING nézet 'Log in / Sign up' linkjén keresztül
    await page.getByRole("link", { name: /log in \/ sign up/i }).click();

    // 3. Bejelentkezés beküldése a létező fiókkal
    await page
      .getByRole("textbox", { name: /email or user name/i })
      .fill(user.username);
    const passwordInput = page.getByRole("textbox", { name: /^password$/i });
    await passwordInput.fill(user.initialPassword);

    const loginResponsePromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/login") && res.request().method() === "POST",
    );

    await passwordInput.press("Enter");

    const loginResponse = await loginResponsePromise;
    expect(loginResponse.status()).toBe(200);
    const loginBody = await loginResponse.json();
    expect(loginBody.status).toBe("CONFLICT");

    // 4. Döntés a konfliktusnál: 'No' (meglévő felhasználó egyenlegének megtartása)
    const existingUserBalance = loginBody.conflict_data?.existing_user?.balance;
    const guestSessionBalance =
      loginBody.conflict_data?.current_session?.balance;

    expect(typeof existingUserBalance).toBe("number");
    expect(typeof guestSessionBalance).toBe("number");

    const decisionResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    const noBtn = page.getByRole("button", { name: /^no$/i });
    await expect(noBtn).toBeVisible();
    await noBtn.click();

    const decisionResponse = await decisionResponsePromise;
    const decisionBody = await decisionResponse.json();

    // 5. Döntés utáni nézet/állapot ellenőrzése
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = user.username.slice(0, 12);
    await expect(
      page.getByRole("link", { name: new RegExp(expectedPrefix, "i") }),
    ).toBeVisible();

    // Backend válaszban a tokenek egyezzenek a conflict_data.existing_user.balance értékkel
    if (typeof decisionBody.current_tokens === "number") {
      expect(decisionBody.current_tokens).toBe(existingUserBalance);
    }

    // UI-on is a régi (existing_user) token-egyenleg jelenjen meg a Player's bank részen
    const expectedFormattedBalance = existingUserBalance.toLocaleString("en-US");
    const bankLocator = page.locator(".bank");
    await expect(bankLocator).toBeVisible();
    await expect(bankLocator).toContainText(expectedFormattedBalance);

    // Cards komponensben a deck-count egyezzen az INITIAL cards (TOTAL_INITIAL_CARDS) értékkel
    const deckCountLocator = page.locator("#cards .deck-count");
    await expect(deckCountLocator).toBeVisible();
    await expect(deckCountLocator).toHaveText(String(TOTAL_INITIAL_CARDS));
  });
});

test.describe("Login with CONFLICT and decision ('Yes')", () => {
  test("Aktív vendégállapot melletti bejelentkezés CONFLICT-ot dob, és a 'Yes' döntés után a szerverválasz szerinti állapottal enged tovább", async ({
    page,
  }) => {
    const user = await createFreshUser(page, "lc_yes");

    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. Vendég session + nem-alapállapot létrehozása (tét + kör indítás + Stand)
    await page.getByRole("button", { name: /^no, thanks$/i }).click();
    await page.getByRole("button", { name: /^100$/i }).click();
    await page.getByRole("button", { name: /start game/i }).click();

    const standBtn = page.getByRole("button", { name: /^stand$/i });
    await expect(standBtn).toBeVisible();
    await standBtn.click();

    // 2. Auth megnyitása a 'Log in / Sign up' linkjén keresztül
    await page.getByRole("link", { name: /log in \/ sign up/i }).click();

    // 3. Bejelentkezés beküldése a létező fiókkal
    await page
      .getByRole("textbox", { name: /email or user name/i })
      .fill(user.username);
    const passwordInput = page.getByRole("textbox", { name: /^password$/i });
    await passwordInput.fill(user.initialPassword);

    const loginResponsePromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/login") && res.request().method() === "POST",
    );

    await passwordInput.press("Enter");

    const loginResponse = await loginResponsePromise;
    expect(loginResponse.status()).toBe(200);
    const loginBody = await loginResponse.json();
    expect(loginBody.status).toBe("CONFLICT");

    const guestSessionBalance =
      loginBody.conflict_data?.current_session?.balance;

    // 4. Döntés a konfliktusnál: 'Yes' (aktuális session / játékállapot megtartása)
    const decisionResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    const yesBtn = page.getByRole("button", { name: /^yes$/i });
    await expect(yesBtn).toBeVisible();
    await yesBtn.click();

    const decisionResponse = await decisionResponsePromise;
    const decisionBody = await decisionResponse.json();

    // 5. Döntés utáni nézet/állapot ellenőrzése a szerverválasz alapján
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = user.username.slice(0, 12);
    await expect(
      page.getByRole("link", { name: new RegExp(expectedPrefix, "i") }),
    ).toBeVisible();

    // Várt token-egyenleg: elsődlegesen a döntés utáni szerverválaszból, fallbackként a current_session.balance-ból
    const expectedBankTokens =
      typeof decisionBody.current_tokens === "number"
        ? decisionBody.current_tokens
        : typeof decisionBody.game_state?.tokens === "number"
          ? decisionBody.game_state.tokens
          : guestSessionBalance;

    if (typeof expectedBankTokens === "number") {
      const expectedFormattedBalance = expectedBankTokens.toLocaleString("en-US");
      const bankLocator = page.locator(".bank");
      await expect(bankLocator).toBeVisible();
      await expect(bankLocator).toContainText(expectedFormattedBalance);
    }

    // Várt pakliméret a szerverválaszból (ha a decisionBody tartalmazza)
    const expectedDeckLen =
      typeof decisionBody.game_state?.deck_len === "number"
        ? decisionBody.game_state.deck_len
        : typeof decisionBody.deck_len === "number"
          ? decisionBody.deck_len
          : undefined;

    const deckCountLocator = page.locator("#cards .deck-count");
    await expect(deckCountLocator).toBeVisible();
    if (typeof expectedDeckLen === "number") {
      await expect(deckCountLocator).toHaveText(String(expectedDeckLen));
    }
  });
});

test.describe("Forgot password with CONFLICT and decision ('No')", () => {
  test("Aktív vendégállapot melletti jelszó-visszaállítás CONFLICT-ot dob, és a 'No' döntés után a régi állapottal enged tovább", async ({
    page,
  }) => {
    const user = await createFreshUser(page, "fpc_no");

    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. Vendég session + nem-alapállapot létrehozása (tét + kör indítás + Stand)
    await page.getByRole("button", { name: /^no, thanks$/i }).click();
    await page.getByRole("button", { name: /^100$/i }).click();
    await page.getByRole("button", { name: /start game/i }).click();

    const standBtn = page.getByRole("button", { name: /^stand$/i });
    await expect(standBtn).toBeVisible();
    await standBtn.click();

    // 2. Auth megnyitása, felhasználónév megadása, majd 'Forgot password?'
    await page.getByRole("link", { name: /log in \/ sign up/i }).click();
    await page
      .getByRole("textbox", { name: /email or user name/i })
      .fill(user.username);
    await page.getByText(/forgot password\?/i).click();

    // 3. Új jelszó megadása és beküldése -> CONFLICT válasz várása
    const newPasswordInput = page.getByRole("textbox", {
      name: /^new password$/i,
      exact: true,
    });
    await newPasswordInput.fill(user.resetPassword);

    const reenterPasswordInput = page.getByRole("textbox", {
      name: /re-enter new password/i,
    });
    await reenterPasswordInput.fill(user.resetPassword);

    const resetResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    await reenterPasswordInput.press("Enter");

    const resetResponse = await resetResponsePromise;
    const conflictBody = await resetResponse.json();
    expect(conflictBody.status).toBe("CONFLICT");

    // 4. Döntés a konfliktusnál: 'No' (meglévő felhasználó régi egyenlegének/állapotának megtartása)
    const existingUserBalance =
      conflictBody.conflict_data?.existing_user?.balance;
    const guestSessionBalance =
      conflictBody.conflict_data?.current_session?.balance;

    expect(typeof existingUserBalance).toBe("number");
    expect(typeof guestSessionBalance).toBe("number");

    const decisionResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    const noBtn = page.getByRole("button", { name: /^no$/i });
    await expect(noBtn).toBeVisible();
    await noBtn.click();

    const decisionResponse = await decisionResponsePromise;
    const decisionBody = await decisionResponse.json();

    // 5. Döntés utáni nézet/állapot ellenőrzése
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = user.username.slice(0, 12);
    await expect(
      page.getByRole("link", { name: new RegExp(expectedPrefix, "i") }),
    ).toBeVisible();

    if (typeof decisionBody.current_tokens === "number") {
      expect(decisionBody.current_tokens).toBe(existingUserBalance);
    }

    const expectedFormattedBalance = existingUserBalance.toLocaleString("en-US");
    const bankLocator = page.locator(".bank");
    await expect(bankLocator).toBeVisible();
    await expect(bankLocator).toContainText(expectedFormattedBalance);

    const deckCountLocator = page.locator("#cards .deck-count");
    await expect(deckCountLocator).toBeVisible();
    await expect(deckCountLocator).toHaveText(String(TOTAL_INITIAL_CARDS));
  });
});

test.describe("Forgot password with CONFLICT and decision ('Yes')", () => {
  test("Aktív vendégállapot melletti jelszó-visszaállítás CONFLICT-ot dob, és a 'Yes' döntés után a szerverválasz szerinti állapottal enged tovább", async ({
    page,
  }) => {
    const user = await createFreshUser(page, "fpc_yes");

    await page.context().clearCookies();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });

    // 1. Vendég session + nem-alapállapot létrehozása (tét + kör indítás + Stand)
    await page.getByRole("button", { name: /^no, thanks$/i }).click();
    await page.getByRole("button", { name: /^100$/i }).click();
    await page.getByRole("button", { name: /start game/i }).click();

    const standBtn = page.getByRole("button", { name: /^stand$/i });
    await expect(standBtn).toBeVisible();
    await standBtn.click();

    // 2. Auth megnyitása, felhasználónév megadása, majd 'Forgot password?'
    await page.getByRole("link", { name: /log in \/ sign up/i }).click();
    await page
      .getByRole("textbox", { name: /email or user name/i })
      .fill(user.username);
    await page.getByText(/forgot password\?/i).click();

    // 3. Új jelszó megadása és beküldése ('Confirm') -> CONFLICT válasz várása
    const resetForm = page.locator("form").filter({ hasText: /new password/i });
    const firstPasswordInput = resetForm.locator("#password");
    await firstPasswordInput.fill(user.resetPassword);
    await firstPasswordInput.press("Tab");

    const reenterPasswordInput = page.getByRole("textbox", {
      name: /re-enter new password/i,
    });
    await reenterPasswordInput.fill(user.resetPassword);

    const resetResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    await page.getByRole("button", { name: /^confirm$/i }).click();

    const resetResponse = await resetResponsePromise;
    const conflictBody = await resetResponse.json();
    expect(conflictBody.status).toBe("CONFLICT");

    const guestSessionBalance =
      conflictBody.conflict_data?.current_session?.balance;

    // 4. Döntés a konfliktusnál: 'Yes' (aktuális session / új játékállapot megtartása)
    const decisionResponsePromise = page.waitForResponse(
      (res) => res.request().method() === "POST" && res.status() === 200,
    );

    const yesBtn = page.getByRole("button", { name: /^yes$/i });
    await expect(yesBtn).toBeVisible();
    await yesBtn.click();

    const decisionResponse = await decisionResponsePromise;
    const decisionBody = await decisionResponse.json();

    // 5. Döntés utáni nézet/állapot ellenőrzése a szerverválasz alapján
    await expect(page.locator(".auth-card")).toBeHidden();

    const expectedPrefix = user.username.slice(0, 12);
    await expect(
      page.getByRole("link", { name: new RegExp(expectedPrefix, "i") }),
    ).toBeVisible();

    // Várt token-egyenleg: a döntés utáni szerverválaszból, fallbackként current_session.balance
    const expectedBankTokens =
      typeof decisionBody.current_tokens === "number"
        ? decisionBody.current_tokens
        : typeof decisionBody.game_state?.tokens === "number"
          ? decisionBody.game_state.tokens
          : guestSessionBalance;

    if (typeof expectedBankTokens === "number") {
      const expectedFormattedBalance = expectedBankTokens.toLocaleString("en-US");
      const bankLocator = page.locator(".bank");
      await expect(bankLocator).toBeVisible();
      await expect(bankLocator).toContainText(expectedFormattedBalance);
    }

    // Várt pakliméret a szerverválaszból (deck_len)
    const expectedDeckLen =
      typeof decisionBody.game_state?.deck_len === "number"
        ? decisionBody.game_state.deck_len
        : typeof decisionBody.deck_len === "number"
          ? decisionBody.deck_len
          : undefined;

    const deckCountLocator = page.locator("#cards .deck-count");
    await expect(deckCountLocator).toBeVisible();
    if (typeof expectedDeckLen === "number") {
      await expect(deckCountLocator).toHaveText(String(expectedDeckLen));
    }
  });
});
