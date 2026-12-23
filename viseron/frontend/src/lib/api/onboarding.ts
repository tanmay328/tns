import { useMutation } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import { clientId, viseronAPI } from "lib/api/client";
import { storeTokens } from "lib/tokens";
import * as types from "lib/types";

type OnboardingVariables = {
  name: string;
  username: string;
  password: string;
  setupCode?: string;
};

async function onboarding({
  name,
  username,
  password,
  setupCode,
}: OnboardingVariables) {
  const response = await viseronAPI.post<types.OnboardingResponse>(
    "/onboarding",
    {
      client_id: clientId(),
      name,
      username,
      password,
      ...(setupCode ? { setup_code: setupCode } : {}),
    },
  );
  return response.data;
}

export const useOnboarding = () => {
  const toast = useToast();
  return useMutation<
    types.OnboardingResponse,
    types.APIErrorResponse,
    OnboardingVariables
  >({
    mutationFn: onboarding,
    onSuccess: async (data, _variables, _context) => {
      storeTokens(data);
      toast.success("User created successfully");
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
