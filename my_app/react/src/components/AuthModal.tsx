import React, { useEffect, useRef, useState } from "react";
import { EyeClosed, EyeOpen } from "./EyeIcon";
import { motion } from "motion/react";
import {
  showAuthError,
  validateLoginInput,
  validateRegisterInput,
} from "../utilities/utils";
import {
  AuthError,
  MAX_EMAIL_LENGTH,
  MAX_PASSWORD_LENGTH,
  MAX_USERNAME_LENGTH,
  MIN_EMAIL_LENGTH,
  MIN_PASSWORD_LENGTH,
  MIN_USERNAME_LENGTH,
  USERNAME_PATTERN_STR,
} from "../utilities/constants";

type AuthResult = { status: string } | void;

interface AuthModalProps {
  onClose: () => void;
  onLogin: (identifier: string, password: string) => Promise<AuthResult>;
  onRegister: (
    email: string,
    username: string,
    password: string,
  ) => Promise<AuthResult>;
  onHandleForgotPassword: (email: string) => Promise<AuthResult>;
}

const AUTH_STATUS_ERROR_MAP: Record<string, AuthError> = {
  IC: AuthError.INVALID_CREDENTIALS,
  UAE: AuthError.USER_EXISTS,
  IU: AuthError.INVALID_USERNAME,
};

export const AuthModal: React.FC<AuthModalProps> = ({
  onClose,
  onLogin,
  onRegister,
  onHandleForgotPassword,
}) => {
  const [isLogin, setIsLogin] = useState(true);
  const [identifier, setIdentifier] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const firstInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    firstInputRef.current?.focus();
  }, [isLogin]);

  const handleSwitchMode = () => {
    setIsLogin((prev) => {
      const nextIsLogin = !prev;

      if (nextIsLogin) {
        // Register -> Login
        setIdentifier((currentId) => {
          if (currentId.trim()) return currentId;
          return email.trim() || username.trim();
        });
      } else {
        // Login -> Register
        const trimmedId = identifier.trim();
        if (trimmedId) {
          if (trimmedId.includes("@")) {
            setEmail((currentEmail) =>
              currentEmail.trim() ? currentEmail : trimmedId,
            );
          } else {
            setUsername((currentUser) =>
              currentUser.trim() ? currentUser : trimmedId,
            );
          }
        }
      }

      return nextIsLogin;
    });

    setPassword("");
  };

  const runAuthAction = async (action: () => Promise<AuthResult>) => {
    setLoading(true);
    try {
      const result = await action();
      if (result?.status && result.status in AUTH_STATUS_ERROR_MAP) {
        throw new Error(result.status);
      }
      onClose();
    } catch (err: unknown) {
      const errorMessage = err instanceof Error ? err.message : "";
      showAuthError(AUTH_STATUS_ERROR_MAP[errorMessage] ?? AuthError.DEFAULT);
    } finally {
      setLoading(false);
    }
  };

  const handleForgotPassword = async () => {
    const target = (isLogin ? identifier : email).trim();
    if (!target) {
      showAuthError(AuthError.EMPTY_FIELD);
      return;
    }

    await runAuthAction(() => onHandleForgotPassword(target));
  };

  const handleSubmit = async (e: React.SubmitEvent) => {
    e.preventDefault();

    if (isLogin) {
      // Bejelentkezéskor az email/username és a jelszó nem lehet üres, és nem lehet túl hosszú
      if (!validateLoginInput(identifier, password)) return;
      await runAuthAction(() => onLogin(identifier.trim(), password));
    } else {
      // Regisztráció
      if (!validateRegisterInput(email, username, password)) return;
      await runAuthAction(() =>
        onRegister(email.trim(), username.trim(), password),
      );
    }
  };

  return (
    <motion.div
      className="auth-overlay-backdrop"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.3 }}
    >
      <motion.div
        className="auth-card merriweather"
        initial={{ y: -50, opacity: 0, scale: 0.95 }}
        animate={{ y: 0, opacity: 1, scale: 1 }}
        exit={{ y: -50, opacity: 0, scale: 0.95 }}
        transition={{ duration: 0.3, ease: "easeOut" }}
      >
        <button className="close-btn" onClick={onClose}>
          ⏻
        </button>
        <div className="pd-top">
          <h2>{isLogin ? "Log In" : "Register"}</h2>
        </div>

        <form onSubmit={handleSubmit}>
          {isLogin ? (
            <div className="form-group form-height">
              <label htmlFor="identifier">Email or User Name</label>
              <input
                id="identifier"
                ref={firstInputRef}
                value={identifier}
                maxLength={MAX_EMAIL_LENGTH}
                minLength={MIN_USERNAME_LENGTH}
                onChange={(e) => setIdentifier(e.target.value)}
                autoComplete="username"
                required
              />
            </div>
          ) : (
            <div className="form-group form-height">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                ref={firstInputRef}
                value={email}
                maxLength={MAX_EMAIL_LENGTH}
                minLength={MIN_EMAIL_LENGTH}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                required
              />
            </div>
          )}

          <div className="form-group form-height">
            <label htmlFor="password">Password</label>

            <div className="password-input-wrapper">
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                value={password}
                minLength={MIN_PASSWORD_LENGTH}
                maxLength={MAX_PASSWORD_LENGTH}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={isLogin ? "current-password" : "new-password"}
                required
              />
              <button
                type="button"
                className="eye-toggle"
                onClick={() => setShowPassword(!showPassword)}
                tabIndex={-1}
              >
                {showPassword ? <EyeOpen /> : <EyeClosed />}
              </button>
            </div>

            <small id="password-hint" className="helper-text">
              At least 8 characters long upper & lower case & nums required
            </small>
          </div>

          {isLogin ? (
            <div
              className="form-group form-height forgot-text"
              onClick={handleForgotPassword}
            >
              Forgot password?
            </div>
          ) : (
            <div className="form-group form-height">
              <label htmlFor="username">User Name</label>
              <input
                id="username"
                type="text"
                value={username}
                placeholder="e.g. player_123"
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                minLength={MIN_USERNAME_LENGTH}
                maxLength={MAX_USERNAME_LENGTH}
                pattern={USERNAME_PATTERN_STR}
                title="3-25 characters. Letters, numbers, and underscores only."
                required
              />
              <small id="username-hint" className="helper-text">
                Letters, numbers, and underscores only.
              </small>
            </div>
          )}

          <button type="submit" className="submit-btn" disabled={loading}>
            {loading ? "Please wait..." : isLogin ? "Log In" : "Register"}
          </button>
        </form>

        <p className="switch-text" onClick={handleSwitchMode}>
          {isLogin
            ? "Don't have an account? Sign up!"
            : "Already registered? Sign in!"}
        </p>
      </motion.div>
    </motion.div>
  );
};
