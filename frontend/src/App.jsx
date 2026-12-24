import { Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider, RequireAuth, useAuth } from "./auth/AuthContext.jsx";
import AppLayout from "./components/layout/AppLayout.jsx";
import { canOpen, navItemFor } from "./components/layout/navItems.js";
import HomePage from "./pages/HomePage.jsx";
import InsurancePage from "./pages/InsurancePage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import ReportsPage from "./pages/ReportsPage.jsx";
import { BranchProvider } from "./branch/BranchContext.jsx";

/** Opens a module page only for the roles its menu item allows (navItems.js); others go Home. */
function ModuleRoute({ path, children }) {
  const { user } = useAuth();
  const item = navItemFor(path);
  return item && !canOpen(item, user) ? <Navigate to="/" replace /> : children;
}

// Add new pages here and a matching entry in components/layout/navItems.js
export default function App() {
  return (
    <AuthProvider>
      <BranchProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAuth>
                <AppLayout />
              </RequireAuth>
            }
          >
            <Route index element={<HomePage />} />
            <Route path="insurance" element={<ModuleRoute path="/insurance"><InsurancePage /></ModuleRoute>} />
            <Route path="reports" element={<ModuleRoute path="/reports"><ReportsPage /></ModuleRoute>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BranchProvider>
    </AuthProvider>
  );
}