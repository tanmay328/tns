import { useMutation, useQuery } from "@tanstack/react-query";
import queryClient, { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

// Queries
async function fetchNVRs(): Promise<types.NVR[]> {
  const response = await viseronAPI.get<{ nvrs?: types.NVR[] } | types.NVR[]>("/nvr");
  if (Array.isArray(response.data)) {
    return response.data;
  }
  return response.data?.nvrs || [];
}

export const useNVRs = () =>
  useQuery({
    queryKey: ["nvrs"],
    queryFn: fetchNVRs,
    staleTime: 1000 * 30,
  });

async function fetchNVR(nvrId: string): Promise<types.NVR> {
  const response = await viseronAPI.get<types.NVR>(`/nvr/${nvrId}`);
  return response.data;
}

export const useNVR = (nvrId: string) =>
  useQuery({
    queryKey: ["nvrs", nvrId],
    queryFn: () => fetchNVR(nvrId),
    enabled: !!nvrId,
    staleTime: 1000 * 30,
  });

async function fetchNVRBrands(): Promise<types.NVRBrand[]> {
  const response = await viseronAPI.get<{ brands?: types.NVRBrand[] } | types.NVRBrand[]>("/nvr/brands");
  if (Array.isArray(response.data)) {
    return response.data;
  }
  return response.data?.brands || [];
}

export const useNVRBrands = () =>
  useQuery({
    queryKey: ["nvr_brands"],
    queryFn: fetchNVRBrands,
    staleTime: 1000 * 60 * 60, // 1 hour
  });

// Mutations
async function addNVR(variables: types.AddNVRParams): Promise<types.NVR> {
  const response = await viseronAPI.post<types.NVR>("/nvr", variables);
  return response.data;
}

export const useAddNVR = () =>
  useMutation({
    mutationFn: addNVR,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["nvrs"] });
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
      queryClient.invalidateQueries({ queryKey: ["/logger/logs"] });
    },
  });

async function testNVRConnection(
  variables: types.TestNVRParams
): Promise<types.TestNVRResponse> {
  const response = await viseronAPI.post<types.TestNVRResponse>(
    "/nvr/test",
    variables
  );
  return response.data;
}

export const useTestNVR = () =>
  useMutation({
    mutationFn: testNVRConnection,
  });

export interface DiscoveredDevice {
  ip: string;
  port: number;
  open_ports: number[];
  onvif: boolean;
  xaddrs: string;
  brand_hint: string;
  device_type: string;
}

export interface DiscoverDevicesResponse {
  subnets: string[];
  devices: DiscoveredDevice[];
}

export async function discoverNetworkDevices(): Promise<DiscoverDevicesResponse> {
  const response = await viseronAPI.get<DiscoverDevicesResponse>("/nvr/discover", {
    timeout: 15000,
  });
  return response.data;
}

export const useDiscoverDevices = () =>
  useMutation({
    mutationFn: discoverNetworkDevices,
  });

async function deleteNVR(nvrId: string): Promise<{ success: boolean }> {
  const response = await viseronAPI.delete<{ success: boolean }>(`/nvr/${nvrId}`);
  return response.data;
}

export const useDeleteNVR = () =>
  useMutation({
    mutationFn: deleteNVR,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["nvrs"] });
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
      queryClient.invalidateQueries({ queryKey: ["/logger/logs"] });
    },
  });
