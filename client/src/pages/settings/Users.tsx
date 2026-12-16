import {
  AddAlt,
  CheckmarkOutline,
  TrashCan,
  UserFollow,
  UserMultiple,
} from "@carbon/icons-react";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Container from "@mui/material/Container";
import Fab from "@mui/material/Fab";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tab from "@mui/material/Tab";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell, { tableCellClasses } from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";
import { styled, useTheme } from "@mui/material/styles";
import { useState } from "react";

import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import AddUserDialog from "components/settings/user/AddUserDialog";
import { ApproveRequestDialog } from "components/settings/user/ApproveRequestDialog";
import UserDialog from "components/settings/user/UserDialog";
import { useTitle } from "hooks/UseTitle";
import {
  ROLE_LABELS,
  useAccessRequests,
  useAuthUsers,
  useRejectAccessRequest,
} from "lib/api/auth";
import { getDayjsFromUnixTimestamp } from "lib/helpers/dates";
import * as types from "lib/types";

const StyledTableCell = styled(TableCell)(() => ({
  [`&.${tableCellClasses.body}`]: {
    fontSize: 14,
    verticalAlign: "middle",
    overflowWrap: "anywhere",
  },
}));

function Users() {
  useTitle("Users & Access Requests");
  const theme = useTheme();
  const authUsers = useAuthUsers();
  const accessRequests = useAccessRequests();
  const rejectRequest = useRejectAccessRequest();

  const [activeTab, setActiveTab] = useState<number>(0);
  const [selectedUser, setSelectedUser] =
    useState<types.AuthUserResponse | null>(null);
  const [selectedRequest, setSelectedRequest] =
    useState<types.AccessRequest | null>(null);
  const [isAddUserOpen, setIsAddUserOpen] = useState(false);

  if (authUsers.isLoading) {
    return <Loading text="Loading Users" />;
  }

  if (authUsers.isError || !authUsers.data) {
    return (
      <ErrorMessage
        text="Error loading users"
        subtext={authUsers.error?.message}
      />
    );
  }

  const pendingRequests = accessRequests.data?.requests || [];

  return (
    <Container
      maxWidth={false}
      sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}
    >
      <Box sx={{ borderBottom: 1, borderColor: "divider", mb: 2 }}>
        <Tabs
          value={activeTab}
          onChange={(_e, val) => setActiveTab(val)}
          textColor="primary"
          indicatorColor="primary"
        >
          <Tab
            icon={<UserMultiple size={18} />}
            iconPosition="start"
            label={`Active Users (${authUsers.data.users.length})`}
          />
          <Tab
            icon={
              <Badge
                badgeContent={pendingRequests.length}
                color="error"
                sx={{ "& .MuiBadge-badge": { right: -6, top: 2 } }}
              >
                <UserFollow size={18} />
              </Badge>
            }
            iconPosition="start"
            label={`Access Requests (${pendingRequests.length})`}
          />
        </Tabs>
      </Box>

      {activeTab === 0 ? (
        <TableContainer component={Paper}>
          <Table
            sx={() => ({
              [`& .${tableCellClasses.root}`]: {
                border: `1px solid ${theme.palette.background.default}`,
              },
            })}
          >
            <TableHead>
              <TableRow>
                <StyledTableCell sx={{ textAlign: "center", width: "60px" }}>
                  #
                </StyledTableCell>
                <StyledTableCell>Display Name</StyledTableCell>
                <StyledTableCell>Username</StyledTableCell>
                <StyledTableCell>Role</StyledTableCell>
                <StyledTableCell>Camera Access</StyledTableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {authUsers.data.users.map((user, index) => (
                <TableRow
                  key={user.username}
                  hover
                  role="button"
                  onClick={() => setSelectedUser(user)}
                  sx={{
                    cursor: "pointer",
                  }}
                >
                  <StyledTableCell
                    sx={{ textAlign: "center", fontWeight: "medium" }}
                  >
                    {index + 1}
                  </StyledTableCell>
                  <StyledTableCell sx={{ fontWeight: 600 }}>
                    {user.name}
                  </StyledTableCell>
                  <StyledTableCell>@{user.username}</StyledTableCell>
                  <StyledTableCell>
                    <Chip
                      label={ROLE_LABELS[user.role] || user.role}
                      size="small"
                      color={
                        user.role === "admin"
                          ? "primary"
                          : user.role === "write"
                            ? "secondary"
                            : "default"
                      }
                      variant={user.role === "admin" ? "filled" : "outlined"}
                      sx={{ fontWeight: 700, fontSize: "0.75rem" }}
                    />
                  </StyledTableCell>
                  <StyledTableCell>
                    {user.assigned_cameras && user.assigned_cameras.length > 0
                      ? `${user.assigned_cameras.length} camera(s) assigned`
                      : "All Cameras (Unrestricted)"}
                  </StyledTableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      ) : (
        <Box>
          {pendingRequests.length === 0 ? (
            <Paper
              sx={{
                p: 6,
                textAlign: "center",
                borderRadius: 2,
                border: "1px dashed",
                borderColor: "divider",
              }}
            >
              <UserFollow
                size={48}
                style={{ opacity: 0.5, marginBottom: 12 }}
              />
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                No Pending Access Requests
              </Typography>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ maxWidth: 460, mx: "auto", mt: 0.5 }}
              >
                When operators or guards request access from the login screen,
                their requests will appear here for review and activation.
              </Typography>
            </Paper>
          ) : (
            <TableContainer component={Paper}>
              <Table
                sx={() => ({
                  [`& .${tableCellClasses.root}`]: {
                    border: `1px solid ${theme.palette.background.default}`,
                  },
                })}
              >
                <TableHead>
                  <TableRow>
                    <StyledTableCell
                      sx={{ textAlign: "center", width: "50px" }}
                    >
                      #
                    </StyledTableCell>
                    <StyledTableCell>Display Name</StyledTableCell>
                    <StyledTableCell>Username</StyledTableCell>
                    <StyledTableCell>Requested Profile</StyledTableCell>
                    <StyledTableCell>Email</StyledTableCell>
                    <StyledTableCell>Phone</StyledTableCell>
                    <StyledTableCell>Requested Date</StyledTableCell>
                    <StyledTableCell
                      sx={{ textAlign: "center", width: "240px" }}
                    >
                      Actions
                    </StyledTableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {pendingRequests.map((req, index) => (
                    <TableRow key={req.id} hover>
                      <StyledTableCell
                        sx={{ textAlign: "center", fontWeight: "medium" }}
                      >
                        {index + 1}
                      </StyledTableCell>
                      <StyledTableCell sx={{ fontWeight: 600 }}>
                        {req.name}
                      </StyledTableCell>
                      <StyledTableCell>@{req.username}</StyledTableCell>
                      <StyledTableCell>
                        <Chip
                          label={ROLE_LABELS[req.role] || req.role}
                          size="small"
                          color={req.role === "write" ? "secondary" : "default"}
                          sx={{ fontWeight: 600 }}
                        />
                      </StyledTableCell>
                      <StyledTableCell>{req.email || "—"}</StyledTableCell>
                      <StyledTableCell>{req.phone || "—"}</StyledTableCell>
                      <StyledTableCell>
                        {req.created_at
                          ? getDayjsFromUnixTimestamp(req.created_at).format(
                              "YYYY-MM-DD HH:mm",
                            )
                          : "—"}
                      </StyledTableCell>
                      <StyledTableCell sx={{ textAlign: "center" }}>
                        <Stack
                          direction="row"
                          spacing={1}
                          justifyContent="center"
                        >
                          <Button
                            size="small"
                            variant="contained"
                            color="success"
                            startIcon={<CheckmarkOutline size={14} />}
                            onClick={() => setSelectedRequest(req)}
                            sx={{ textTransform: "none", fontWeight: 600 }}
                          >
                            Review &amp; Approve
                          </Button>
                          <Button
                            size="small"
                            variant="outlined"
                            color="error"
                            startIcon={<TrashCan size={14} />}
                            onClick={() => rejectRequest.mutate(req.id)}
                            disabled={rejectRequest.isPending}
                            sx={{ textTransform: "none" }}
                          >
                            Reject
                          </Button>
                        </Stack>
                      </StyledTableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Box>
      )}

      {selectedUser && (
        <UserDialog user={selectedUser} onClose={() => setSelectedUser(null)} />
      )}
      {selectedRequest && (
        <ApproveRequestDialog
          request={selectedRequest}
          onClose={() => setSelectedRequest(null)}
        />
      )}
      {activeTab === 0 && (
        <Fab
          variant="extended"
          color="primary"
          aria-label="add"
          sx={{ zIndex: 100, position: "fixed", bottom: 30, right: 30 }}
          onClick={() => setIsAddUserOpen(true)}
        >
          <AddAlt size={20} style={{ marginRight: 8 }} />
          Add User
        </Fab>
      )}
      {isAddUserOpen && (
        <AddUserDialog onClose={() => setIsAddUserOpen(false)} />
      )}
    </Container>
  );
}

export default Users;
