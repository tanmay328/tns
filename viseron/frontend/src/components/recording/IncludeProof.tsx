import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Tooltip from "@mui/material/Tooltip";

interface IncludeProofProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

export function IncludeProof({ checked, onChange }: IncludeProofProps) {
  return (
    <Tooltip title="Downloads a ZIP file with the video and a signed proof that it was not changed afterwards. Check it later with “Check a File”.">
      <FormControlLabel
        control={
          <Checkbox
            size="small"
            checked={checked}
            onChange={(event) => onChange(event.target.checked)}
          />
        }
        label="Include proof"
      />
    </Tooltip>
  );
}
