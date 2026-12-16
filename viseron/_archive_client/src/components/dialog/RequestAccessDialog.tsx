import {
  CheckmarkFilled,
  Close,
  Send,
  View,
  ViewOff,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormLabel from "@mui/material/FormLabel";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Paper from "@mui/material/Paper";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";

import { useSubmitAccessRequest } from "lib/api/auth";

interface RequestAccessDialogProps {
  open: boolean;
  onClose: () => void;
}

export function RequestAccessDialog({
  open,
  onClose,
}: RequestAccessDialogProps) {
  const theme = useTheme();
  const submitRequest = useSubmitAccessRequest();

  const [role, setRole] = useState<"write" | "read">("write");
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");

  const [showPassword, setShowPassword] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  const handleReset = () => {
    setName("");
    setUsername("");
    setPassword("");
    setConfirmPassword("");
    setEmail("");
    setPhone("");
    setValidationError(null);
    setSubmitted(false);
  };

  const handleClose = () => {
    handleReset();
    onClose();
  };

  const handleSubmit = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setValidationError(null);

    if (!name.trim()) {
      setValidationError("Full Name / Display Name is required.");
      return;
    }
    if (!username.trim()) {
      setValidationError("Username is required.");
      return;
    }
    if (!password) {
      setValidationError("Password is required.");
      return;
    }
    if (password !== confirmPassword) {
      setValidationError("Passwords do not match.");
      return;
    }
    if (!email.trim()) {
      setValidationError("Email address is required.");
      return;
    }
    if (!phone.trim()) {
      setValidationError("Phone number is required.");
      return;
    }

    submitRequest.mutate(
      {
        name: name.trim(),
        username: username.trim(),
        password,
        role,
        email: email.trim(),
        phone: phone.trim(),
      },
      {
        onSuccess: () => {
          setSubmitted(true);
        },
      },
    );
  };

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      fullWidth
      maxWidth="sm"
      PaperProps={{
        sx: {
          borderRadius: 3,
          backgroundColor:
            theme.palette.mode === "dark"
              ? "rgba(15, 23, 42, 0.95)"
              : "rgba(255, 255, 255, 0.98)",
          backdropFilter: "blur(20px)",
          border: `1px solid ${
            theme.palette.mode === "dark"
              ? "rgba(255, 255, 255, 0.12)"
              : "rgba(0, 0, 0, 0.08)"
          }`,
        },
      }}
    >
      <DialogTitle
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          pb: 1,
        }}
      >
        <Typography variant="h6" sx={{ fontWeight: 700 }}>
          {submitted ? "Request Submitted" : "Request System Access"}
        </Typography>
        <IconButton size="small" onClick={handleClose}>
          <Close size={20} />
        </IconButton>
      </DialogTitle>

      <DialogContent dividers sx={{ py: 2.5 }}>
        {submitted ? (
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              textAlign: "center",
              py: 3,
              gap: 2,
            }}
          >
            <Box
              sx={{
                width: 64,
                height: 64,
                borderRadius: "50%",
                backgroundColor: "rgba(16, 185, 129, 0.15)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "#10b981",
              }}
            >
              <CheckmarkFilled size={40} />
            </Box>
            <Typography variant="h5" sx={{ fontWeight: 700 }}>
              Access Request Sent to Super Admin!
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 420 }}>
              Your request for a{" "}
              <strong>
                {role === "write" ? "Live View + Playback" : "Live View"}
              </strong>{" "}
              profile with username <strong>@{username}</strong> has been
              received by the Super Admin. You will be able to sign in once your
              access has been approved in User Management.
            </Typography>
          </Box>
        ) : (
          <form onSubmit={handleSubmit}>
            <Stack spacing={2.5}>
              {validationError && (
                <Alert severity="warning" sx={{ borderRadius: 2 }}>
                  {validationError}
                </Alert>
              )}

              {/* Role Selection */}
              <FormControl component="fieldset">
                <FormLabel
                  component="legend"
                  sx={{
                    fontSize: "0.85rem",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.05em",
                    mb: 1,
                  }}
                >
                  Choose Profile Type
                </FormLabel>
                <RadioGroup
                  value={role}
                  onChange={(e) =>
                    setRole(e.target.value as "write" | "read")
                  }
                >
                  <Paper
                    variant="outlined"
                    sx={{
                      p: 1.5,
                      mb: 1.2,
                      borderRadius: 2,
                      cursor: "pointer",
                      borderColor:
                        role === "write"
                          ? "primary.main"
                          : "divider",
                      backgroundColor:
                        role === "write"
                          ? `${theme.palette.primary.main}10`
                          : "transparent",
                    }}
                    onClick={() => setRole("write")}
                  >
                    <FormControlLabel
                      value="write"
                      control={<Radio size="small" />}
                      label={
                        <Box>
                          <Typography
                            variant="subtitle2"
                            sx={{ fontWeight: 700 }}
                          >
                            Live View + Playback
                          </Typography>
                          <Typography
                            variant="caption"
                            color="text.secondary"
                          >
                            Watch real-time live video and browse recorded archives & detections
                          </Typography>
                        </Box>
                      }
                      sx={{ m: 0, width: "100%" }}
                    />
                  </Paper>

                  <Paper
                    variant="outlined"
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      cursor: "pointer",
                      borderColor:
                        role === "read"
                          ? "primary.main"
                          : "divider",
                      backgroundColor:
                        role === "read"
                          ? `${theme.palette.primary.main}10`
                          : "transparent",
                    }}
                    onClick={() => setRole("read")}
                  >
                    <FormControlLabel
                      value="read"
                      control={<Radio size="small" />}
                      label={
                        <Box>
                          <Typography
                            variant="subtitle2"
                            sx={{ fontWeight: 700 }}
                          >
                            Live View Only
                          </Typography>
                          <Typography
                            variant="caption"
                            color="text.secondary"
                          >
                            Watch real-time live camera streams and room layouts only
                          </Typography>
                        </Box>
                      }
                      sx={{ m: 0, width: "100%" }}
                    />
                  </Paper>
                </RadioGroup>
              </FormControl>

              {/* Personal & Credential Fields */}
              <TextField
                label="Full Name / Display Name"
                fullWidth
                size="small"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. John Doe"
              />

              <TextField
                label="Desired Username"
                fullWidth
                size="small"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. jdoe"
              />

              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  label="Password"
                  type={showPassword ? "text" : "password"}
                  fullWidth
                  size="small"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  InputProps={{
                    endAdornment: (
                      <InputAdornment position="end">
                        <IconButton
                          size="small"
                          onClick={() => setShowPassword((p) => !p)}
                        >
                          {showPassword ? (
                            <View size={16} />
                          ) : (
                            <ViewOff size={16} />
                          )}
                        </IconButton>
                      </InputAdornment>
                    ),
                  }}
                />

                <TextField
                  label="Confirm Password"
                  type={showPassword ? "text" : "password"}
                  fullWidth
                  size="small"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </Stack>

              <TextField
                label="Email Address"
                type="email"
                fullWidth
                size="small"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
              />

              <TextField
                label="Phone Number"
                fullWidth
                size="small"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+91 98765 43210"
              />
            </Stack>
          </form>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, py: 2 }}>
        {submitted ? (
          <Button variant="contained" fullWidth onClick={handleClose}>
            Back to Sign In
          </Button>
        ) : (
          <>
            <Button onClick={handleClose} color="inherit">
              Cancel
            </Button>
            <Button
              variant="contained"
              startIcon={<Send size={16} />}
              onClick={handleSubmit}
              disabled={submitRequest.isPending}
            >
              {submitRequest.isPending ? "Submitting..." : "Request Access"}
            </Button>
          </>
        )}
      </DialogActions>
    </Dialog>
  );
}
