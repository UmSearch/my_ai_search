import { useEffect, useState } from "react";
import App from "../App";
import AdminPanel from "./admin/AdminPanel";
import AuthScreen, { authErrorMessage } from "./AuthScreen";
import { getCurrentUser, logoutUser } from "../api/client";
import { DEMO_MODE, DEMO_USER } from "../demo/config";
import DemoTour from "../demo/DemoTour";

export default function SessionApp() {
  const [user, setUser] = useState(DEMO_MODE ? DEMO_USER : null);
  const [view, setView] = useState(DEMO_MODE ? "chat" : "loading");
  const [notice, setNotice] = useState("");
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const [demoSection, setDemoSection] = useState("documents");
  useEffect(() => {
    if (!DEMO_MODE) return;
    const navigate = ({ detail }) => {
      setView(detail.scene === "admin" ? "admin" : "chat");
      if (detail.section) setDemoSection(detail.section);
    };
    window.addEventListener("demo:navigate", navigate);
    return () => window.removeEventListener("demo:navigate", navigate);
  }, []);

  useEffect(() => {
    if (DEMO_MODE) return;
    let active = true;
    getCurrentUser().then((current) => {
      if (!active) return;
      if (current?.id && current?.email) {
        setUser(current);
        setView("chat");
      } else setView("auth");
    }).catch((error) => {
      if (!active) return;
      if (error.status !== 401) setNotice(authErrorMessage(error));
      setView("auth");
    });
    const expired = () => {
      setUser(null);
      setNotice("Сессия истекла. Войдите снова.");
      setView("auth");
    };
    window.addEventListener("auth:expired", expired);
    return () => {
      active = false;
      window.removeEventListener("auth:expired", expired);
    };
  }, []);

  async function logout() {
    if (DEMO_MODE) { setView("chat"); return; }
    if (logoutBusy) return;
    setLogoutBusy(true);
    setLogoutError("");
    try {
      await logoutUser();
      setUser(null);
      setNotice("");
      setView("auth");
    } catch (error) {
      setLogoutError("Не удалось выйти. Проверьте соединение и попробуйте снова.");
    } finally {
      setLogoutBusy(false);
    }
  }

  if (view === "loading") return (
    <main className="auth-loading" role="status">
      <img src="/logo.png" alt="" />
      <strong>Умный поиск</strong>
      <span>Проверяем вход…</span>
    </main>
  );

  if (view === "auth") return <AuthScreen
    notice={notice}
    onAuthenticated={(current) => { setUser(current); setNotice(""); setLogoutError(""); setView("chat"); }}
    onGuest={() => { setUser(null); setView("chat"); }}
  />;

  return <>
    {DEMO_MODE && <DemoTour onHome={() => setView("chat")} />}
    {view === "admin" && user?.role === "admin" && <AdminPanel demoSection={demoSection} user={user} onBack={() => setView("chat")} onLogout={logout} logoutBusy={logoutBusy} logoutError={logoutError} />}
    <div style={{ height: "100%", display: view === "admin" ? "none" : "block" }}>
    <App
    onAdmin={() => setView("admin")}
    key={user ? `user-${user.id}` : "guest"}
    user={user}
    onLogin={() => { setNotice(""); setView("auth"); }}
    onLogout={logout}
    logoutBusy={logoutBusy}
    logoutError={logoutError}
  />
    </div>
  </>;
}


