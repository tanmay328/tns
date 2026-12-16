import darkScrollbar from "@mui/material/darkScrollbar";
import {
  Theme,
  ThemeOptions,
  ThemeProvider,
  createTheme,
  useTheme,
} from "@mui/material/styles";
import useMediaQuery from "@mui/material/useMediaQuery";
import { deepmerge } from "@mui/utils";
import {
  createContext,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

declare module "@mui/material/styles" {
  interface BreakpointOverrides {
    xs: true;
    sm: true;
    md: true;
    lg: true;
    xl: true;
    xxl: true;
  }

  interface ColorRange {
    50: string;
    100: string;
    200: string;
    300: string;
    400: string;
    500: string;
    600: string;
    700: string;
    800: string;
    900: string;
  }

  interface PaletteColor extends ColorRange {}

  interface Palette {
    primaryDark: PaletteColor;
    motion: string;
    recording: string;
  }

  interface Theme {
    headerHeight: number;
    headerMargin: string;
  }
  interface ThemeOptions {
    headerHeight?: number;
    headerMargin?: string;
  }
}

declare module "@mui/material/Typography" {
  interface TypographyPropsVariantOverrides {
    uppercase: true;
  }
}

declare module "@mui/material/Menu" {
  interface MenuPaperSlotPropsOverrides {
    "data-testid"?: string;
  }
}

// Brand blue palette matching TNS surveillance identity
const blue = {
  50: "#f0f8ff",
  100: "#e0f1fe",
  200: "#bae2fd",
  300: "#7ccbfb",
  400: "#38bdf8",
  main: "#0a6fb7", // TNS Brand Electric Blue
  500: "#0a6fb7",
  600: "#0284c7",
  700: "#0369a1",
  800: "#075985",
  900: "#0c4a6e",
};

const grey = {
  50: "#f8fafc",
  100: "#f1f5f9",
  200: "#e2e8f0",
  300: "#cbd5e1",
  400: "#94a3b8",
  500: "#64748b",
  600: "#475569",
  700: "#334155",
  800: "#1e293b",
  900: "#0f172a",
};

export type ColorModeProviderProps = {
  children: React.ReactNode;
};

export const ColorModeContext = createContext({
  toggleColorMode: () => {},
});

function ThemeMetaHandler() {
  const theme = useTheme();

  useEffect(() => {
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute("content", theme.palette.background.default);
  }, [theme.palette.background.default]);

  return null;
}

export function ColorModeProvider({ children }: ColorModeProviderProps) {
  const preferredMode = useMediaQuery("(prefers-color-scheme: dark)")
    ? "dark"
    : "light";

  const [chosenMode, setChosenMode] = useState<"light" | "dark" | null>(() => {
    const stored = localStorage.getItem("chosenMode");
    return stored === "dark" ? "dark" : stored === "light" ? "light" : null;
  });

  const mode = chosenMode ?? preferredMode;

  const colorMode = useMemo(
    () => ({
      toggleColorMode: () => {
        const nextMode = mode === "light" ? "dark" : "light";
        setChosenMode(nextMode);
        localStorage.setItem("chosenMode", nextMode);
      },
    }),
    [mode],
  );

  const getDesignTokens = useCallback(
    (requestedMode: "light" | "dark") =>
      ({
        shape: {
          borderRadius: 10,
        },

        breakpoints: {
          values: {
            xs: 0,
            sm: 600,
            md: 900,
            lg: 1200,
            xl: 1536,
            xxl: 1800,
          },
        },

        ...(requestedMode === "light" && {
          text: {
            primary: "#0f172a",
            secondary: "#475569",
          },
        }),

        ...(requestedMode === "dark" && {
          text: {
            primary: "#f8fafc",
            secondary: "#94a3b8",
          },
        }),

        grey,
        headerHeight: 64,
        headerMargin: "0px",

        palette: {
          mode: requestedMode,
          motion: "#f472b6",
          recording: "#10b981",
          ...(requestedMode === "light"
            ? {
                background: {
                  paper: "#ffffff",
                  default: "#f1f5f9",
                },
                primary: blue,
                divider: "rgba(0, 0, 0, 0.08)",
              }
            : {
                background: {
                  paper: "#0f172a",
                  default: "#070d18",
                },
                primary: blue,
                divider: "rgba(255, 255, 255, 0.08)",
              }),
        },

        typography: {
          fontFamily:
            '"Plus Jakarta Sans", "IBM Plex Sans Variable", "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
          h4: {
            fontWeight: 700,
            letterSpacing: "-0.02em",
          },
          h5: {
            color: requestedMode === "dark" ? "#38bdf8" : "#0284c7",
            fontWeight: 700,
            letterSpacing: "-0.015em",
          },
          h6: {
            color: requestedMode === "dark" ? "#f1f5f9" : "#0f172a",
            fontWeight: 600,
            letterSpacing: "-0.01em",
          },
          subtitle1: {
            letterSpacing: "-0.005em",
          },
          body1: {
            letterSpacing: "-0.005em",
          },
          uppercase: {
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            fontWeight: 700,
            fontSize: "0.75rem",
          },
        },
      }) as ThemeOptions,
    [],
  );

  function getThemedComponents(theme: Theme) {
    const isDark = theme.palette.mode === "dark";
    return {
      components: {
        MuiCssBaseline: {
          styleOverrides: (themeParam: Theme) => ({
            ...(themeParam.palette.mode === "dark"
              ? darkScrollbar({
                  track: "#070d18",
                  thumb: "#1e293b",
                  active: "#334155",
                })
              : darkScrollbar({
                  track: "#f1f5f9",
                  thumb: "#cbd5e1",
                  active: "#94a3b8",
                })),
            "*::-webkit-scrollbar": {
              width: "7px",
              height: "7px",
            },
          }),
        },
        MuiContainer: {
          styleOverrides: {
            root: {
              paddingLeft: 12,
              paddingRight: 12,
            },
          },
          defaultProps: {
            maxWidth: false,
            disableGutters: true,
          },
        },
        MuiButton: {
          styleOverrides: {
            root: {
              fontWeight: 600,
              textTransform: "none",
              borderRadius: 8,
              transition: "all 0.2s cubic-bezier(0.16, 1, 0.3, 1)",
            },
            containedPrimary: {
              background: "linear-gradient(135deg, #0a6fb7 0%, #0284c7 100%)",
              boxShadow: "0 4px 14px 0 rgba(10, 111, 183, 0.35)",
              "&:hover": {
                background: "linear-gradient(135deg, #085994 0%, #0369a1 100%)",
                boxShadow: "0 6px 20px rgba(10, 111, 183, 0.45)",
                transform: "translateY(-1px)",
              },
            },
          },
        },
        MuiIconButton: {
          variants: [
            {
              props: { color: "primary" },
              style: {
                height: 38,
                width: 38,
                border: `1px solid ${
                  isDark ? "rgba(255, 255, 255, 0.1)" : "rgba(0, 0, 0, 0.08)"
                }`,
                borderRadius: 10,
                backgroundColor: isDark
                  ? "rgba(15, 23, 42, 0.6)"
                  : "rgba(255, 255, 255, 0.8)",
                backdropFilter: "blur(12px)",
                transition: "all 0.2s ease",
                "&:hover": {
                  backgroundColor: isDark
                    ? "rgba(10, 111, 183, 0.2)"
                    : "rgba(10, 111, 183, 0.1)",
                  borderColor: "#0a6fb7",
                  transform: "translateY(-1px)",
                },
              },
            },
          ],
        },
        MuiDrawer: {
          styleOverrides: {
            paper: {
              backgroundColor: isDark
                ? "rgba(11, 17, 30, 0.95)"
                : "rgba(255, 255, 255, 0.96)",
              backdropFilter: "blur(20px)",
              backgroundImage: "unset",
              borderRight: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
              }`,
              boxShadow: isDark
                ? "10px 0 30px rgba(0, 0, 0, 0.5)"
                : "10px 0 30px rgba(0, 0, 0, 0.05)",
            },
          },
        },
        MuiPaper: {
          styleOverrides: {
            root: {
              borderRadius: 12,
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.07)" : "rgba(0, 0, 0, 0.06)"
              }`,
              backgroundColor: isDark
                ? "rgba(15, 23, 42, 0.8)"
                : "rgba(255, 255, 255, 0.9)",
              backdropFilter: "blur(16px)",
              boxShadow: isDark
                ? "0 10px 25px -5px rgba(0, 0, 0, 0.4), 0 8px 10px -6px rgba(0, 0, 0, 0.3)"
                : "0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.03)",
              transition: "transform 0.2s ease, box-shadow 0.2s ease",
            },
          },
        },
        MuiCard: {
          styleOverrides: {
            root: {
              borderRadius: 14,
              overflow: "hidden",
            },
          },
        },
        MuiDialog: {
          styleOverrides: {
            paper: {
              borderRadius: 16,
              backgroundImage: "unset",
              backgroundColor: isDark
                ? "rgba(15, 23, 42, 0.96)"
                : "rgba(255, 255, 255, 0.98)",
              backdropFilter: "blur(24px)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.1)" : "rgba(0, 0, 0, 0.08)"
              }`,
            },
          },
        },
        MuiPickersPopper: {
          styleOverrides: {
            paper: {
              backgroundImage: "unset",
              borderRadius: 14,
              backdropFilter: "blur(20px)",
            },
          },
        },
        MuiPopover: {
          styleOverrides: {
            paper: {
              borderRadius: 12,
              backdropFilter: "blur(16px)",
              backgroundImage: "unset",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
              }`,
            },
          },
        },
        MuiTooltip: {
          styleOverrides: {
            tooltip: {
              backgroundColor: isDark
                ? "rgba(15, 23, 42, 0.95)"
                : "rgba(255, 255, 255, 0.95)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.12)" : "rgba(0, 0, 0, 0.08)"
              }`,
              color: isDark ? "#f8fafc" : "#0f172a",
              borderRadius: 8,
              padding: "6px 12px",
              boxShadow: isDark
                ? "0px 10px 25px rgba(0, 0, 0, 0.5)"
                : "0px 10px 25px rgba(0, 0, 0, 0.1)",
              backdropFilter: "blur(12px)",
            },
          },
        },
      },
    };
  }

  const viseronTheme = useMemo(
    () => createTheme(getDesignTokens(mode)),
    [mode, getDesignTokens],
  );
  const theme = useMemo(
    () =>
      createTheme(deepmerge(viseronTheme, getThemedComponents(viseronTheme))),
    [viseronTheme],
  );
  return (
    <ColorModeContext.Provider value={colorMode}>
      <ThemeProvider theme={theme}>
        {children}
        <ThemeMetaHandler />
      </ThemeProvider>
    </ColorModeContext.Provider>
  );
}
