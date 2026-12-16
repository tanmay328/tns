import { useMutation, useQuery } from "@tanstack/react-query";
import queryClient, { viseronAPI } from "lib/api/client";
import { useToast } from "hooks/UseToast";

export interface Room {
  id: string;
  name: string;
  description: string;
  camera_identifiers: string[];
  created_at: string;
}

export interface CreateRoomVariables {
  id?: string;
  name: string;
  description?: string;
  camera_identifiers?: string[];
}

export interface UpdateRoomVariables {
  roomId: string;
  name?: string;
  description?: string;
  camera_identifiers?: string[];
}

export interface AddCameraToRoomVariables {
  roomId: string;
  name: string;
  host: string;
  port?: number;
  username?: string;
  password?: string;
  path?: string;
}

// Queries
async function fetchRooms(): Promise<Room[]> {
  const response = await viseronAPI.get<{ rooms: Room[] }>("/rooms");
  return response.data.rooms || [];
}

export const useRooms = () =>
  useQuery({
    queryKey: ["rooms"],
    queryFn: fetchRooms,
    staleTime: 1000 * 30,
  });

async function fetchRoom(roomId: string): Promise<Room> {
  const response = await viseronAPI.get<Room>(`/rooms/${roomId}`);
  return response.data;
}

export const useRoom = (roomId: string) =>
  useQuery({
    queryKey: ["rooms", roomId],
    queryFn: () => fetchRoom(roomId),
    enabled: !!roomId,
    staleTime: 1000 * 30,
  });

// Mutations
export const useCreateRoom = () => {
  const toast = useToast();
  return useMutation({
    mutationFn: async (variables: CreateRoomVariables) => {
      const response = await viseronAPI.post<Room>("/rooms", variables);
      return response.data;
    },
    onSuccess: (data) => {
      toast.success(`Room '${data.name}' created successfully`);
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
    },
    onError: (error: any) => {
      toast.error(error?.response?.data?.error || "Failed to create room");
    },
  });
};

export const useUpdateRoom = () => {
  const toast = useToast();
  return useMutation({
    mutationFn: async ({ roomId, ...variables }: UpdateRoomVariables) => {
      const response = await viseronAPI.put<Room>(`/rooms/${roomId}`, variables);
      return response.data;
    },
    onSuccess: (data) => {
      toast.success(`Room '${data.name}' updated`);
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
      queryClient.invalidateQueries({ queryKey: ["rooms", data.id] });
    },
    onError: (error: any) => {
      toast.error(error?.response?.data?.error || "Failed to update room");
    },
  });
};

export const useDeleteRoom = () => {
  const toast = useToast();
  return useMutation({
    mutationFn: async (roomId: string) => {
      const response = await viseronAPI.delete(`/rooms/${roomId}`);
      return response.data;
    },
    onSuccess: () => {
      toast.success("Room deleted successfully");
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
    },
    onError: (error: any) => {
      toast.error(error?.response?.data?.error || "Failed to delete room");
    },
  });
};

export const useAddCameraToRoom = () => {
  const toast = useToast();
  return useMutation({
    mutationFn: async ({ roomId, ...variables }: AddCameraToRoomVariables) => {
      const response = await viseronAPI.post<{
        success: boolean;
        camera_identifier: string;
        room: Room | null;
      }>(`/rooms/${roomId}/camera`, variables);
      return response.data;
    },
    onSuccess: (data) => {
      toast.success(
        data.room?.name
          ? `Camera added to '${data.room.name}' successfully!`
          : `Camera added successfully!`,
      );
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
      if (data.room?.id) {
        queryClient.invalidateQueries({ queryKey: ["rooms", data.room.id] });
      }
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] });
    },
    onError: (error: any) => {
      toast.error(error?.response?.data?.error || "Failed to add camera to room");
    },
  });
};

export const useDeleteCameraFromRoom = () => {
  const toast = useToast();
  return useMutation({
    mutationFn: async ({
      roomId,
      cameraIdentifier,
    }: {
      roomId: string;
      cameraIdentifier: string;
    }) => {
      const response = await viseronAPI.delete<{
        success: boolean;
        deleted: string;
        room: Room;
      }>(`/rooms/${roomId}/camera/${cameraIdentifier}`);
      return response.data;
    },
    onSuccess: (data) => {
      toast.success(`Camera '${data.deleted}' removed successfully`);
      queryClient.invalidateQueries({ queryKey: ["rooms"] });
      queryClient.invalidateQueries({ queryKey: ["rooms", data.room.id] });
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] });
      queryClient.invalidateQueries({ queryKey: ["system", "health"] });
    },
    onError: (error: any) => {
      toast.error(error?.response?.data?.error || "Failed to remove camera");
    },
  });
};
