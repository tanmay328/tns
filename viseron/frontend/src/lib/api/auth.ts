import {
  UseQueryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { clientId, viseronAPI } from "lib/api/client";
import type { PermissionOverrides } from "lib/permissions";
import { clearTokens, setManualLogout, storeTokens } from "lib/tokens";
import * as types from "lib/types";

export const ROLE_LABELS: Record<string, string> = {
  admin: "Super Admin",
  write: "Live View + Playback",
  read: "Live View Only",
  liveview_playback: "Live View + Playback",
  liveview: "Live View Only",
};

interface AuthCreateVariables {
  name: string;
  username: string;
  password: string;
  role: types.AuthUserResponse["role"];
  permission_overrides?: PermissionOverrides | null;
}

async function authCreate({
  name,
  username,
  password,
  role,
  permission_overrides,
}: AuthCreateVariables) {
  const response = await viseronAPI.post(`/auth/create`, {
    name,
    username,
    password,
    role,
    permission_overrides: permission_overrides ?? null,
  });
  return response.data;
}

export const useAuthCreate = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    AuthCreateVariables
  >({
    mutationFn: authCreate,
    onSuccess: async (_data, _variables, _context) => {
      toast.success("User created successfully");
      queryClient.invalidateQueries({
        queryKey: ["auth", "users"],
      });
    },
    onError: async (error, _variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error creating user: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

type AuthUserRequest = {
  username: string;
};

type AuthUserVariables = {
  username: string;
  configOptions?: Omit<
    UseQueryOptions<types.AuthUserResponse, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};

async function authUser({ username }: AuthUserRequest) {
  const response = await viseronAPI.get<types.AuthUserResponse>(
    `/auth/user/${username}`,
  );
  return response.data;
}

export const useAuthUser = ({ username, configOptions }: AuthUserVariables) =>
  useQuery({
    queryKey: ["auth", "user", username],
    queryFn: async () => authUser({ username }),
    ...configOptions,
  });

async function authUsers() {
  const response = await viseronAPI.get<types.AuthUsersResponse>("/auth/users");
  return response.data;
}

export const useAuthUsers = () =>
  useQuery({
    queryKey: ["auth", "users"],
    queryFn: async () => authUsers(),
  });

interface AuthLoginVariables {
  username: string;
  password: string;
}

async function authLogin({ username, password }: AuthLoginVariables) {
  const response = await viseronAPI.post("/auth/login", {
    username,
    password,
    client_id: clientId(),
  });
  return response.data;
}

export const useAuthLogin = () =>
  useMutation<
    types.AuthLoginResponse,
    types.APIErrorResponse,
    AuthLoginVariables
  >({
    mutationFn: authLogin,
    onSuccess: async (data, _variables, _context) => {
      storeTokens(data);
      // Reset manual logout flag on successful login
      setManualLogout(false);
    },
  });

async function authLogout() {
  const response = await viseronAPI.post("/auth/logout");
  return response.data;
}

export const useAuthLogout = () =>
  useMutation<types.APISuccessResponse, types.APIErrorResponse>({
    mutationFn: authLogout,
    onSuccess: async (_data, _variables, _context) => {
      // Set flag to indicate this is a manual logout
      setManualLogout(true);
      clearTokens();
      // Clear all queries except auth.enabled to prevent unnecessary refetching
      queryClient.removeQueries({
        predicate: (query) => {
          const isAuthEnabled =
            query.queryKey[0] === "auth" && query.queryKey[1] === "enabled";
          return !isAuthEnabled;
        },
      });
    },
  });

async function authEnabled() {
  const response =
    await viseronAPI.get<types.AuthEnabledResponse>("/auth/enabled");
  return response.data;
}

export const useAuthEnabled = () =>
  useQuery({
    queryKey: ["auth", "enabled"],
    queryFn: async () => authEnabled(),
  });

async function authDelete(user: types.AuthUserResponse) {
  const response = await viseronAPI.delete(`/auth/user/${user.id}`);
  return response.data;
}

export const useAuthDelete = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    types.AuthUserResponse
  >({
    mutationFn: authDelete,
    onSuccess: async (_data, user, _context) => {
      toast.success(`User "${user.username}" deleted successfully`);
      queryClient.invalidateQueries({
        queryKey: ["auth", "users"],
      });
    },
    onError: async (error, user, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error deleting user "${user.username}": ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

async function authAdminChangePassword(
  user: types.AuthUserResponse,
  newPassword: string,
) {
  const response = await viseronAPI.put(
    `/auth/user/${user.id}/admin_change_password`,
    {
      new_password: newPassword,
    },
  );
  return response.data;
}

export const useAuthAdminChangePassword = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    { user: types.AuthUserResponse; newPassword: string }
  >({
    mutationFn: ({ user, newPassword }) =>
      authAdminChangePassword(user, newPassword),
    onSuccess: async (_data, variables, _context) => {
      toast.success(
        `Password for user "${variables.user.username}" changed successfully`,
      );
    },
    onError: async (error, variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error changing password for user "${variables.user.username}": ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

async function authUpdateUser({
  id,
  name,
  username,
  role,
  assigned_cameras,
  permission_overrides,
}: types.AuthUserResponse) {
  const response = await viseronAPI.put(`/auth/user/${id}`, {
    name,
    username,
    role,
    assigned_cameras:
      assigned_cameras && assigned_cameras.length > 0 ? assigned_cameras : null,
    ...(permission_overrides !== undefined ? { permission_overrides } : {}),
  });
  return response.data;
}

export const useAuthUpdateUser = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    types.AuthUserResponse
  >({
    mutationFn: authUpdateUser,
    onSuccess: async (_data, user, _context) => {
      toast.success(`User "${user.username}" updated successfully`);
      queryClient.invalidateQueries({
        queryKey: ["auth", "users"],
      });
    },
    onError: async (error, user, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error updating user "${user.username}": ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

export interface RequestAccessVariables {
  name: string;
  username: string;
  password: string;
  role: "write" | "read";
  email?: string;
  phone?: string;
}

export type SubmitAccessRequestVariables = RequestAccessVariables;

async function requestAccess(data: RequestAccessVariables) {
  const response = await viseronAPI.post<{
    request: types.AccessRequest;
    message: string;
  }>("/auth/access_request", data);
  return response.data;
}

export const useRequestAccess = () => {
  const toast = useToast();
  return useMutation<
    { request: types.AccessRequest; message: string },
    types.APIErrorResponse,
    RequestAccessVariables
  >({
    mutationFn: requestAccess,
    onSuccess: () => {
      toast.success("Access request submitted successfully!");
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error
          ? `Request failed: ${error.response.data.error}`
          : `Failed to submit access request: ${error.message}`,
      );
    },
  });
};

export const useSubmitAccessRequest = useRequestAccess;

async function getAccessRequests() {
  const response = await viseronAPI.get<types.AccessRequestsResponse>(
    "/auth/access_requests",
  );
  return response.data;
}

export const useAccessRequests = () =>
  useQuery({
    queryKey: ["auth", "access_requests"],
    queryFn: getAccessRequests,
    refetchInterval: 10000,
  });

export interface ApproveAccessRequestVariables {
  requestId: string;
  role?: "admin" | "write" | "read";
  assigned_cameras?: string[] | null;
  permission_overrides?: PermissionOverrides | null;
}

async function approveAccessRequest({
  requestId,
  role,
  assigned_cameras,
  permission_overrides,
}: ApproveAccessRequestVariables) {
  const response = await viseronAPI.post<{
    user: types.AuthUserResponse;
    message: string;
  }>(`/auth/access_requests/${requestId}/approve`, {
    role,
    assigned_cameras,
    permission_overrides: permission_overrides ?? null,
  });
  return response.data;
}

export const useApproveAccessRequest = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<
    { user: types.AuthUserResponse; message: string },
    types.APIErrorResponse,
    ApproveAccessRequestVariables
  >({
    mutationFn: approveAccessRequest,
    onSuccess: () => {
      toast.success("User approved and activated successfully!");
      activeQueryClient.invalidateQueries({
        queryKey: ["auth", "access_requests"],
      });
      activeQueryClient.invalidateQueries({ queryKey: ["auth", "users"] });
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error
          ? `Approval failed: ${error.response.data.error}`
          : `Failed to approve user: ${error.message}`,
      );
    },
  });
};

async function rejectAccessRequest(requestId: string) {
  const response = await viseronAPI.post<{ message: string }>(
    `/auth/access_requests/${requestId}/reject`,
  );
  return response.data;
}

export const useRejectAccessRequest = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<{ message: string }, types.APIErrorResponse, string>({
    mutationFn: rejectAccessRequest,
    onSuccess: () => {
      toast.info("Access request rejected");
      activeQueryClient.invalidateQueries({
        queryKey: ["auth", "access_requests"],
      });
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error
          ? `Rejection failed: ${error.response.data.error}`
          : `Failed to reject request: ${error.message}`,
      );
    },
  });
};
