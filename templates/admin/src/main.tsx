import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, useLocation } from "react-router-dom";
import App from "@/App";
import "@/index.css";

// Loaded only when somebody opens /admin, so visitors do not download it.
const Admin = lazy(() => import("@/admin/Admin"));

function Site() {
  const { pathname } = useLocation();
  if (!/^\/admin\/?$/i.test(pathname)) return <App />;
  return (
    <Suspense fallback={null}>
      <Admin />
    </Suspense>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Site />
    </BrowserRouter>
  </StrictMode>,
);
