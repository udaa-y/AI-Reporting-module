import { FileBarChart, LayoutDashboard, ShieldCheck } from "lucide-react";

/**
 * Main menu: one entry per module.
 *   to     route path (also add a <Route> in App.jsx)
 *   roles  who may open it, e.g. ["superadmin", "admin"]; leave out = every login
 *   soon   shown greyed out with a "Soon" tag, not clickable (no page yet)
 * Branch access is not set here: every page follows the branch picked in the top bar,
 * and the backend keeps admin/staff on their own branch.
 */
export const NAV_ITEMS = [
  { to: "/", label: "Home", icon: LayoutDashboard, end: true },
  { to: "/insurance", label: "Insurance", icon: ShieldCheck, roles: ["superadmin", "admin"] },
  { to: "/reports", label: "Reports", icon: FileBarChart },          // every login; each report has its own ROLES in the backend
];

/** Whether a user may see/open a menu item. */
export const canOpen = (item, user) => !item.roles || item.roles.includes(user?.role);

export const navItemFor = (path) => NAV_ITEMS.find((i) => i.to === path);