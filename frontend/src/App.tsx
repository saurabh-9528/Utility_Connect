import { useEffect } from "react";

import { AuthProvider, useAuth } from "./auth/AuthContext";
import { AppShell } from "./components/AppShell";
import { ToastProvider } from "./components/Toast";
import { AdminDashboardPage } from "./pages/admin/AdminDashboardPage";
import { AuditLogsPage } from "./pages/admin/AuditLogsPage";
import { ConsumerDetailPage } from "./pages/admin/ConsumerDetailPage";
import { ConsumersPage } from "./pages/admin/ConsumersPage";
import { GrievancesPage } from "./pages/admin/GrievancesPage";
import { PhasePlaceholderPage } from "./pages/admin/PhasePlaceholderPage";
import { ReadingsPage } from "./pages/admin/ReadingsPage";
import { ReportsAnalyticsPage } from "./pages/admin/ReportsAnalyticsPage";
import { SettingsQrPage } from "./pages/admin/SettingsQrPage";
import { WhatsAppLogsPage } from "./pages/admin/WhatsAppLogsPage";
import { LoginPage } from "./pages/auth/LoginPage";
import { GrievanceDetailPage } from "./pages/shared/GrievanceDetailPage";
import { ReadingVerifyPage } from "./pages/shared/ReadingVerifyPage";
import { StaffDashboardPage } from "./pages/staff/StaffDashboardPage";
import { ProtectedRoute, getHomeRouteForRole, useLocationPath } from "./router/Router";

function AppRoutes() {
  const { user, isLoading } = useAuth();
  const [path, navigate] = useLocationPath();

  useEffect(() => {
    if (isLoading) return;
    if (path === "/" || path === "") {
      navigate(user ? getHomeRouteForRole(user.role) : "/login", true);
    } else if (path === "/login" && user) {
      navigate(getHomeRouteForRole(user.role), true);
    }
  }, [isLoading, navigate, path, user]);

  if (path === "/login") {
    return <LoginPage onNavigate={navigate} />;
  }

  const consumerDetailMatch = path.match(/^\/admin\/consumers\/([^/]+)$/);
  const adminVerifyMatch = path.match(/^\/admin\/readings\/([^/]+)\/verify$/);
  const staffVerifyMatch = path.match(/^\/staff\/readings\/([^/]+)\/verify$/);
  const adminGrievanceMatch = path.match(/^\/admin\/grievances\/([^/]+)$/);
  const staffGrievanceMatch = path.match(/^\/staff\/grievances\/([^/]+)$/);

  if (path.startsWith("/staff")) {
    let title = "Staff Dashboard";
    let content = <StaffDashboardPage onNavigate={navigate} />;

    if (path === "/staff/grievances") {
      title = "Assigned Grievances";
      content = <GrievancesPage basePath="/staff/grievances" onNavigate={navigate} />;
    } else if (staffGrievanceMatch) {
      title = "Complaint Details";
      content = (
        <GrievanceDetailPage
          grievanceId={staffGrievanceMatch[1]}
          backPath="/staff/grievances"
          onNavigate={navigate}
        />
      );
    } else if (path === "/staff/readings") {
      title = "Reading Verification Tasks";
      content = (
        <ReadingsPage
          basePath="/staff/readings"
          defaultStatus="PENDING_REVIEW"
          onNavigate={navigate}
        />
      );
    } else if (staffVerifyMatch) {
      title = "Reading Verification";
      content = (
        <ReadingVerifyPage
          readingId={staffVerifyMatch[1]}
          backPath="/staff/readings"
          onNavigate={navigate}
        />
      );
    }

    return (
      <ProtectedRoute allowedRoles={["STAFF"]} onNavigate={navigate}>
        <AppShell currentPath={path} title={title} onNavigate={navigate}>
          {content}
        </AppShell>
      </ProtectedRoute>
    );
  }

  let adminTitle = "Admin Dashboard";
  let adminContent = <AdminDashboardPage onNavigate={navigate} />;

  if (path === "/admin/consumers") {
    adminTitle = "Consumer Management";
    adminContent = <ConsumersPage onNavigate={navigate} />;
  } else if (consumerDetailMatch) {
    adminTitle = "Consumer Details";
    adminContent = <ConsumerDetailPage consumerId={consumerDetailMatch[1]} onNavigate={navigate} />;
  } else if (path === "/admin/readings") {
    adminTitle = "Meter Reading Management";
    adminContent = <ReadingsPage basePath="/admin/readings" onNavigate={navigate} />;
  } else if (adminVerifyMatch) {
    adminTitle = "Reading Verification";
    adminContent = (
      <ReadingVerifyPage
        readingId={adminVerifyMatch[1]}
        backPath="/admin/readings"
        onNavigate={navigate}
      />
    );
  } else if (path === "/admin/grievances") {
    adminTitle = "Grievance Management";
    adminContent = <GrievancesPage basePath="/admin/grievances" onNavigate={navigate} />;
  } else if (adminGrievanceMatch) {
    adminTitle = "Grievance Details";
    adminContent = (
      <GrievanceDetailPage
        grievanceId={adminGrievanceMatch[1]}
        backPath="/admin/grievances"
        onNavigate={navigate}
      />
    );
  } else if (path === "/admin/staff") {
    adminTitle = "Staff Management";
    adminContent = (
      <PhasePlaceholderPage
        title="Staff Management"
        phaseLabel="PLANNED"
        description="Staff account CRUD and workload summary endpoints are scheduled for Phase 10/11."
      />
    );
  } else if (path === "/admin/reports") {
    adminTitle = "Reports & Analytics";
    adminContent = <ReportsAnalyticsPage />;
  } else if (path === "/admin/logs/whatsapp") {
    adminTitle = "WhatsApp Activity Logs";
    adminContent = <WhatsAppLogsPage />;
  } else if (path === "/admin/logs/audit") {
    adminTitle = "Audit Logs";
    adminContent = <AuditLogsPage />;
  } else if (path === "/admin/settings") {
    adminTitle = "Settings & QR Entry";
    adminContent = <SettingsQrPage />;
  }

  return (
    <ProtectedRoute allowedRoles={["ADMIN"]} onNavigate={navigate}>
      <AppShell currentPath={path} title={adminTitle} onNavigate={navigate}>
        {adminContent}
      </AppShell>
    </ProtectedRoute>
  );
}

export function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </ToastProvider>
  );
}

export default App;
