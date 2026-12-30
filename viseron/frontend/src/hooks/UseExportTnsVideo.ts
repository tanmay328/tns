import { useToast } from "hooks/UseToast";
import {
  type DownloadProgress,
  type ExportTnsVideoParams,
  exportTnsVideo,
} from "lib/api/recordings";

const PHASE_LABELS: Record<DownloadProgress["phase"], string> = {
  converting: "Preparing",
  downloading: "Downloading",
};

const describe = (cameraName: string, { phase, percent }: DownloadProgress) =>
  `${cameraName}: ${PHASE_LABELS[phase]} TNS Video${
    percent === null ? "..." : ` – ${percent}%`
  }`;

/** Exports as TNS Video, with the progress and the result in a message. */
export const useExportTnsVideo = () => {
  const toast = useToast();

  return async (cameraName: string, params: ExportTnsVideoParams) => {
    const toastId = toast.info(
      describe(cameraName, { phase: "converting", percent: null }),
      { autoClose: false },
    );
    try {
      await exportTnsVideo({
        ...params,
        onProgress: (progress) =>
          toast.update(toastId, { render: describe(cameraName, progress) }),
      });
      toast.update(toastId, {
        type: "success",
        render: `${cameraName}: TNS Video download complete`,
        autoClose: 4000,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast.update(toastId, {
        type: "error",
        render: `${cameraName}: Download failed (${message})`,
        autoClose: 5000,
      });
    }
  };
};
