import { Container } from "@mui/material";
import Button from "@mui/material/Button";
import { AxiosHeaders } from "axios";
import Cookies from "js-cookie";
import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import SessionExpired from "components/dialog/SessionExpired";
import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import { useToast } from "hooks/UseToast";
import { useAuthEnabled, useAuthUser } from "lib/api/auth";
import { viseronAPI } from "lib/api/client";
import {
  DATE_FORMAT,
  dayjsSetDefaultTimezone,
  getDayjs,
  getDefaultTimeFormat,
  getDefaultTimezone,
  getDisplayDateFormat,
  setDefaultDisplayDateFormat,
  setDefaultTimeFormat,
} from "lib/helpers/dates";
import { clearTokens, getToken, isManualLogoutActive } from "lib/tokens";
import * as types from "lib/types";

function ErrorLoadingUser() {
  return (
    <Container
      sx={{
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        alignItems: "center",
        gap: 2,
      }}
    >
      <ErrorMessage text="Error loading user" />
      <Button variant="contained" component={Link} to="/login">
        Navigate to Login
      </Button>
    </Container>
  );
}

const isPublicEndpoint = (url?: string) => {
  if (!url) return false;
  const lower = url.toLowerCase();
  return (
    lower.includes("auth/enabled") ||
    lower.includes("auth/login") ||
    lower.includes("auth/request-access") ||
    lower.includes("auth/request_access") ||
    lower.includes("request-access") ||
    lower.includes("onboarding") ||
    lower.includes("public_image")
  );
};

const useAuthAxiosInterceptor = (
  auth: types.AuthEnabledResponse | undefined,
  user: types.AuthUserResponse | null,
) => {
  const toast = useToast();
  const requestInterceptorRef = useRef<number | undefined>(undefined);
  const responseInterceptorRef = useRef<number | undefined>(undefined);
  const sessionErrorShownRef = useRef(false);

  // Reset the session error notification flag when user is validly logged in
  useEffect(() => {
    if (user !== null) {
      sessionErrorShownRef.current = false;
    }
  }, [user]);

  useLayoutEffect(() => {
    if (requestInterceptorRef.current !== undefined) {
      viseronAPI.interceptors.request.eject(requestInterceptorRef.current);
    }
    if (responseInterceptorRef.current !== undefined) {
      viseronAPI.interceptors.response.eject(responseInterceptorRef.current);
    }

    requestInterceptorRef.current = viseronAPI.interceptors.request.use(
      async (config) => {
        // if auth is not loaded yet, allow requests to check if auth is enabled
        if (!auth && config.url?.includes("/auth/enabled")) {
          return config;
        }
        // if auth is not loaded yet, block all other requests
        if (!auth) {
          throw new Error("Request blocked, auth not loaded yet.");
        }

        // If auth is disabled, proceed without checking tokens
        if (!auth.enabled) {
          return config;
        }

        // Bypass refreshing tokens for queries that don't require auth
        if (isPublicEndpoint(config.url)) {
          return config;
        }

        const cookies = Cookies.get();
        // Safe to refresh tokens if we have a valid user cookie
        if (cookies.user && config.url?.includes("/auth/token")) {
          return config;
        }

        if (!cookies.user) {
          const isAuthPage =
            window.location.hash.includes("/login") ||
            window.location.hash.includes("/onboarding") ||
            window.location.pathname === "/login" ||
            window.location.pathname === "/onboarding";

          // On login or onboarding pages, or for public endpoints, never throw "Invalid session."
          if (isAuthPage || isPublicEndpoint(config.url)) {
            return config;
          }

          if (
            !sessionErrorShownRef.current &&
            !isManualLogoutActive() &&
            user !== null
          ) {
            sessionErrorShownRef.current = true;
            toast.error("Session expired, please log in again");
          }
          clearTokens();
          throw new Error("Invalid session.");
        }

        const token = await getToken(config);
        if (token) {
          (config.headers as AxiosHeaders).set(
            "Authorization",
            `Bearer ${token}`,
          );
        }
        return config;
      },
    );

    responseInterceptorRef.current = viseronAPI.interceptors.response.use(
      (response) => response,
      (error) => {
        if (error.response?.status === 401) {
          const isPublic = isPublicEndpoint(error.config?.url);
          if (!isPublic) {
            clearTokens();
            const isAuthPage =
              window.location.hash.includes("/login") ||
              window.location.hash.includes("/onboarding") ||
              window.location.pathname === "/login" ||
              window.location.pathname === "/onboarding";

            if (
              !isAuthPage &&
              !sessionErrorShownRef.current &&
              !isManualLogoutActive()
            ) {
              sessionErrorShownRef.current = true;
              toast.error("Session expired, please log in again");
            }
          }
        }
        return Promise.reject(error);
      },
    );

    return () => {
      if (requestInterceptorRef.current !== undefined) {
        viseronAPI.interceptors.request.eject(requestInterceptorRef.current);
      }
      if (responseInterceptorRef.current !== undefined) {
        viseronAPI.interceptors.response.eject(responseInterceptorRef.current);
      }
    };
  }, [auth, toast, user]);
};

// Sync user cookie with state to trigger re-renders
const useUserCookieSync = () => {
  const [cookiesUser, setCookiesUser] = useState(Cookies.get("user"));

  useEffect(() => {
    const checkCookie = () => {
      const currentCookie = Cookies.get("user");
      setCookiesUser(currentCookie);
    };
    checkCookie();

    const interval = setInterval(checkCookie, 100);

    return () => clearInterval(interval);
  }, [setCookiesUser]);

  return cookiesUser;
};

type AuthContextState = {
  auth: types.AuthEnabledResponse;
  user: types.AuthUserResponse | null;
};

export const AuthContext = createContext<AuthContextState | null>(null);

type AuthProviderProps = {
  children: React.ReactNode;
};

export function AuthProvider({ children }: AuthProviderProps) {
  const authQuery = useAuthEnabled();
  const location = useLocation();
  const cookiesUser = useUserCookieSync();

  const userQuery = useAuthUser({
    username: cookiesUser || "",
    configOptions: {
      enabled: !!(
        authQuery.data?.enabled &&
        authQuery.data?.onboarding_complete &&
        !!cookiesUser
      ),
    },
  });

  useAuthAxiosInterceptor(authQuery.data, userQuery.data ?? null);

  const authContextState = useMemo<AuthContextState>(
    () => ({
      auth: authQuery.data!,
      user: userQuery.data ?? null,
    }),
    [authQuery.data, userQuery.data],
  );

  if (authQuery.isPending || authQuery.isLoading) {
    return <Loading text="Loading Auth" />;
  }

  if (authQuery.isError) {
    return (
      <Container
        sx={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          height: "100vh",
          gap: 2,
        }}
      >
        <ErrorMessage
          text="Error connecting to server"
          subtext={authQuery.error.message}
        />
        <Button
          variant="contained"
          color="primary"
          onClick={() => authQuery.refetch()}
        >
          Retry Connection
        </Button>
      </Container>
    );
  }

  // isLoading instead of isPending because query might be disabled
  // Skip loading screen during manual logout to avoid flash
  if (userQuery.isLoading && !isManualLogoutActive()) {
    return <Loading text="Loading User" />;
  }

  // Don't show error if we're on login page or if there's no cookie (user just logged out)
  if (userQuery.isError && cookiesUser && location.pathname !== "/login") {
    return <ErrorLoadingUser />;
  }

  if (
    authQuery.data.enabled &&
    !authQuery.data.onboarding_complete &&
    location.pathname !== "/onboarding"
  ) {
    return <Navigate to="/onboarding" replace />;
  }

  if (!authQuery.data) {
    return (
      <ErrorMessage
        text="Error loading auth"
        subtext="Auth context value is null"
      />
    );
  }

  // Set global timezone based on user preference
  const userTimezone =
    userQuery.data?.preferences?.timezone ??
    Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (getDefaultTimezone() !== userTimezone) {
    dayjsSetDefaultTimezone(userTimezone);
  }
  // Update api client UTC offset header
  // eslint-disable-next-line react-hooks/immutability
  viseronAPI.defaults.headers.common["X-Client-UTC-Offset"] = getDayjs()
    .utcOffset()
    .toString();

  // Set global date format based on user preference
  const userDateFormat =
    userQuery.data?.preferences?.date_format ?? DATE_FORMAT;
  if (getDisplayDateFormat() !== userDateFormat) {
    setDefaultDisplayDateFormat(userDateFormat);
  }

  // Set global time format based on user preference
  const userTimeFormat = userQuery.data?.preferences?.time_format ?? null;
  if (getDefaultTimeFormat() !== userTimeFormat) {
    setDefaultTimeFormat(userTimeFormat);
  }

  return (
    <AuthContext.Provider value={authContextState}>
      {authQuery.data.enabled ? <SessionExpired /> : null}
      {children}
    </AuthContext.Provider>
  );
}

export const useAuthContext = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuthContext must be used within AuthProvider Context");
  }
  return context;
};
