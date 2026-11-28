import { createContext, useContext } from "react";
import { Session } from "./api";

export const SessionContext = createContext<Session>({ auth_enabled: false, user: null, permissions: ["read", "plan", "data", "audit", "admin"] });
export const useSession = () => useContext(SessionContext);
export const can = (s: Session, perm: string) => s.permissions.includes(perm);
export const ROLE_LABEL: Record<string, string> = {
  viewer: "Viewer",
  planner: "Planner",
  data_steward: "Data steward",
  admin: "Administrator",
};
