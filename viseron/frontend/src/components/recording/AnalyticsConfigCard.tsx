import {
  ArrowsHorizontal,
  Car,
  Pedestrian,
  Renew,
  WarningAlt,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import Slider from "@mui/material/Slider";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { type MouseEvent, useCallback, useState } from "react";

import { BASE_PATH } from "lib/api/client";
import {
  type AnalyticsConfig,
  TRIPWIRE_JITTER_DEFAULT,
  TRIPWIRE_JITTER_MAX,
  TRIPWIRE_JITTER_MIN,
  type TripwireLineMode,
  type TripwirePoint,
} from "lib/api/recording";
import { tripwireExtensionSegments } from "lib/tripwireGeometry";

/** Below this detection rate a walking person may be sampled only once near the line. */
const MIN_RECOMMENDED_TRIPWIRE_FPS = 5;

// Same colors as the saved crossing snapshots.
const LINE_COLOR = "#fbbf24";
const IN_COLOR = "#22c55e";
const OUT_COLOR = "#ef4444";

const JITTER_MARKS = [
  { value: TRIPWIRE_JITTER_MIN, label: "Low" },
  { value: TRIPWIRE_JITTER_DEFAULT, label: "Medium" },
  { value: TRIPWIRE_JITTER_MAX, label: "High" },
];

interface AnalyticsConfigCardProps {
  analytics: AnalyticsConfig;
  /** Camera to draw on / load latest snapshot for. Omit for global defaults. */
  cameraIdentifier?: string | null;
  /** That camera's object-detection fps, for the accuracy hint. */
  detectionFps?: number | null;
  onChange: (next: AnalyticsConfig) => void;
}

/** Mainstream HD still for tripwire drawing (all cameras). */
function buildHdSnapshotUrl(cameraIdentifier: string, bust: number): string {
  return (
    `${BASE_PATH}/api/v1/camera/${cameraIdentifier}/snapshot` +
    `?hd=1&rand=${bust}`
  );
}

interface TripwireDirectionGeometry {
  midX: number;
  midY: number;
  inArrowX: number;
  inArrowY: number;
  inLabelX: number;
  inLabelY: number;
  outArrowX: number;
  outArrowY: number;
  outLabelX: number;
  outLabelY: number;
}

function clampNorm(value: number, min = 0.06, max = 0.94): number {
  return Math.min(max, Math.max(min, value));
}

/**
 * Compute IN / OUT normal positions matching backend `_point_side(P, A, B)`:
 * `in` crosses from `side > 0` to `side < 0`, so the IN side lies along `(+dy, -dx)`.
 */
function computeTripwireDirectionGeometry(
  line: TripwirePoint[],
): TripwireDirectionGeometry | null {
  if (line.length !== 2) return null;
  const [a, b] = line;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  if (len <= 1e-6) return null;

  const midX = (a.x + b.x) / 2;
  const midY = (a.y + b.y) / 2;
  const inNx = dy / len;
  const inNy = -dx / len;
  const arrowDist = 0.055;
  const labelDist = 0.095;

  return {
    midX,
    midY,
    inArrowX: clampNorm(midX + inNx * arrowDist, 0.02, 0.98),
    inArrowY: clampNorm(midY + inNy * arrowDist, 0.02, 0.98),
    inLabelX: clampNorm(midX + inNx * labelDist),
    inLabelY: clampNorm(midY + inNy * labelDist),
    outArrowX: clampNorm(midX - inNx * arrowDist, 0.02, 0.98),
    outArrowY: clampNorm(midY - inNy * arrowDist, 0.02, 0.98),
    outLabelX: clampNorm(midX - inNx * labelDist),
    outLabelY: clampNorm(midY - inNy * labelDist),
  };
}

export default function AnalyticsConfigCard({
  analytics,
  cameraIdentifier,
  detectionFps,
  onChange,
}: AnalyticsConfigCardProps) {
  const [drawing, setDrawing] = useState(false);
  const [draftLine, setDraftLine] = useState<TripwirePoint[]>([]);
  const [snapshotBust, setSnapshotBust] = useState(0);
  const [snapshotFailed, setSnapshotFailed] = useState(false);
  const [snapshotLoading, setSnapshotLoading] = useState(() =>
    Boolean(cameraIdentifier),
  );
  const [prevCameraId, setPrevCameraId] = useState(cameraIdentifier);

  if (cameraIdentifier !== prevCameraId) {
    setPrevCameraId(cameraIdentifier);
    setDrawing(false);
    setDraftLine([]);
    setSnapshotFailed(false);
    setSnapshotLoading(Boolean(cameraIdentifier));
    if (cameraIdentifier) {
      setSnapshotBust((c) => c + 1);
    }
  }

  const canDraw =
    analytics.trespass.enabled || analytics.people_counter.enabled;
  const displayLine = drawing ? draftLine : analytics.trespass.line.slice(0, 2);
  const directionGeometry =
    !drawing && canDraw ? computeTripwireDirectionGeometry(displayLine) : null;
  const showInIndicator = Boolean(directionGeometry);
  const showOutIndicator = Boolean(directionGeometry);
  const lineMode: TripwireLineMode =
    analytics.trespass.line_mode === "extended" ? "extended" : "segment";
  const jitterSensitivity =
    analytics.trespass.jitter_sensitivity ?? TRIPWIRE_JITTER_DEFAULT;
  const extensionSegments = drawing
    ? []
    : tripwireExtensionSegments(displayLine, lineMode);
  const showFpsHint =
    canDraw &&
    typeof detectionFps === "number" &&
    detectionFps > 0 &&
    detectionFps < MIN_RECOMMENDED_TRIPWIRE_FPS;
  const snapshotUrl = cameraIdentifier
    ? buildHdSnapshotUrl(cameraIdentifier, snapshotBust)
    : null;

  const refreshSnapshot = useCallback(() => {
    setSnapshotFailed(false);
    setSnapshotLoading(true);
    setSnapshotBust((c) => c + 1);
  }, []);

  const handleSnapshotLoad = useCallback(() => {
    setSnapshotFailed(false);
    setSnapshotLoading(false);
  }, []);

  const handleSnapshotError = useCallback(() => {
    setSnapshotFailed(true);
    setSnapshotLoading(false);
  }, []);

  const handleOverlayClick = (event: MouseEvent<HTMLDivElement>) => {
    if (!drawing) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const point: TripwirePoint = {
      x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
      y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)),
    };
    setDraftLine((prev) => {
      if (prev.length >= 2) return [point];
      return [...prev, point];
    });
  };

  const applyLine = () => {
    if (draftLine.length !== 2) return;
    onChange({
      ...analytics,
      trespass: { ...analytics.trespass, line: draftLine, direction: "both" },
    });
    setDrawing(false);
  };

  const reverseLineDirection = () => {
    const current = analytics.trespass.line.slice(0, 2);
    if (current.length !== 2) return;
    onChange({
      ...analytics,
      trespass: {
        ...analytics.trespass,
        direction: "both",
        line: [current[1], current[0]],
      },
    });
  };

  const setTrespassField = (patch: Partial<AnalyticsConfig["trespass"]>) => {
    onChange({ ...analytics, trespass: { ...analytics.trespass, ...patch } });
  };

  const clearLine = () => {
    setDraftLine([]);
    onChange({
      ...analytics,
      trespass: { ...analytics.trespass, line: [], direction: "both" },
    });
  };

  return (
    <Card variant="outlined" sx={{ borderRadius: 2 }}>
      <CardContent sx={{ p: 2.5 }}>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 0.5 }}>
          Analytics (default off — Live View Only)
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Trespass, people counting, and license plates stay disabled until you
          enable them. Event clips are saved under{" "}
          <code>event_clips/trespass</code>,{" "}
          <code>event_clips/people_counter</code>, and{" "}
          <code>event_clips/license_plate</code>.
        </Typography>

        <Stack spacing={1.5}>
          <FormControlLabel
            control={
              <Switch
                checked={analytics.trespass.enabled}
                onChange={(e) =>
                  onChange({
                    ...analytics,
                    trespass: {
                      ...analytics.trespass,
                      enabled: e.target.checked,
                    },
                  })
                }
              />
            }
            label={
              <Stack direction="row" spacing={1} alignItems="center">
                <WarningAlt size={18} />
                <span>Trespassing (tripwire line)</span>
              </Stack>
            }
          />
          <FormControlLabel
            control={
              <Switch
                checked={analytics.people_counter.enabled}
                onChange={(e) =>
                  onChange({
                    ...analytics,
                    people_counter: {
                      ...analytics.people_counter,
                      enabled: e.target.checked,
                    },
                  })
                }
              />
            }
            label={
              <Stack direction="row" spacing={1} alignItems="center">
                <Pedestrian size={18} />
                <span>People counter (same line)</span>
              </Stack>
            }
          />
          <FormControlLabel
            control={
              <Switch
                checked={analytics.lpr.enabled}
                onChange={(e) =>
                  onChange({
                    ...analytics,
                    lpr: { ...analytics.lpr, enabled: e.target.checked },
                  })
                }
              />
            }
            label={
              <Stack direction="row" spacing={1} alignItems="center">
                <Car size={18} />
                <span>License plate recognition (fastALPR)</span>
              </Stack>
            }
          />
        </Stack>

        {canDraw ? (
          <Stack spacing={1.5} sx={{ mt: 2 }} data-testid="tripwire-tuning">
            <Box>
              <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                Detect on
              </Typography>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={lineMode}
                onChange={(_event, value: TripwireLineMode | null) => {
                  if (value) setTrespassField({ line_mode: value });
                }}
                data-testid="tripwire-line-mode"
              >
                <ToggleButton
                  value="segment"
                  data-testid="tripwire-line-mode-segment"
                >
                  Drawn line only
                </ToggleButton>
                <ToggleButton
                  value="extended"
                  data-testid="tripwire-line-mode-extended"
                >
                  Extended across frame
                </ToggleButton>
              </ToggleButtonGroup>
              <Typography
                variant="caption"
                color="text.secondary"
                display="block"
              >
                {lineMode === "extended"
                  ? "Crossings anywhere along the line carried to the frame edges count (shown dashed)."
                  : "Only people stepping across the line you drew count — not its imaginary extension."}
              </Typography>
            </Box>
            <Box sx={{ maxWidth: 420, px: 1 }}>
              <Typography variant="subtitle2" id="tripwire-jitter-label">
                Jitter sensitivity: {jitterSensitivity}
              </Typography>
              <Slider
                aria-labelledby="tripwire-jitter-label"
                min={TRIPWIRE_JITTER_MIN}
                max={TRIPWIRE_JITTER_MAX}
                step={1}
                marks={JITTER_MARKS}
                value={jitterSensitivity}
                valueLabelDisplay="auto"
                onChange={(_event, value) => {
                  const next = Array.isArray(value) ? value[0] : value;
                  setTrespassField({ jitter_sensitivity: next });
                }}
                data-testid="tripwire-jitter-slider"
              />
              <Typography
                variant="caption"
                color="text.secondary"
                display="block"
              >
                Lower = ignore people hovering on the line · Higher = catch fast
                or brief crossings.
              </Typography>
            </Box>
            {showFpsHint ? (
              <Alert severity="info" data-testid="tripwire-fps-hint">
                The AI looks at {detectionFps}{" "}
                {detectionFps === 1 ? "picture" : "pictures"} per second of this
                camera. That is too few to follow people over the line, so
                crossings are missed. Set AI Detection FPS to 5 or more, better
                10.
              </Alert>
            ) : null}
          </Stack>
        ) : null}

        <Box sx={{ mt: 2 }}>
          <Stack direction="row" spacing={1} sx={{ mb: 1 }} flexWrap="wrap">
            <Button
              size="small"
              variant={drawing ? "contained" : "outlined"}
              disabled={!canDraw || !cameraIdentifier}
              onClick={() => {
                setDraftLine([]);
                setDrawing(true);
              }}
            >
              Draw trespass line
            </Button>
            <Button
              size="small"
              variant="outlined"
              disabled={draftLine.length !== 2}
              onClick={applyLine}
            >
              Save line
            </Button>
            <Button
              size="small"
              variant="outlined"
              startIcon={<ArrowsHorizontal size={16} />}
              disabled={!canDraw || drawing || displayLine.length !== 2}
              onClick={reverseLineDirection}
              data-testid="tripwire-reverse-direction-button"
            >
              Reverse IN / OUT
            </Button>
            <Button size="small" color="inherit" onClick={clearLine}>
              Clear line
            </Button>
            {cameraIdentifier ? (
              <Button
                size="small"
                color="inherit"
                startIcon={<Renew size={16} />}
                onClick={refreshSnapshot}
              >
                Refresh snapshot
              </Button>
            ) : null}
          </Stack>
          <Typography variant="caption" color="text.secondary" display="block">
            {!cameraIdentifier
              ? "Select a camera override below to draw on its latest HD snapshot."
              : drawing
                ? draftLine.length === 0
                  ? "Click the first point on the image."
                  : draftLine.length === 1
                    ? "Click the second point to finish the tripwire."
                    : "Line ready — click Save line, or click again to redraw."
                : displayLine.length === 2
                  ? `Line set (${displayLine[0].x.toFixed(2)}, ${displayLine[0].y.toFixed(2)}) → (${displayLine[1].x.toFixed(2)}, ${displayLine[1].y.toFixed(2)}) — both IN (green) and OUT (red) crossings are captured and tagged.`
                  : "No line drawn yet."}
          </Typography>
          <Box
            sx={{
              position: "relative",
              mt: 1,
              maxWidth: 960,
              minHeight: snapshotUrl ? 220 : undefined,
              aspectRatio:
                snapshotUrl && snapshotLoading ? "16 / 9" : undefined,
              borderRadius: 1,
              overflow: "hidden",
              bgcolor: "grey.900",
              border: "1px solid",
              borderColor: "divider",
              userSelect: "none",
            }}
          >
            {snapshotUrl ? (
              <>
                <Box
                  component="img"
                  src={snapshotUrl}
                  alt="Latest HD camera snapshot for tripwire"
                  draggable={false}
                  onLoad={handleSnapshotLoad}
                  onError={handleSnapshotError}
                  sx={{
                    display:
                      snapshotLoading && !snapshotFailed ? "none" : "block",
                    width: "100%",
                    height: "auto",
                    pointerEvents: "none",
                    opacity: canDraw ? 1 : 0.5,
                  }}
                />
                {snapshotLoading && !snapshotFailed ? (
                  <Box
                    data-testid="analytics-snapshot-loading"
                    sx={{
                      position: "absolute",
                      inset: 0,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      bgcolor: "grey.900",
                      zIndex: 3,
                    }}
                  >
                    <CircularProgress enableTrackSlot />
                  </Box>
                ) : null}
                {snapshotFailed ? (
                  <Typography
                    variant="body2"
                    color="error"
                    sx={{ p: 2, position: "absolute", inset: 0 }}
                  >
                    Could not load HD snapshot. Try Refresh snapshot.
                  </Typography>
                ) : null}
                {/* Interactive overlay — captures clicks even when SVG is present */}
                <Box
                  data-testid="tripwire-draw-overlay"
                  onClick={handleOverlayClick}
                  sx={{
                    position: "absolute",
                    inset: 0,
                    cursor: drawing ? "crosshair" : "default",
                    zIndex: 2,
                  }}
                />
                {displayLine.length > 0 && (
                  <Box
                    component="svg"
                    viewBox="0 0 1 1"
                    preserveAspectRatio="none"
                    sx={{
                      position: "absolute",
                      inset: 0,
                      width: "100%",
                      height: "100%",
                      pointerEvents: "none",
                      zIndex: 1,
                    }}
                  >
                    <defs>
                      <marker
                        id="tripwire-arrow-in"
                        viewBox="0 0 10 10"
                        refX="7"
                        refY="5"
                        markerWidth="4"
                        markerHeight="4"
                        orient="auto-start-reverse"
                      >
                        <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill={IN_COLOR} />
                      </marker>
                      <marker
                        id="tripwire-arrow-out"
                        viewBox="0 0 10 10"
                        refX="7"
                        refY="5"
                        markerWidth="4"
                        markerHeight="4"
                        orient="auto-start-reverse"
                      >
                        <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill={OUT_COLOR} />
                      </marker>
                    </defs>
                    {extensionSegments.map(([from, to], idx) => (
                      <line
                        key={idx === 0 ? "ext-a" : "ext-b"}
                        data-testid="tripwire-extension"
                        x1={from.x}
                        y1={from.y}
                        x2={to.x}
                        y2={to.y}
                        stroke={LINE_COLOR}
                        strokeWidth={0.005}
                        strokeDasharray="0.02 0.014"
                        opacity={0.85}
                      >
                        <animate
                          attributeName="stroke-dashoffset"
                          from="0"
                          to="-0.068"
                          dur="1.2s"
                          repeatCount="indefinite"
                        />
                      </line>
                    ))}
                    {displayLine.length === 2 && (
                      <line
                        x1={displayLine[0].x}
                        y1={displayLine[0].y}
                        x2={displayLine[1].x}
                        y2={displayLine[1].y}
                        stroke={LINE_COLOR}
                        strokeWidth={0.008}
                      />
                    )}
                    {showInIndicator && directionGeometry ? (
                      <line
                        x1={directionGeometry.midX}
                        y1={directionGeometry.midY}
                        x2={directionGeometry.inArrowX}
                        y2={directionGeometry.inArrowY}
                        stroke={IN_COLOR}
                        strokeWidth={0.007}
                        markerEnd="url(#tripwire-arrow-in)"
                      />
                    ) : null}
                    {showOutIndicator && directionGeometry ? (
                      <line
                        x1={directionGeometry.midX}
                        y1={directionGeometry.midY}
                        x2={directionGeometry.outArrowX}
                        y2={directionGeometry.outArrowY}
                        stroke={OUT_COLOR}
                        strokeWidth={0.007}
                        markerEnd="url(#tripwire-arrow-out)"
                      />
                    ) : null}
                    {displayLine.map((pt, idx) => (
                      <circle
                        key={idx === 0 ? "pt-start" : "pt-end"}
                        cx={pt.x}
                        cy={pt.y}
                        r={0.012}
                        fill={LINE_COLOR}
                      />
                    ))}
                  </Box>
                )}
                {showInIndicator && directionGeometry ? (
                  <Box
                    data-testid="tripwire-direction-label-in"
                    style={{
                      left: `${directionGeometry.inLabelX * 100}%`,
                      top: `${directionGeometry.inLabelY * 100}%`,
                    }}
                    sx={{
                      position: "absolute",
                      transform: "translate(-50%, -50%)",
                      px: 0.75,
                      py: 0.15,
                      borderRadius: 1,
                      bgcolor: "rgba(22, 163, 74, 0.9)",
                      color: "#fff",
                      fontSize: "0.7rem",
                      fontWeight: 700,
                      letterSpacing: "0.04em",
                      lineHeight: 1.3,
                      pointerEvents: "none",
                      zIndex: 2,
                      boxShadow: 1,
                    }}
                  >
                    IN
                  </Box>
                ) : null}
                {showOutIndicator && directionGeometry ? (
                  <Box
                    data-testid="tripwire-direction-label-out"
                    style={{
                      left: `${directionGeometry.outLabelX * 100}%`,
                      top: `${directionGeometry.outLabelY * 100}%`,
                    }}
                    sx={{
                      position: "absolute",
                      transform: "translate(-50%, -50%)",
                      px: 0.75,
                      py: 0.15,
                      borderRadius: 1,
                      bgcolor: "rgba(220, 38, 38, 0.9)",
                      color: "#fff",
                      fontSize: "0.7rem",
                      fontWeight: 700,
                      letterSpacing: "0.04em",
                      lineHeight: 1.3,
                      pointerEvents: "none",
                      zIndex: 2,
                      boxShadow: 1,
                    }}
                  >
                    OUT
                  </Box>
                ) : null}
              </>
            ) : (
              <Typography variant="body2" color="text.secondary" sx={{ p: 2 }}>
                Open a camera override to draw on its latest HD snapshot. Global
                defaults can still store a line for apply-to-all after you draw
                on a camera.
              </Typography>
            )}
          </Box>
        </Box>
      </CardContent>
    </Card>
  );
}
