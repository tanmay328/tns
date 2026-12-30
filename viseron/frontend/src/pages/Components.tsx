import { Renew } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Container from "@mui/material/Container";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import SearchField from "components/SearchField";
import ComponentCard from "components/components/ComponentCard";
import ComponentDetailDialog from "components/components/ComponentDetailDialog";
import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import { useTitle } from "hooks/UseTitle";
import { useComponents } from "lib/api/components";
import * as types from "lib/types";

type StateFilter = "all" | types.ComponentStateValue;

const STATE_FILTERS: Array<{ value: StateFilter; label: string }> = [
  { value: "all", label: "All States" },
  { value: "loaded", label: "Loaded" },
  { value: "failed", label: "Failed" },
  { value: "missing_dependency", label: "Missing Dependency" },
  { value: "disabled", label: "Disabled" },
];

const TAG_FILTERS: Array<{ value: string; label: string }> = [
  { value: "all", label: "All Domains / Tags" },
  { value: "camera", label: "camera" },
  { value: "motion_detector", label: "motion_detector" },
  { value: "object_detector", label: "object_detector" },
  { value: "face_recognition", label: "face_recognition" },
  {
    value: "license_plate_recognition",
    label: "license_plate_recognition",
  },
  { value: "image_classification", label: "image_classification" },
  { value: "nvr", label: "nvr" },
  { value: "notification", label: "notification" },
  { value: "protocol", label: "protocol" },
  { value: "system", label: "system" },
];

export default function Components() {
  useTitle("Components");

  const [includeInternal, setIncludeInternal] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResetKey, setSearchResetKey] = useState(0);
  const [selectedState, setSelectedState] = useState<StateFilter>("all");
  const [selectedTag, setSelectedTag] = useState<string>("all");
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedComponent = searchParams.get("open");
  const setSelectedComponent = (name: string | null) =>
    setSearchParams(name ? { open: name } : {}, { replace: true });

  const { data, isPending, isError, error, isFetching, refetch } =
    useComponents(includeInternal);

  const components = useMemo(() => data?.components ?? [], [data?.components]);

  const counts = useMemo(() => {
    let loaded = 0;
    let failed = 0;
    let missingDependency = 0;
    let disabled = 0;

    for (const component of components) {
      switch (component.state) {
        case "loaded":
          loaded += 1;
          break;
        case "failed":
          failed += 1;
          break;
        case "missing_dependency":
          missingDependency += 1;
          break;
        case "disabled":
          disabled += 1;
          break;
        default:
          break;
      }
    }

    return {
      total: components.length,
      loaded,
      failed,
      missingDependency,
      disabled,
    };
  }, [components]);

  const filteredComponents = useMemo(() => {
    const normalizedQuery = searchQuery.trim().toLowerCase();

    return components.filter((component) => {
      if (selectedState !== "all" && component.state !== selectedState) {
        return false;
      }
      if (
        selectedTag !== "all" &&
        !component.tags.includes(selectedTag) &&
        !component.domains.includes(selectedTag)
      ) {
        return false;
      }
      if (!normalizedQuery) {
        return true;
      }
      return (
        component.name.toLowerCase().includes(normalizedQuery) ||
        component.title.toLowerCase().includes(normalizedQuery) ||
        component.description.toLowerCase().includes(normalizedQuery) ||
        component.domains.some((domain) =>
          domain.toLowerCase().includes(normalizedQuery),
        ) ||
        component.tags.some((tag) =>
          tag.toLowerCase().includes(normalizedQuery),
        )
      );
    });
  }, [components, searchQuery, selectedState, selectedTag]);

  const handleResetFilters = () => {
    setSearchQuery("");
    setSearchResetKey((prev) => prev + 1);
    setSelectedState("all");
    setSelectedTag("all");
  };

  if (isPending) {
    return <Loading text="Loading Components" />;
  }

  if (isError) {
    return (
      <ErrorMessage
        text="Error loading components"
        subtext={error.response?.data?.error || error.message}
      />
    );
  }

  return (
    <Container
      maxWidth={false}
      sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 2 }}
    >
      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Stack
          direction={{ xs: "column", md: "row" }}
          justifyContent="space-between"
          alignItems={{ xs: "flex-start", md: "center" }}
          spacing={2}
        >
          <div>
            <Typography variant="h5" component="h1" sx={{ fontWeight: 600 }}>
              Components
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Inspect live status, dependency diagnostics, and YAML/guided
              configuration for all TNS components.
            </Typography>
          </div>
          <Stack
            direction="row"
            alignItems="center"
            spacing={1.5}
            flexWrap="wrap"
            useFlexGap
          >
            <FormControlLabel
              control={
                <Switch
                  checked={includeInternal}
                  onChange={(e) => setIncludeInternal(e.target.checked)}
                />
              }
              label="Show internal (data_stream)"
            />
            <Button
              variant="outlined"
              size="small"
              startIcon={<Renew size={16} />}
              onClick={() => refetch()}
              disabled={isFetching}
            >
              Refresh
            </Button>
          </Stack>
        </Stack>

        <Stack
          direction="row"
          flexWrap="wrap"
          gap={1}
          useFlexGap
          sx={{ mt: 1.5 }}
        >
          <Chip
            label={`Total: ${counts.total}`}
            size="small"
            variant="outlined"
          />
          <Chip
            label={`Loaded: ${counts.loaded}`}
            size="small"
            color="success"
            variant="outlined"
          />
          <Chip
            label={`Failed: ${counts.failed}`}
            size="small"
            color="error"
            variant="outlined"
          />
          <Chip
            label={`Missing Dependency: ${counts.missingDependency}`}
            size="small"
            color="warning"
            variant="outlined"
          />
          <Chip
            label={`Disabled: ${counts.disabled}`}
            size="small"
            variant="outlined"
          />
        </Stack>

        <Stack spacing={1.5} sx={{ mt: 2 }}>
          <SearchField
            key={searchResetKey}
            text="Search components"
            onChange={(e) => setSearchQuery(e.target.value)}
          />

          <Stack
            direction="row"
            flexWrap="wrap"
            alignItems="center"
            gap={0.75}
            useFlexGap
          >
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ mr: 0.5, fontWeight: 600 }}
            >
              State:
            </Typography>
            {STATE_FILTERS.map((opt) => (
              <Chip
                key={opt.value}
                label={opt.label}
                size="small"
                clickable
                color={selectedState === opt.value ? "primary" : "default"}
                variant={selectedState === opt.value ? "filled" : "outlined"}
                onClick={() => setSelectedState(opt.value)}
              />
            ))}
          </Stack>

          <Stack
            direction="row"
            flexWrap="wrap"
            alignItems="center"
            gap={0.75}
            useFlexGap
          >
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ mr: 0.5, fontWeight: 600 }}
            >
              Domain / Tag:
            </Typography>
            {TAG_FILTERS.map((opt) => (
              <Chip
                key={opt.value}
                label={opt.label}
                size="small"
                clickable
                color={selectedTag === opt.value ? "primary" : "default"}
                variant={selectedTag === opt.value ? "filled" : "outlined"}
                onClick={() => setSelectedTag(opt.value)}
              />
            ))}
          </Stack>
        </Stack>
      </Paper>

      {filteredComponents.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 4, textAlign: "center" }}>
          <Typography variant="body1" color="text.secondary" sx={{ mb: 1.5 }}>
            No components match the current search or filter criteria.
          </Typography>
          <Button variant="outlined" size="small" onClick={handleResetFilters}>
            Reset Filters
          </Button>
        </Paper>
      ) : (
        <Grid container spacing={2}>
          {filteredComponents.map((component) => (
            <Grid key={component.name} size={{ xs: 12, sm: 6, lg: 4 }}>
              <ComponentCard
                component={component}
                onSelect={setSelectedComponent}
              />
            </Grid>
          ))}
        </Grid>
      )}

      <ComponentDetailDialog
        componentName={selectedComponent}
        open={Boolean(selectedComponent)}
        onClose={() => setSelectedComponent(null)}
      />
    </Container>
  );
}
