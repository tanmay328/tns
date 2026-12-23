import { useMutation, useQuery } from "@tanstack/react-query";

import { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

// Operator PTZ (live.ptz). Preset editing stays under actions/onvif/ptz (admin).
export type PtzPreset = { token: string; name: string };
export type PtzMove = { pan?: number; tilt?: number; zoom?: number; seconds?: number };

export function useOperatorPtzPresets(cameraIdentifier: string, enabled: boolean) {
  return useQuery<{ presets: PtzPreset[] }, types.APIErrorResponse>({
    queryKey: ["operator-ptz", "presets", cameraIdentifier],
    queryFn: async () =>
      (await viseronAPI.get(`ptz/${cameraIdentifier}/presets`)).data,
    enabled: enabled && !!cameraIdentifier,
    retry: false,
    staleTime: 60_000,
  });
}

export function useOperatorPtz(cameraIdentifier: string) {
  const move = useMutation<unknown, types.APIErrorResponse, PtzMove>({
    mutationFn: async (body) =>
      (await viseronAPI.post(`ptz/${cameraIdentifier}/move`, body)).data,
  });
  const stop = useMutation<unknown, types.APIErrorResponse, void>({
    mutationFn: async () =>
      (await viseronAPI.post(`ptz/${cameraIdentifier}/stop`, {})).data,
  });
  const gotoPreset = useMutation<unknown, types.APIErrorResponse, string>({
    mutationFn: async (token) =>
      (await viseronAPI.post(`ptz/${cameraIdentifier}/preset`, { token })).data,
  });
  const home = useMutation<unknown, types.APIErrorResponse, void>({
    mutationFn: async () =>
      (await viseronAPI.post(`ptz/${cameraIdentifier}/home`, {})).data,
  });
  return { move, stop, gotoPreset, home };
}
