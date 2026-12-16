import { Login as LoginIcon, UserFollow } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useEffect, useLayoutEffect, useReducer, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import ViseronLogo from "svg/viseron-logo.svg?react";

import { RequestAccessDialog } from "components/dialog/RequestAccessDialog";
import { TextFieldItem, TextFieldItemState } from "components/TextFieldItem";
import { useAuthContext } from "context/AuthContext";
import { useTitle } from "hooks/UseTitle";
import { useAuthLogin } from "lib/api/auth";
import { sessionExpired, setManualLogout } from "lib/tokens";

type InputState = {
  username: TextFieldItemState;
  password: TextFieldItemState;
};

type InputAction = {
  type: keyof InputState;
  value: string;
};

const initialState: InputState = {
  username: { label: "Username", value: "", error: null },
  password: { label: "Password", value: "", error: null },
};

function reducer(state: InputState, action: InputAction): InputState {
  let error = null;
  if (!action.value) {
    error = "Required.";
  }

  return {
    ...state,
    [action.type]: { ...state[action.type], value: action.value, error },
  };
}

function FormFields({ login }: { login: ReturnType<typeof useAuthLogin> }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [inputState, dispatch] = useReducer(reducer, initialState);

  const handleSubmit = (e?: React.FormEvent) => {
    if (e) {
      e.preventDefault();
    }
    if (
      !inputState.username.value ||
      !inputState.password.value ||
      !!inputState.username.error ||
      !!inputState.password.error ||
      login.isPending
    ) {
      return;
    }

    login.mutate(
      {
        username: inputState.username.value,
        password: inputState.password.value,
      },
      {
        onSuccess: async (_data, _variables, _context) => {
          await new Promise((resolve) => {
            setTimeout(resolve, 100);
          });

          navigate(
            location.state &&
              location.state.from &&
              location.state.from !== "/login"
              ? location.state.from
              : "/",
            { replace: true },
          );
        },
      },
    );
  };

  return (
    <form onSubmit={handleSubmit}>
      <Stack spacing={3} sx={{ mt: 2 }}>
        <TextFieldItem<keyof InputState>
          inputKind="username"
          inputState={inputState}
          dispatch={dispatch}
          value={inputState.username.value}
        />
        <TextFieldItem<keyof InputState>
          inputKind="password"
          inputState={inputState}
          dispatch={dispatch}
          password
        />

        <Button
          data-testid="login-submit-button"
          type="submit"
          fullWidth
          variant="contained"
          startIcon={<LoginIcon size={18} />}
          size="large"
          disabled={
            !inputState.username.value ||
            !inputState.password.value ||
            !!inputState.username.error ||
            !!inputState.password.error ||
            login.isPending
          }
          sx={{
            py: 1.5,
            fontWeight: 700,
            letterSpacing: "0.02em",
            borderRadius: 2,
          }}
        >
          {login.isPending ? "Authenticating..." : "Sign In to TNS"}
        </Button>
      </Stack>
    </form>
  );
}

function Login() {
  useTitle("Login");
  const theme = useTheme();
  const login = useAuthLogin();
  const { auth, user } = useAuthContext();
  const navigate = useNavigate();
  const location = useLocation();
  const [requestAccessOpen, setRequestAccessOpen] = useState(false);

  useEffect(() => {
    setManualLogout(false);
  }, []);

  useLayoutEffect(() => {
    if (auth.enabled && user && !sessionExpired()) {
      navigate(
        location.state &&
          location.state.from &&
          location.state.from !== "/login"
          ? location.state.from
          : "/",
        { replace: true },
      );
    }
  }, [auth.enabled, user, navigate, location.state]);

  return (
    <Box
      sx={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        position: "relative",
        overflow: "hidden",
        backgroundColor: "background.default",
        "&::before": {
          content: '""',
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background:
            theme.palette.mode === "dark"
              ? `radial-gradient(ellipse at 50% 20%, rgba(10, 111, 183, 0.22) 0%, transparent 60%),
                 radial-gradient(circle at 85% 80%, rgba(56, 189, 248, 0.12) 0%, transparent 45%),
                 radial-gradient(circle at 15% 75%, rgba(10, 111, 183, 0.08) 0%, transparent 50%)`
              : `radial-gradient(ellipse at 50% 20%, rgba(10, 111, 183, 0.14) 0%, transparent 60%),
                 radial-gradient(circle at 85% 80%, rgba(56, 189, 248, 0.08) 0%, transparent 45%),
                 radial-gradient(circle at 15% 75%, rgba(10, 111, 183, 0.05) 0%, transparent 50%)`,
          pointerEvents: "none",
        },
      }}
    >
      <Container maxWidth="sm" sx={{ position: "relative", zIndex: 1, py: 4 }}>
        <Stack spacing={3.5} alignItems="center">
          {/* Logo and Brand Section */}
          <Box
            sx={{
              textAlign: "center",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
            }}
          >
            <Box
              sx={{
                display: "flex",
                justifyContent: "center",
                alignItems: "center",
                width: 200,
                height: 80,
                mb: 1.5,
                p: 1.5,
                borderRadius: 3,
                background:
                  theme.palette.mode === "dark"
                    ? "rgba(10, 111, 183, 0.1)"
                    : "rgba(10, 111, 183, 0.05)",
                border: "1px solid rgba(10, 111, 183, 0.2)",
                boxShadow: "0 10px 30px -5px rgba(10, 111, 183, 0.25)",
              }}
            >
              <ViseronLogo width={170} height={60} />
            </Box>
            <Typography
              variant="h4"
              sx={{
                fontWeight: 800,
                letterSpacing: "-0.02em",
                background: "linear-gradient(135deg, #38bdf8 0%, #0a6fb7 100%)",
                WebkitBackgroundClip: "text",
                WebkitTextFillColor: "transparent",
              }}
            >
              TNS Surveillance System
            </Typography>
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 0.5, fontWeight: 500 }}
            >
              Enterprise AI Video Monitoring & Analytics Hub
            </Typography>
          </Box>

          {/* Login Form */}
          <Paper
            elevation={12}
            sx={{
              width: "100%",
              maxWidth: 420,
              borderRadius: 3,
              overflow: "hidden",
              border: `1px solid ${
                theme.palette.mode === "dark"
                  ? "rgba(255, 255, 255, 0.1)"
                  : "rgba(0, 0, 0, 0.08)"
              }`,
              backgroundColor:
                theme.palette.mode === "dark"
                  ? "rgba(15, 23, 42, 0.85)"
                  : "rgba(255, 255, 255, 0.9)",
              backdropFilter: "blur(24px) saturate(180%)",
              WebkitBackdropFilter: "blur(24px) saturate(180%)",
              boxShadow:
                theme.palette.mode === "dark"
                  ? "0px 16px 40px rgba(0, 0, 0, 0.5), inset 0px 1px 0px rgba(255, 255, 255, 0.1)"
                  : "0px 16px 40px rgba(0, 0, 0, 0.08), inset 0px 1px 0px rgba(255, 255, 255, 0.9)",
            }}
          >
            <Box sx={{ p: { xs: 3, sm: 4.5 } }}>
              {login.error && (
                <Box
                  sx={{
                    p: 2,
                    mb: 3,
                    borderRadius: 2,
                    backgroundColor: `${theme.palette.error.main}15`,
                    border: `1px solid ${theme.palette.error.main}30`,
                  }}
                >
                  <Typography
                    variant="body2"
                    align="center"
                    sx={{
                      color: "error.main",
                      fontWeight: 600,
                    }}
                  >
                    {login.error.response &&
                    login.error.response.data.status === 401
                      ? "Incorrect username or password"
                      : "An error occurred. Please try again."}
                  </Typography>
                </Box>
              )}

              <FormFields login={login} />

              <Divider sx={{ my: 3 }}>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{
                    textTransform: "uppercase",
                    letterSpacing: "0.08em",
                    fontWeight: 600,
                  }}
                >
                  Need Access?
                </Typography>
              </Divider>

              <Button
                fullWidth
                variant="outlined"
                color="primary"
                startIcon={<UserFollow size={18} />}
                onClick={() => setRequestAccessOpen(true)}
                sx={{
                  py: 1.2,
                  fontWeight: 600,
                  borderRadius: 2,
                  textTransform: "none",
                }}
              >
                Request Access (Liveview / Playback)
              </Button>
            </Box>
          </Paper>
        </Stack>
      </Container>
      <RequestAccessDialog
        open={requestAccessOpen}
        onClose={() => setRequestAccessOpen(false)}
      />
    </Box>
  );
}

export default Login;
