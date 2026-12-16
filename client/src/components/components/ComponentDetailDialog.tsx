import { Close, Reset, Save } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import {
  CORE_SCHEMA,
  DUMP_SCHEMA,
  NOT_RESOLVED,
  defineScalarTag,
  dump as yamlDump,
  load as yamlLoad,
} from "js-yaml";
import { useMemo, useState } from "react";

import { useToast } from "hooks/UseToast";
import { useComponentDetail, useUpdateComponent } from "lib/api/components";
import * as types from "lib/types";

import { getComponentStatusBadge } from "./ComponentCard";

export interface ComponentDetailDialogProps {
  componentName: string | null;
  open: boolean;
  onClose: () => void;
}

const SECRET_PREFIX = "!secret ";

const secretTag = defineScalarTag("!secret", {
  resolve: (source: string) => {
    const trimmed = source.trim();
    return trimmed ? `${SECRET_PREFIX}${trimmed}` : NOT_RESOLVED;
  },
  identify: (data: unknown) =>
    typeof data === "string" && data.startsWith(SECRET_PREFIX),
  represent: (data: string) => data.slice(SECRET_PREFIX.length).trim(),
});

const TNS_LOAD_SCHEMA = CORE_SCHEMA.withTags(secretTag);
const TNS_DUMP_SCHEMA = DUMP_SCHEMA.withTags(secretTag);

function isSecretReference(value: unknown): value is string {
  return typeof value === "string" && value.startsWith(SECRET_PREFIX);
}

function isPlainRecord(value: unknown): value is Record<string, any> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function loadComponentYamlObject(yamlText: string): unknown {
  return yamlLoad(yamlText, { schema: TNS_LOAD_SCHEMA });
}

function parseComponentSection(
  yamlText: string,
  componentName: string,
): Record<string, any> | null {
  try {
    const parsed = loadComponentYamlObject(yamlText);
    if (parsed === null || parsed === undefined) {
      return {};
    }
    if (!isPlainRecord(parsed)) {
      return null;
    }
    const keys = Object.keys(parsed);
    if (keys.length === 1 && keys[0] === componentName) {
      const inner = parsed[componentName];
      if (inner === null || inner === undefined) {
        return {};
      }
      return isPlainRecord(inner) ? inner : null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function buildMergedYaml(
  yamlText: string,
  componentName: string,
  guidedValues: Record<string, any>,
): string {
  const parsed = loadComponentYamlObject(yamlText);
  let baseSection: Record<string, any> = {};
  if (isPlainRecord(parsed)) {
    const keys = Object.keys(parsed);
    if (keys.length === 1 && keys[0] === componentName) {
      const inner = parsed[componentName];
      baseSection = isPlainRecord(inner) ? { ...inner } : {};
    } else {
      baseSection = { ...parsed };
    }
  } else if (parsed !== null && parsed !== undefined) {
    throw new Error("Component YAML must represent a mapping");
  }

  Object.entries(guidedValues).forEach(([key, value]) => {
    if (value === undefined) {
      delete baseSection[key];
    } else if (value === "" && !(key in baseSection)) {
      // Skip unpopulated empty optional strings that were not already in YAML.
    } else {
      baseSection[key] = value;
    }
  });

  return yamlDump(
    { [componentName]: baseSection },
    { schema: TNS_DUMP_SCHEMA, noRefs: true, lineWidth: -1 },
  );
}

function getSchemaNodeName(name?: string | types.ComponentSchemaNode): string {
  if (typeof name === "string") {
    return name;
  }
  if (name && typeof name === "object") {
    if (name.type === "deprecated") {
      const inner = typeof name.name === "string" ? name.name : "deprecated";
      return `${inner} (deprecated)`;
    }
    if (name.type) {
      return `<${name.type}>`;
    }
  }
  return "<option>";
}

function extractTopLevelOptions(
  schema: types.ComponentSchemaNode[] | null,
  componentName: string,
): types.ComponentSchemaNode[] {
  if (!schema || schema.length === 0) {
    return [];
  }
  if (
    schema.length === 1 &&
    schema[0].type === "map" &&
    getSchemaNodeName(schema[0].name) === componentName &&
    Array.isArray(schema[0].value)
  ) {
    return schema[0].value;
  }
  return schema;
}

function extractSelectChoices(options?: types.ComponentSchemaNode[]): string[] {
  if (!options) {
    return [];
  }
  const choices: string[] = [];
  for (const opt of options) {
    if (
      opt.type === "constant" &&
      (typeof opt.value === "string" ||
        typeof opt.value === "number" ||
        typeof opt.value === "boolean")
    ) {
      choices.push(String(opt.value));
    }
  }
  return choices;
}

const SCALAR_SCHEMA_TYPES = new Set([
  "boolean",
  "integer",
  "float",
  "string",
  "select",
]);

function isGuidedScalarNode(node: types.ComponentSchemaNode): boolean {
  return (
    typeof node.name === "string" &&
    !node.deprecated &&
    typeof node.type === "string" &&
    SCALAR_SCHEMA_TYPES.has(node.type)
  );
}

function deduplicateKeys<T>(
  items: T[],
  getBaseKey: (item: T) => string,
): Array<{ item: T; key: string }> {
  const counts = new Map<string, number>();
  return items.map((item) => {
    const base = getBaseKey(item);
    const seen = counts.get(base) ?? 0;
    counts.set(base, seen + 1);
    return {
      item,
      key: seen === 0 ? base : `${base}#${seen}`,
    };
  });
}

function SchemaNodeTree({
  nodes,
  pathPrefix,
  depth = 0,
}: {
  nodes: types.ComponentSchemaNode[];
  pathPrefix: string;
  depth?: number;
}) {
  const keyedNodes = deduplicateKeys(
    nodes,
    (node) => `${pathPrefix}.${getSchemaNodeName(node.name)}`,
  );

  return (
    <Stack spacing={1}>
      {keyedNodes.map(({ item: node, key: nodeKey }) => {
        const label = getSchemaNodeName(node.name);
        const childMapNodes = Array.isArray(node.value) ? node.value : null;
        const childListNodes = Array.isArray(node.values) ? node.values : null;
        const optionNodes = Array.isArray(node.options) ? node.options : null;
        const keyedOptions = optionNodes
          ? deduplicateKeys(optionNodes, (opt) => {
              const optLabel =
                opt.type === "constant" || opt.type === "none"
                  ? String(opt.value)
                  : opt.type || "option";
              return `${nodeKey}.opt.${optLabel}`;
            })
          : null;

        const constraints: string[] = [];
        if (node.format) {
          constraints.push(`format: ${node.format}`);
        }
        if (node.valueMin !== undefined) {
          constraints.push(`min: ${node.valueMin}`);
        }
        if (node.valueMax !== undefined) {
          constraints.push(`max: ${node.valueMax}`);
        }
        if (node.lengthMin !== undefined) {
          constraints.push(`minLen: ${node.lengthMin}`);
        }
        if (node.lengthMax !== undefined) {
          constraints.push(`maxLen: ${node.lengthMax}`);
        }

        return (
          <Box
            key={nodeKey}
            sx={{
              pl: depth > 0 ? 2 : 0,
              borderLeft: depth > 0 ? 1 : 0,
              borderColor: "divider",
            }}
          >
            <Stack
              direction="row"
              flexWrap="wrap"
              alignItems="center"
              gap={0.75}
              useFlexGap
            >
              <Typography
                variant="body2"
                sx={{ fontFamily: "monospace", fontWeight: 600 }}
              >
                {label}
              </Typography>
              {node.type && (
                <Chip label={node.type} size="small" variant="outlined" />
              )}
              {node.required && (
                <Chip
                  label="Required"
                  size="small"
                  color="error"
                  variant="outlined"
                />
              )}
              {node.optional && (
                <Chip label="Optional" size="small" variant="outlined" />
              )}
              {node.deprecated && (
                <Chip
                  label="Deprecated"
                  size="small"
                  color="warning"
                  variant="outlined"
                />
              )}
              {node.default !== undefined && node.default !== null && (
                <Typography variant="caption" color="text.secondary">
                  default: <code>{JSON.stringify(node.default)}</code>
                </Typography>
              )}
              {constraints.length > 0 && (
                <Typography variant="caption" color="text.secondary">
                  ({constraints.join(", ")})
                </Typography>
              )}
            </Stack>

            {node.description && (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ display: "block", mt: 0.25 }}
              >
                {node.description}
              </Typography>
            )}

            {node.name &&
              typeof node.name === "object" &&
              node.name.type === "deprecated" &&
              typeof node.name.value === "string" && (
                <Typography
                  variant="caption"
                  color="warning.main"
                  sx={{ display: "block", mt: 0.25 }}
                >
                  {node.name.value}
                </Typography>
              )}

            {keyedOptions && keyedOptions.length > 0 && (
              <Stack
                direction="row"
                flexWrap="wrap"
                alignItems="center"
                gap={0.5}
                sx={{ mt: 0.5 }}
                useFlexGap
              >
                <Typography variant="caption" color="text.secondary">
                  Options:
                </Typography>
                {keyedOptions.map(({ item: opt, key: optKey }) => {
                  const optVal =
                    opt.type === "constant" || opt.type === "none"
                      ? String(opt.value)
                      : opt.type || "option";
                  return <Chip key={optKey} label={optVal} size="small" />;
                })}
              </Stack>
            )}

            {childMapNodes && childMapNodes.length > 0 && (
              <Box sx={{ mt: 1 }}>
                <SchemaNodeTree
                  nodes={childMapNodes}
                  pathPrefix={`${nodeKey}.value`}
                  depth={depth + 1}
                />
              </Box>
            )}

            {childListNodes && childListNodes.length > 0 && (
              <Box sx={{ mt: 1 }}>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ display: "block", mb: 0.5 }}
                >
                  List item schema:
                </Typography>
                <SchemaNodeTree
                  nodes={childListNodes}
                  pathPrefix={`${nodeKey}.values`}
                  depth={depth + 1}
                />
              </Box>
            )}
          </Box>
        );
      })}
    </Stack>
  );
}

function getInitialGuidedValues(
  detail: types.ComponentDetail,
  initialYaml: string,
): Record<string, any> {
  if (Object.keys(detail.config).length > 0) {
    return { ...detail.config };
  }
  return parseComponentSection(initialYaml, detail.name) ?? {};
}

function ComponentDetailContent({
  detail,
  onClose,
}: {
  detail: types.ComponentDetail;
  onClose: () => void;
}) {
  const toast = useToast();
  const initialYaml =
    detail.yaml_snippet || detail.yaml_template || `${detail.name}:\n`;

  const [activeTab, setActiveTab] = useState<"config" | "schema">("config");
  const [yamlText, setYamlText] = useState(initialYaml);
  const [guidedValues, setGuidedValues] = useState<Record<string, any>>(() =>
    getInitialGuidedValues(detail, initialYaml),
  );
  const [guidedDirty, setGuidedDirty] = useState(false);
  const [actionErrorMessage, setActionErrorMessage] = useState<string | null>(
    null,
  );
  const [actionErrors, setActionErrors] = useState<types.SetupError[]>([]);

  const scalarNodes = useMemo(
    () =>
      extractTopLevelOptions(detail.schema, detail.name).filter(
        isGuidedScalarNode,
      ),
    [detail.name, detail.schema],
  );

  const updateMutation = useUpdateComponent(detail.name, {
    onSuccess: (response) => {
      setActionErrorMessage(null);
      setActionErrors([]);
      if (!response.success) {
        const errMsg = response.error || "Failed to update component";
        setActionErrorMessage(errMsg);
        setActionErrors(response.errors || []);
        toast.error(errMsg);
        return;
      }

      if (response.enabled === false) {
        if (response.restart_required) {
          toast.warning(
            `${detail.title} disabled. Restart TNS Surveillance for changes to take effect.`,
          );
        } else {
          toast.success(`${detail.title} disabled.`);
        }
      } else if (response.restart_required) {
        toast.warning(
          `${detail.title} saved. Restart TNS Surveillance for changes to take effect.`,
        );
      } else {
        toast.success(`${detail.title} configuration saved.`);
      }
      onClose();
    },
    onError: (error) => {
      const data = error.response?.data;
      const message =
        data?.error || error.message || "Failed to update component";
      setActionErrorMessage(message);
      setActionErrors(Array.isArray(data?.errors) ? data.errors : []);
      toast.error(message);
    },
  });

  const handleGuidedFieldChange = (fieldName: string, value: any) => {
    setGuidedValues((prev) => ({ ...prev, [fieldName]: value }));
    setGuidedDirty(true);
  };

  const handleYamlChange = (nextYaml: string) => {
    setYamlText(nextYaml);
    setGuidedDirty(false);
    const parsed = parseComponentSection(nextYaml, detail.name);
    if (parsed) {
      setGuidedValues(parsed);
    }
  };

  const handleApplyGuidedToYaml = () => {
    try {
      const nextYaml = buildMergedYaml(yamlText, detail.name, guidedValues);
      setYamlText(nextYaml);
      setGuidedDirty(false);
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Cannot merge guided fields into invalid YAML";
      toast.error(msg);
    }
  };

  const handleResetToTemplate = () => {
    const templateYaml = detail.yaml_template || `${detail.name}:\n`;
    setYamlText(templateYaml);
    setGuidedDirty(false);
    const parsed = parseComponentSection(templateYaml, detail.name);
    setGuidedValues(parsed ?? {});
  };

  const handleSave = (reload: boolean) => {
    setActionErrorMessage(null);
    setActionErrors([]);

    let payloadYaml = yamlText;
    if (guidedDirty) {
      try {
        payloadYaml = buildMergedYaml(yamlText, detail.name, guidedValues);
        setYamlText(payloadYaml);
        setGuidedDirty(false);
      } catch (err) {
        const msg =
          err instanceof Error
            ? err.message
            : "Cannot apply guided fields to invalid YAML";
        setActionErrorMessage(msg);
        toast.error(msg);
        return;
      }
    }

    updateMutation.mutate({
      yaml: payloadYaml,
      enabled: true,
      reload,
    });
  };

  const handleDisable = () => {
    setActionErrorMessage(null);
    setActionErrors([]);
    updateMutation.mutate({
      enabled: false,
      reload: true,
    });
  };

  const keyedActionErrors = deduplicateKeys(
    actionErrors,
    (err) => `action-err-${err.source}-${err.message}`,
  );
  const keyedRuntimeErrors = deduplicateKeys(
    detail.errors,
    (err) => `runtime-err-${err.source}-${err.message}`,
  );
  const keyedDepNotes = deduplicateKeys(
    detail.dependencies.notes,
    (note) => `dep-note-${note}`,
  );

  return (
    <>
      <DialogContent dividers>
        <Stack spacing={2}>
          <Typography variant="body2" color="text.secondary">
            {detail.description}
          </Typography>

          {actionErrorMessage && (
            <Alert severity="error">
              <Typography variant="body2" sx={{ fontWeight: 600 }}>
                {actionErrorMessage}
              </Typography>
              {keyedActionErrors.map(({ item: err, key }) => (
                <Typography
                  key={key}
                  variant="caption"
                  sx={{ display: "block", mt: 0.25 }}
                >
                  [{err.source}] {err.message}
                </Typography>
              ))}
            </Alert>
          )}

          {(detail.validation_error || keyedRuntimeErrors.length > 0) && (
            <Alert
              severity={detail.state === "failed" ? "error" : "warning"}
              data-testid="component-runtime-errors"
            >
              {detail.validation_error && (
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  Validation Error: {detail.validation_error}
                </Typography>
              )}
              {keyedRuntimeErrors.map(({ item: err, key }) => (
                <Typography
                  key={key}
                  variant="caption"
                  sx={{ display: "block", mt: 0.25 }}
                >
                  [{err.source}] {err.message}
                </Typography>
              ))}
            </Alert>
          )}

          <Paper variant="outlined" sx={{ p: 1.5 }}>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>
              Dependency & Runtime Diagnostics
            </Typography>
            <Stack
              direction="row"
              flexWrap="wrap"
              gap={1}
              sx={{ mb: keyedDepNotes.length > 0 ? 1 : 0 }}
              useFlexGap
            >
              <Chip
                size="small"
                label={`Platform Supported: ${
                  detail.dependencies.platform_supported ? "Yes" : "No"
                }`}
                color={
                  detail.dependencies.platform_supported ? "success" : "warning"
                }
                variant="outlined"
              />
              <Chip
                size="small"
                label={`Dependencies Satisfied: ${
                  detail.dependencies.satisfied ? "Yes" : "No"
                }`}
                color={detail.dependencies.satisfied ? "success" : "warning"}
                variant="outlined"
              />
              {detail.dependencies.missing_packages.length > 0 && (
                <Chip
                  size="small"
                  color="warning"
                  label={`Missing Packages: ${detail.dependencies.missing_packages.join(", ")}`}
                />
              )}
              {detail.dependencies.missing_binaries.length > 0 && (
                <Chip
                  size="small"
                  color="warning"
                  label={`Missing Binaries: ${detail.dependencies.missing_binaries.join(", ")}`}
                />
              )}
            </Stack>

            {keyedDepNotes.map(({ item: note, key }) => (
              <Typography
                key={key}
                variant="caption"
                color="warning.main"
                sx={{ display: "block", mt: 0.5 }}
              >
                {note}
              </Typography>
            ))}

            {detail.domain_entries.length > 0 && (
              <Box sx={{ mt: 1.5 }}>
                <Divider sx={{ mb: 1 }} />
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ fontWeight: 600, display: "block", mb: 0.5 }}
                >
                  Active Domain Entries
                </Typography>
                <Stack direction="row" flexWrap="wrap" gap={0.75} useFlexGap>
                  {detail.domain_entries.map((entry) => (
                    <Chip
                      key={`${entry.component}.${entry.domain}.${entry.identifier}`}
                      size="small"
                      color={
                        entry.state === "loaded"
                          ? "success"
                          : entry.state === "failed"
                            ? "error"
                            : "warning"
                      }
                      variant="outlined"
                      label={`${entry.domain} / ${entry.identifier} (${entry.state})`}
                    />
                  ))}
                </Stack>
              </Box>
            )}
          </Paper>

          {detail.internal && (
            <Alert severity="info">
              Internal system component — read-only diagnostics.
            </Alert>
          )}

          <Tabs
            value={activeTab}
            onChange={(_event, value: "config" | "schema") =>
              setActiveTab(value)
            }
            aria-label="Component detail sections"
          >
            <Tab label="Configuration" value="config" />
            <Tab label="Schema Reference" value="schema" />
          </Tabs>

          {activeTab === "config" && (
            <Stack spacing={2}>
              {scalarNodes.length > 0 && !detail.internal && (
                <Paper variant="outlined" sx={{ p: 1.5 }}>
                  <Stack
                    direction="row"
                    justifyContent="space-between"
                    alignItems="center"
                    sx={{ mb: 1.5 }}
                  >
                    <Typography variant="subtitle2">Guided Fields</Typography>
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={handleApplyGuidedToYaml}
                    >
                      Apply Guided Fields to YAML
                    </Button>
                  </Stack>
                  <Stack spacing={1.5}>
                    {scalarNodes.map((node) => {
                      const fieldName = String(node.name);
                      const rawValue =
                        fieldName in guidedValues
                          ? guidedValues[fieldName]
                          : node.default;
                      const isSecret = isSecretReference(rawValue);

                      if (isSecret) {
                        return (
                          <TextField
                            key={`guided-${fieldName}`}
                            label={fieldName}
                            value={rawValue}
                            size="small"
                            fullWidth
                            helperText="Preserved !secret reference (edit key name in Component YAML)"
                            slotProps={{
                              input: { readOnly: true },
                            }}
                          />
                        );
                      }

                      if (node.type === "boolean") {
                        return (
                          <Box key={`guided-${fieldName}`}>
                            <FormControlLabel
                              control={
                                <Switch
                                  checked={Boolean(rawValue)}
                                  onChange={(e) =>
                                    handleGuidedFieldChange(
                                      fieldName,
                                      e.target.checked,
                                    )
                                  }
                                  disabled={updateMutation.isPending}
                                />
                              }
                              label={fieldName}
                            />
                            {node.description && (
                              <Typography
                                variant="caption"
                                color="text.secondary"
                                sx={{ display: "block", ml: 4 }}
                              >
                                {node.description}
                              </Typography>
                            )}
                          </Box>
                        );
                      }

                      const selectChoices =
                        node.type === "select"
                          ? extractSelectChoices(node.options)
                          : [];

                      if (node.type === "select" && selectChoices.length > 0) {
                        const currentSelectVal =
                          rawValue !== undefined && rawValue !== null
                            ? String(rawValue)
                            : "";
                        return (
                          <TextField
                            key={`guided-${fieldName}`}
                            select
                            label={fieldName}
                            value={
                              selectChoices.includes(currentSelectVal)
                                ? currentSelectVal
                                : ""
                            }
                            onChange={(e) =>
                              handleGuidedFieldChange(fieldName, e.target.value)
                            }
                            size="small"
                            fullWidth
                            disabled={updateMutation.isPending}
                            helperText={node.description || undefined}
                          >
                            {selectChoices.map((choice) => (
                              <MenuItem key={choice} value={choice}>
                                {choice}
                              </MenuItem>
                            ))}
                          </TextField>
                        );
                      }

                      if (node.type === "integer" || node.type === "float") {
                        return (
                          <TextField
                            key={`guided-${fieldName}`}
                            type="number"
                            label={fieldName}
                            value={
                              rawValue !== undefined && rawValue !== null
                                ? String(rawValue)
                                : ""
                            }
                            onChange={(e) => {
                              const text = e.target.value;
                              if (text === "") {
                                handleGuidedFieldChange(fieldName, undefined);
                                return;
                              }
                              const parsedNum =
                                node.type === "integer"
                                  ? parseInt(text, 10)
                                  : parseFloat(text);
                              if (!Number.isNaN(parsedNum)) {
                                handleGuidedFieldChange(fieldName, parsedNum);
                              }
                            }}
                            size="small"
                            fullWidth
                            disabled={updateMutation.isPending}
                            helperText={node.description || undefined}
                            slotProps={{
                              htmlInput: {
                                step: node.type === "integer" ? 1 : "any",
                                min: node.valueMin,
                                max: node.valueMax,
                              },
                            }}
                          />
                        );
                      }

                      return (
                        <TextField
                          key={`guided-${fieldName}`}
                          label={fieldName}
                          value={
                            rawValue !== undefined && rawValue !== null
                              ? String(rawValue)
                              : ""
                          }
                          onChange={(e) =>
                            handleGuidedFieldChange(fieldName, e.target.value)
                          }
                          size="small"
                          fullWidth
                          disabled={updateMutation.isPending}
                          helperText={node.description || undefined}
                        />
                      );
                    })}
                  </Stack>
                </Paper>
              )}

              <Box>
                <Stack
                  direction="row"
                  justifyContent="space-between"
                  alignItems="center"
                  sx={{ mb: 1 }}
                >
                  <Typography variant="subtitle2">YAML Editor</Typography>
                  {!detail.internal && (
                    <Button
                      size="small"
                      startIcon={<Reset size={16} />}
                      onClick={handleResetToTemplate}
                      disabled={updateMutation.isPending}
                    >
                      Reset to Template
                    </Button>
                  )}
                </Stack>
                <TextField
                  label="Component YAML"
                  multiline
                  minRows={10}
                  fullWidth
                  value={yamlText}
                  onChange={(e) => handleYamlChange(e.target.value)}
                  disabled={detail.internal || updateMutation.isPending}
                  slotProps={{
                    input: {
                      readOnly: detail.internal,
                      sx: { fontFamily: "monospace", fontSize: "0.85rem" },
                    },
                  }}
                />
              </Box>
            </Stack>
          )}

          {activeTab === "schema" && (
            <Box>
              {detail.schema && detail.schema.length > 0 ? (
                <SchemaNodeTree
                  nodes={detail.schema}
                  pathPrefix={detail.name}
                />
              ) : (
                <Typography variant="body2" color="text.secondary">
                  No user-configurable schema options are exposed for this
                  component.
                </Typography>
              )}
            </Box>
          )}
        </Stack>
      </DialogContent>

      <DialogActions sx={{ px: 3, py: 1.5, justifyContent: "space-between" }}>
        <Button onClick={onClose} disabled={updateMutation.isPending}>
          Close
        </Button>

        {!detail.internal && (
          <Stack direction="row" spacing={1}>
            <Button
              color="error"
              variant="outlined"
              onClick={handleDisable}
              disabled={!detail.configured || updateMutation.isPending}
            >
              Disable
            </Button>
            <Button
              variant="outlined"
              startIcon={<Save size={16} />}
              onClick={() => handleSave(false)}
              disabled={updateMutation.isPending}
            >
              Save
            </Button>
            <Button
              variant="contained"
              startIcon={<Save size={16} />}
              onClick={() => handleSave(true)}
              disabled={updateMutation.isPending}
            >
              Save & Reload
            </Button>
          </Stack>
        )}
      </DialogActions>
    </>
  );
}

export default function ComponentDetailDialog({
  componentName,
  open,
  onClose,
}: ComponentDetailDialogProps) {
  const activeName = componentName ?? "";
  const detailQuery = useComponentDetail(activeName, {
    enabled: open && Boolean(componentName),
  });
  const detail = detailQuery.data;
  const statusBadge = detail ? getComponentStatusBadge(detail) : null;

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle sx={{ pr: 6 }}>
        <Stack direction="row" alignItems="center" spacing={1} flexWrap="wrap">
          <Typography variant="h6" component="span">
            {detail ? detail.title : componentName || "Component"}
          </Typography>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontFamily: "monospace" }}
          >
            {detail?.name || componentName}
          </Typography>
          {statusBadge && (
            <Chip
              label={statusBadge.label}
              color={statusBadge.color}
              size="small"
            />
          )}
          {detail?.internal && (
            <Chip label="Internal" size="small" variant="outlined" />
          )}
        </Stack>
        <IconButton
          aria-label="Close component dialog"
          onClick={onClose}
          sx={{ position: "absolute", right: 12, top: 12 }}
        >
          <Close size={20} />
        </IconButton>
      </DialogTitle>

      {open && detailQuery.isLoading && (
        <DialogContent dividers>
          <Stack alignItems="center" spacing={2} sx={{ py: 6 }}>
            <CircularProgress size={32} />
            <Typography variant="body2" color="text.secondary">
              Loading component details...
            </Typography>
          </Stack>
        </DialogContent>
      )}

      {open && detailQuery.isError && (
        <DialogContent dividers>
          <Alert severity="error">
            {detailQuery.error.response?.data?.error ||
              detailQuery.error.message ||
              "Failed to load component details."}
          </Alert>
        </DialogContent>
      )}

      {open && detail && (
        <ComponentDetailContent
          key={`${detail.name}:${detail.yaml_snippet}:${String(detail.configured)}`}
          detail={detail}
          onClose={onClose}
        />
      )}
    </Dialog>
  );
}
