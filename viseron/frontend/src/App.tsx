import PrivateLayout, {
  AdminHome,
  RequirePermission,
  RequireRole,
} from "layouts/PrivateLayout";
import { lazy } from "react";
import { Navigate, useRoutes } from "react-router-dom";

import { PERMISSIONS } from "lib/permissions";

const Cameras = lazy(() => import("pages/Cameras"));
const Tuning = lazy(() => import("pages/Tuning"));
const CameraRecordings = lazy(
  () => import("pages/recordings/CameraRecordings"),
);
const CameraRecordingsDaily = lazy(
  () => import("pages/recordings/CameraRecordingsDaily"),
);
const Configuration = lazy(() => import("pages/Configuration"));
const Components = lazy(() => import("pages/Components"));
const Entities = lazy(() => import("pages/Entities"));
const Events = lazy(() => import("pages/Events"));
const Login = lazy(() => import("pages/Login"));
const Live = lazy(() => import("pages/Live"));
const NotFound = lazy(() => import("pages/NotFound"));
const Onboarding = lazy(() => import("pages/Onboarding"));
const Profile = lazy(() => import("pages/Profile"));
const PublicLayout = lazy(() => import("layouts/PublicLayout"));
const Recordings = lazy(() => import("pages/recordings/Recordings"));
const RecordingSettings = lazy(
  () => import("pages/settings/RecordingSettings"),
);
const StreamEncoder = lazy(() => import("pages/settings/StreamEncoder"));
const Health = lazy(() => import("pages/settings/Health"));
const SystemEvents = lazy(() => import("pages/settings/SystemEvents"));
const Users = lazy(() => import("pages/settings/Users"));
const TemplateEditor = lazy(() => import("pages/settings/TemplateEditor"));
const Logs = lazy(() => import("pages/settings/Logs"));
const CheckFile = lazy(() => import("pages/CheckFile"));
const LockedRecordings = lazy(
  () => import("pages/recordings/LockedRecordings"),
);
const ActivityLog = lazy(() => import("pages/settings/ActivityLog"));
const StorageCleanup = lazy(() => import("pages/settings/StorageCleanup"));
const Timelapse = lazy(() => import("pages/timelapse/Timelapse"));
const CameraTimelapse = lazy(() => import("pages/timelapse/CameraTimelapse"));

function App() {
  const routes = useRoutes([
    {
      element: <PrivateLayout />,
      children: [
        {
          path: "/",
          element: (
            <AdminHome>
              <Cameras />
            </AdminHome>
          ),
        },
        {
          path: "/cameras",
          children: [
            { index: true, element: <Navigate to="/" replace /> },
            {
              element: <RequireRole userRole={["admin"]} />,
              children: [
                {
                  path: ":camera_identifier",
                  children: [{ index: true, element: <Tuning /> }],
                },
              ],
            },
          ],
        },
        {
          element: <RequirePermission permission={PERMISSIONS.playbackView} />,
          children: [
            {
              path: "/recordings",
              children: [
                { index: true, element: <Recordings /> },
                {
                  path: ":camera_identifier",
                  children: [
                    { index: true, element: <CameraRecordings /> },
                    {
                      path: ":date",
                      element: <CameraRecordingsDaily />,
                    },
                  ],
                },
              ],
            },
            {
              path: "/check-file",
              element: <CheckFile />,
            },
            {
              path: "/locked-recordings",
              element: <LockedRecordings />,
            },
            {
              path: "/timelapse",
              children: [
                { index: true, element: <Timelapse /> },
                { path: ":camera_identifier", element: <CameraTimelapse /> },
              ],
            },
            {
              path: "/events",
              element: <Events />,
            },
          ],
        },
        {
          path: "/live",
          element: <Live />,
        },
        {
          path: "/profile",
          element: <Profile />,
        },
        {
          element: <RequireRole userRole={["admin"]} />,
          children: [
            {
              path: "/entities",
              element: <Entities />,
            },
            {
              path: "/components",
              element: <Components />,
            },
            {
              path: "/settings",
              children: [
                {
                  index: true,
                  element: <Navigate to="/settings/recording" replace />,
                },
                {
                  path: "/settings/configuration",
                  element: <Configuration />,
                },
                {
                  path: "/settings/recording",
                  element: <RecordingSettings />,
                },
                {
                  path: "/settings/stream-encoder",
                  element: <StreamEncoder />,
                },
                {
                  path: "/settings/users",
                  element: <Users />,
                },
                {
                  path: "/settings/health",
                  element: <Health />,
                },
                {
                  path: "/settings/system-events",
                  element: <SystemEvents />,
                },
                {
                  path: "/settings/template-editor",
                  element: <TemplateEditor />,
                },
                {
                  path: "/settings/logs",
                  element: <Logs />,
                },
                {
                  path: "/settings/activity-log",
                  element: <ActivityLog />,
                },
                {
                  path: "/settings/storage-cleanup",
                  element: <StorageCleanup />,
                },
              ],
            },
          ],
        },
      ],
    },
    {
      element: <PublicLayout />,
      children: [
        {
          path: "/login",
          element: <Login />,
        },
        {
          path: "/onboarding",
          element: <Onboarding />,
        },
      ],
    },
    {
      path: "*",
      element: <NotFound />,
    },
  ]);

  return routes;
}

export default App;
