import { StrictMode, Suspense, lazy, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Routes,
  Route,
  useLocation,
  Link,
} from "react-router-dom";
import Landing from "./pages/Landing";
import { Loading } from "./components/ui";
import PublicHeader from "./components/PublicHeader";
import { demo } from "./api/client";
import "./styles.css";
import "./workspace.css";
const Workspace = lazy(() => import("./pages/Workspace")),
  Browse = lazy(() => import("./pages/Browse")),
  SignIn = lazy(() => import("./pages/SignIn")),
  Admin = lazy(() => import("./pages/Admin"));
try {
  document.documentElement.dataset.theme =
    localStorage.getItem("reclaim-theme") === "light" ? "light" : "dark";
} catch {
  /* Use default dark theme. */
}
function App() {
  const loc = useLocation();
  const previous = useRef(loc.pathname);
  useEffect(() => {
    if (loc.hash) {
      document.getElementById(loc.hash.slice(1))?.scrollIntoView();
    } else if (previous.current !== loc.pathname) {
      window.scrollTo(0, 0);
      document.getElementById("main-content")?.focus({ preventScroll: true });
    }
    previous.current = loc.pathname;
  }, [loc.pathname, loc.hash]);
  return (
    <>
      <a className="skip" href="#main-content">
        Skip to content
      </a>
      {demo && loc.pathname !== "/" && (
        <div
          role="region"
          aria-label="Development environment"
          className="demo-banner"
        >
          Development demo · Fictional records · Changes last for this session
          only
        </div>
      )}
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route
            path="/browse"
            element={
              <>
                <PublicHeader />
                <main
                  id="main-content"
                  tabIndex={-1}
                  className="wrap public-page"
                >
                  <Browse />
                </main>
              </>
            }
          />
          <Route path="/signin" element={<SignIn />} />
          <Route path="/app/*" element={<Workspace />} />
          <Route path="/admin/*" element={<Admin />} />
          <Route
            path="*"
            element={
              <>
                <PublicHeader />
                <main id="main-content" className="wrap public-page">
                  <h1>Page not found</h1>
                  <Link to="/">Return home</Link>
                </main>
              </>
            }
          />
        </Routes>
      </Suspense>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
