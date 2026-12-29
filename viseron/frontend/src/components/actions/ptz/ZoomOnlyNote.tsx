import Typography from "@mui/material/Typography";

/** Shown where the arrows can not be used. */
export function ZoomOnlyNote() {
  return (
    <Typography
      variant="caption"
      color="text.secondary"
      sx={{ display: "block", mt: 1, textAlign: "center" }}
    >
      This camera can only zoom. It has no motor to turn.
    </Typography>
  );
}
