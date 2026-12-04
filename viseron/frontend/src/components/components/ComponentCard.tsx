import { SettingsAdjust, View } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import * as types from "lib/types";

export interface ComponentCardProps {
  component: types.ComponentInfo;
  onSelect: (componentName: string) => void;
}

type StatusChipColor =
  | "default"
  | "primary"
  | "secondary"
  | "error"
  | "info"
  | "success"
  | "warning";

export function getComponentStatusBadge(component: types.ComponentInfo): {
  label: string;
  color: StatusChipColor;
} {
  if (component.raw_state === "loading") {
    return { label: "Loading", color: "info" };
  }
  if (component.raw_state === "retrying") {
    return { label: "Retrying", color: "warning" };
  }
  switch (component.state) {
    case "loaded":
      return { label: "Loaded", color: "success" };
    case "failed":
      return { label: "Failed", color: "error" };
    case "missing_dependency":
      return { label: "Missing Dependency", color: "warning" };
    case "disabled":
    default:
      return { label: "Disabled", color: "default" };
  }
}

function formatCategoryLabel(category: string | null): string | null {
  if (!category) {
    return null;
  }
  switch (category) {
    case "required":
      return "Required";
    case "featured":
      return "Featured";
    case "new":
      return "New";
    case "choose_one":
      return "Choose One";
    default:
      return category;
  }
}

function getCategoryColor(category: string): StatusChipColor {
  switch (category) {
    case "required":
      return "primary";
    case "featured":
      return "secondary";
    case "new":
      return "info";
    default:
      return "default";
  }
}

function getInlineDiagnostic(component: types.ComponentInfo): {
  severity: "error" | "warning";
  message: string;
} | null {
  if (component.validation_error) {
    return { severity: "error", message: component.validation_error };
  }
  if (component.errors.length > 0 && component.errors[0].message) {
    return {
      severity: component.state === "failed" ? "error" : "warning",
      message: component.errors[0].message,
    };
  }
  if (component.dependencies.notes.length > 0) {
    return {
      severity: "warning",
      message: component.dependencies.notes[0],
    };
  }
  return null;
}

export default function ComponentCard({
  component,
  onSelect,
}: ComponentCardProps) {
  const statusBadge = getComponentStatusBadge(component);
  const categoryLabel = formatCategoryLabel(component.category);
  const diagnostic = getInlineDiagnostic(component);

  const actionLabel = component.internal
    ? "Inspect"
    : component.configured
      ? "Configure"
      : "Enable / Configure";

  return (
    <Card
      variant="outlined"
      data-testid={`component-card-${component.name}`}
      sx={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
      }}
    >
      <CardContent sx={{ flexGrow: 1, pb: 1 }}>
        <Stack
          direction="row"
          justifyContent="space-between"
          alignItems="flex-start"
          spacing={1}
          sx={{ mb: 1 }}
        >
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="h6" component="h2" sx={{ lineHeight: 1.25 }}>
              {component.title}
            </Typography>
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ fontFamily: "monospace", display: "block" }}
            >
              {component.name}
            </Typography>
          </Box>
          <Chip
            label={statusBadge.label}
            color={statusBadge.color}
            size="small"
            sx={{ flexShrink: 0 }}
          />
        </Stack>

        <Stack
          direction="row"
          flexWrap="wrap"
          gap={0.5}
          sx={{ mb: 1.5 }}
          useFlexGap
        >
          {categoryLabel && component.category && (
            <Chip
              label={categoryLabel}
              color={getCategoryColor(component.category)}
              variant="outlined"
              size="small"
            />
          )}
          {component.internal && (
            <Chip
              label="Internal"
              color="default"
              variant="outlined"
              size="small"
            />
          )}
          {component.domains.map((domain) => (
            <Chip
              key={`domain-${domain}`}
              label={`domain: ${domain}`}
              size="small"
              variant="outlined"
              color="primary"
            />
          ))}
          {component.tags
            .filter((tag) => !component.domains.includes(tag))
            .map((tag) => (
              <Chip
                key={`tag-${tag}`}
                label={tag}
                size="small"
                variant="outlined"
              />
            ))}
        </Stack>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          {component.description}
        </Typography>

        {diagnostic && (
          <Alert
            severity={diagnostic.severity}
            sx={{ py: 0.25, px: 1.25, fontSize: "0.78rem" }}
          >
            {diagnostic.message}
          </Alert>
        )}
      </CardContent>

      <CardActions
        sx={{
          px: 2,
          pb: 1.5,
          pt: 0,
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <Typography variant="caption" color="text.secondary">
          {component.domain_entries.length > 0
            ? `${component.domain_entries.length} active domain${
                component.domain_entries.length === 1 ? "" : "s"
              }`
            : component.configured
              ? "Configured"
              : "Not configured"}
        </Typography>
        <Button
          size="small"
          variant={component.internal ? "outlined" : "contained"}
          startIcon={
            component.internal ? (
              <View size={16} />
            ) : (
              <SettingsAdjust size={16} />
            )
          }
          onClick={() => onSelect(component.name)}
        >
          {actionLabel}
        </Button>
      </CardActions>
    </Card>
  );
}
