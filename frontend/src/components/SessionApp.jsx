import { useEffect, useState } from "react";
import App from "../App";
import AdminPanel from "./admin/AdminPanel";
import AuthScreen, { authErrorMessage } from "./AuthScreen";
import { getCurrentUser, healthCheck, logoutUser, request } from "../api/client";
import { DEMO_MODE } from "../demo/config";
import DemoTour from "../demo/DemoTour";

export default function SessionApp() {
  const [user, setUser] = useState(null);
  const [view, setView] = useState("loading");
  const [attempt, setAttempt] = useState(0);
  const [notice, setNotice] = useState("");
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const [demoSection, setDemoSection] = useState("documents");
  useEffect(() => {
    if (!DEMO_MODE || user?.role !== "admin") return;
    const navigate = ({ detail }) => {
      setView(detail.scene === "admin" ? "admin" : "chat");
      if (detail.section) setDemoSection(detail.section);
    };
    window.addEventListener("demo:navigate", navigate);
    return () => window.removeEventListener("demo:navigate", navigate);
  }, [user]);

  useEffect(() => {
    let active = true;
    let timer;
    if (DEMO_MODE) {
      async function connect() {
        try {
          const health = await healthCheck();
          if (!active) return;
          if (health.models !== "ready") {
            if (health.models === "failed" || health.models === "disabled") {
              throw new Error("Модели ИИ не готовы. Проверьте журнал presentation-app и состояние GPU.");
            }
            setNotice("Загружаются модели ИИ" + (health.stage ? " · " + health.stage : "") + "…");
            timer = setTimeout(connect, 6000);
            return;
          }
          await request("/presentation/session", { method: "POST", cache: "no-store" });
          const account = await getCurrentUser();
          if (!active) return;
          if (!account?.id || account.role !== "admin" || account.email !== "presenter@example.com") {
            throw new Error("Сервер не подтвердил учётную запись администратора стенда.");
          }
          setUser(account);
          setNotice("");
          setView("chat");
        } catch (error) {
          if (!active) return;
          const starting = [502, 503, 504].includes(error.status) || error.code === "NETWORK_ERROR";
          setNotice(starting ? "Стенд запускается. На первом старте идёт загрузка и индексация руководств…" :
            error.userMessage || error.message);
          if (starting) timer = setTimeout(connect, 10000);
          else setView("presentation-error");
        }
      }
      const renew = () => { setUser(null); setView("loading"); setAttempt(n => n + 1); };
      window.addEventListener("auth:expired", renew);
      connect();
      return () => { active = false; clearTimeout(timer); window.removeEventListener("auth:expired", renew); };
    }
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
  }, [attempt]);

  async function logout() {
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

  if (view === "loading" || view === "presentation-error") return (
    <main className="auth-loading" role="status">
      <img src="/logo.png" alt="" />
      <strong>Умный поиск</strong>
      <span>{DEMO_MODE ? notice || "Открываем презентационный стенд…" : "Проверяем вход…"}</span>
      {view === "presentation-error" && <button onClick={() => { setView("loading"); setNotice(""); setAttempt(n => n + 1); }}>Попробовать снова</button>}
    </main>
  );

  if (view === "auth") return <AuthScreen
    notice={notice}
    onAuthenticated={(current) => { setUser(current); setNotice(""); setLogoutError(""); setView("chat"); }}
    onGuest={() => { setUser(null); setView("chat"); }}
  />;

  return <>
    {DEMO_MODE && <DemoTour onHome={() => setView("chat")} />}
    {view === "admin" && user?.role === "admin" && <AdminPanel demoSection={demoSection} user={user} onBack={() => setView("chat")} onLogout={DEMO_MODE ? undefined : logout} logoutBusy={logoutBusy} logoutError={logoutError} />}
    <div style={{ height: "100%", display: view === "admin" ? "none" : "block" }}>
    <App
    onAdmin={() => setView("admin")}
    key={user ? `user-${user.id}` : "guest"}
    user={user}
    onLogin={() => { setNotice(""); setView("auth"); }}
    onLogout={DEMO_MODE ? undefined : logout}
    logoutBusy={logoutBusy}
    logoutError={logoutError}
  />
    </div>
  </>;
}

