import { AddFilled } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { Navigate } from "react-router-dom";
import ViseronLogo from "svg/viseron-logo.svg?react";

import { TextFieldItem } from "components/TextFieldItem";
import { useAuthContext } from "context/AuthContext";
import { useTitle } from "hooks/UseTitle";
import { InputState, useUserForm } from "hooks/UseUserForm";
import queryClient from "lib/api/client";
import { useOnboarding } from "lib/api/onboarding";

function FormFields({
  onboarding,
}: {
  onboarding: ReturnType<typeof useOnboarding>;
}) {
  const { inputState, dispatch, isFormValid } = useUserForm(false);

  return (
    <Grid container spacing={3} sx={{ padding: "15px" }}>
      <Grid size={{ xs: 12, sm: 6 }}>
        <TextFieldItem<keyof InputState>
          autoFocus
          inputKind="displayName"
          inputState={inputState}
          dispatch={dispatch}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 6 }}>
        <TextFieldItem<keyof InputState>
          inputKind="username"
          inputState={inputState}
          dispatch={dispatch}
          value={inputState.username.value}
          onFocus={() => {
            if (!inputState.username.value) {
              dispatch({
                type: "username",
                value: inputState.displayName.value.toLowerCase(),
              });
            }
          }}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 6 }}>
        <TextFieldItem<keyof InputState>
          inputKind="password"
          inputState={inputState}
          dispatch={dispatch}
          password
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 6 }}>
        <TextFieldItem<keyof InputState>
          inputKind="confirmPassword"
          inputState={inputState}
          dispatch={dispatch}
          password
        />
      </Grid>
      <Grid size={12}>
        <Button
          type="submit"
          fullWidth
          variant="contained"
          startIcon={<AddFilled size={18} />}
          disabled={!isFormValid() || onboarding.isPending}
          onClick={() => {
            onboarding.mutate(
              {
                name: inputState.displayName.value,
                username: inputState.username.value,
                password: inputState.password.value,
              },
              {
                onSuccess: async () => {
                  await queryClient.invalidateQueries({
                    queryKey: ["auth"],
                  });
                },
              },
            );
          }}
          sx={{
            py: 1.5,
            borderRadius: 2,
            textTransform: "none",
            fontSize: "1rem",
            fontWeight: 700,
            boxShadow: 2,
            "&:hover": {
              boxShadow: 4,
            },
          }}
        >
          {onboarding.isPending ? "Setting up account..." : "Complete Setup & Launch TNS"}
        </Button>
      </Grid>
    </Grid>
  );
}

function Onboarding() {
  useTitle("Setup");
  const theme = useTheme();
  const onboarding = useOnboarding();
  const { auth } = useAuthContext();

  if (auth.onboarding_complete) {
    return <Navigate to="/" replace />;
  }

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
        <Box
          display="flex"
          justifyContent="center"
          alignItems="center"
          sx={{
            width: 200,
            height: 80,
            margin: "0 auto 16px auto",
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
          align="center"
          sx={{
            fontWeight: 800,
            letterSpacing: "-0.02em",
            background: "linear-gradient(135deg, #38bdf8 0%, #0a6fb7 100%)",
            WebkitBackgroundClip: "text",
            WebkitTextFillColor: "transparent",
          }}
        >
          Welcome to TNS Surveillance System
        </Typography>
        <Typography
          variant="body1"
          align="center"
          color="text.secondary"
          sx={{ mt: 1, mb: 3 }}
        >
          Initialize your administrative credentials to begin monitoring
        </Typography>
        <Box
          display="flex"
          justifyContent="center"
          alignItems="center"
        >
          <Paper
            elevation={12}
            sx={{
              width: "100%",
              maxWidth: 620,
              py: 2,
              px: { xs: 1.5, sm: 2.5 },
              borderRadius: 3,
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
            <Typography
              variant="h6"
              align="center"
              sx={{ pb: 1, pt: 1, fontWeight: 700 }}
            >
              Create Administrator Account
            </Typography>
            {onboarding.isError ? (
              <Typography variant="body2" align="center" color="error" sx={{ px: 2, fontWeight: 600 }}>
                {onboarding.error?.response?.data.error}
              </Typography>
            ) : null}
            <form
              onSubmit={(e) => {
                e.preventDefault();
              }}
            >
              <FormFields onboarding={onboarding} />
            </form>
          </Paper>
        </Box>
      </Container>
    </Box>
  );
}

export default Onboarding;
