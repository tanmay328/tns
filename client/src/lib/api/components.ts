import {
  UseMutationOptions,
  UseQueryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { AxiosError } from "axios";

import { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

export async function getComponents(
  includeInternal = false,
): Promise<types.ComponentsListResponse> {
  const response = await viseronAPI.get<types.ComponentsListResponse>(
    `components?include_internal=${includeInternal}`,
  );
  return response.data;
}

export const useComponents = (
  includeInternal = false,
  configOptions?: Omit<
    UseQueryOptions<types.ComponentsListResponse, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >,
) =>
  useQuery({
    queryKey: ["components", includeInternal],
    queryFn: () => getComponents(includeInternal),
    ...configOptions,
  });

export async function getComponentDetail(
  componentName: string,
): Promise<types.ComponentDetail> {
  const response = await viseronAPI.get<types.ComponentDetail>(
    `components/${componentName}`,
  );
  return response.data;
}

export const useComponentDetail = (
  componentName: string,
  configOptions?: Omit<
    UseQueryOptions<types.ComponentDetail, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >,
) =>
  useQuery({
    queryKey: ["components", "detail", componentName],
    queryFn: () => getComponentDetail(componentName),
    enabled: !!componentName,
    ...configOptions,
  });

export async function updateComponent(
  componentName: string,
  payload: types.UpdateComponentPayload,
): Promise<types.UpdateComponentResponse> {
  const response = await viseronAPI.put<types.UpdateComponentResponse>(
    `components/${componentName}`,
    payload,
  );
  return response.data;
}

export const useUpdateComponent = (
  componentName: string,
  mutationOptions?: Omit<
    UseMutationOptions<
      types.UpdateComponentResponse,
      AxiosError<types.UpdateComponentResponse>,
      types.UpdateComponentPayload
    >,
    "mutationFn"
  >,
) => {
  const queryClient = useQueryClient();

  return useMutation<
    types.UpdateComponentResponse,
    AxiosError<types.UpdateComponentResponse>,
    types.UpdateComponentPayload
  >({
    mutationFn: (payload: types.UpdateComponentPayload) =>
      updateComponent(componentName, payload),
    ...mutationOptions,
    onSuccess: async (data, variables, onMutateResult, context) => {
      await queryClient.invalidateQueries({
        queryKey: ["components"],
      });
      await queryClient.invalidateQueries({
        queryKey: ["components", "detail", componentName],
      });
      if (mutationOptions?.onSuccess) {
        await mutationOptions.onSuccess(
          data,
          variables,
          onMutateResult,
          context,
        );
      }
    },
  });
};
