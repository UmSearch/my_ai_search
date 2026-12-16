import { useEffect, useState } from "react";
import { searchConversationHistory } from "../api/client";
import { ROLE_LABELS } from "./AuthScreen";

function formatRelativeTime(
  dateString
) {
  if (!dateString) {
    return "";
  }

  const diff =
    Date.now() -
    new Date(
      dateString
    ).getTime();

  const minutes =
    Math.floor(
      diff / 60000
    );

  if (minutes < 1) {
    return "сейчас";
  }

  if (minutes < 60) {
    return `${minutes} мин`;
  }

  const hours =
    Math.floor(
      minutes / 60
    );

  if (hours < 24) {
    return `${hours} ч`;
  }

  return `${Math.floor(
    hours / 24
  )} д`;
}


export default function Sidebar({
  user,
  onLogin,
  onLogout,
  logoutBusy,
  logoutError,
  open,
  mobile = false,

  conversations,

  activeConversationId,

  onToggle,

  onSelectConversation,

  onNewConversation,

  onOpenAbout,

  onOpenTickets,
  ticketCount = 0,
}) {
  const [query, setQuery] = useState("");
  const [remote, setRemote] = useState({ query: "", ids: [], state: "" });
  const normalized = query.trim().toLocaleLowerCase("ru");
  const idsKey = conversations.map((item) => item.id).join(",");
  useEffect(() => {
    if (!normalized) return;
    const controller = new AbortController();
    let active = true;
    setRemote({ query: normalized, ids: [], state: "loading" });
    const timer = setTimeout(async () => {
      try {
        const ids = idsKey.split(",").filter(Boolean);
        const found = [];
        for (let i = 0; i < ids.length; i += 500) {
          found.push(...await searchConversationHistory(normalized, ids.slice(i, i + 500), controller.signal));
        }
        if (active) setRemote({ query: normalized, ids: found, state: "done" });
      } catch {
        if (active) setRemote({ query: normalized, ids: [], state: "error" });
      }
    }, 300);
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [normalized, idsKey]);
  const matching = new Set(remote.query === normalized ? remote.ids : []);
  const visible = conversations.filter((item) => !normalized || matching.has(item.id) ||
    [item.title, item.preview].some((value) => String(value || "").toLocaleLowerCase("ru").includes(normalized)));
  return (
    <aside
      id="history-panel"
      role={mobile && open ? "dialog" : undefined}
      aria-modal={mobile && open ? true : undefined}
      aria-label="История диалогов"
      inert={mobile && !open ? true : undefined}
      className={[
        "sidebar",

        open
          ? "is-open"
          : "is-collapsed",
      ].join(" ")}
    >

      <button
        type="button"

        className="sidebar-toggle"
        aria-label={mobile ? "Закрыть историю" : "Переключить панель диалогов"}

        onClick={
          onToggle
        }

        title={
          open
            ? "Свернуть панель"
            : "Развернуть панель"
        }
      >
        {open
          ? "‹"
          : "›"}
      </button>

      <button type="button" className="sidebar-brand" onClick={onOpenAbout} title="О проекте">
        <img src="/logo.png" alt="Умный поиск" />
        <div className="sidebar-brand__text">
          <strong>Умный поиск</strong>
          <span>LAVR · 1С:ERP</span>
        </div>
      </button>

      {user && !mobile && (
        <button type="button" className="my-tickets-button" onClick={onOpenTickets} aria-label="Мои заявки">
          Мои заявки
          <span>{ticketCount}</span>
        </button>
      )}

      <div className="sidebar-heading">
        <h2>Диалоги</h2>
        <button type="button" className="new-chat-button" onClick={onNewConversation} title="Новый диалог">+</button>
      </div>

      {open && <div style={{ padding: "0 12px 8px" }}>
        <input type="search" aria-label="Поиск по истории диалогов" placeholder="Поиск по диалогам…" maxLength={200}
          value={query} onChange={(event) => setQuery(event.target.value)}
          style={{ width: "100%", boxSizing: "border-box", padding: "8px", border: "1px solid #b9c9c1", borderRadius: 8 }} />
        {normalized && remote.query === normalized && remote.state === "loading" && <small role="status">Ищем в сообщениях…</small>}
        {normalized && remote.query === normalized && remote.state === "error" && <small role="alert">Поиск в сообщениях недоступен. Показаны совпадения по названию.</small>}
      </div>}
      <div className="conversation-list">
        {normalized && !visible.length && remote.query === normalized && remote.state === "done" && <p role="status">Диалоги не найдены</p>}
        {visible.map((conversation) => {
          const active = conversation.id === activeConversationId;
          return (
            <button
              key={conversation.id}
              type="button"
              className={["conversation-item", active ? "is-active" : ""].join(" ")}
              onClick={() => onSelectConversation(conversation.id)}
            >
              <span className="conversation-item__marker" />
              <div className="conversation-item__body">
                <div className="conversation-item__top">
                  <strong>{conversation.title}</strong>
                  <span>{formatRelativeTime(conversation.updated_at)}</span>
                </div>
                <p>{conversation.preview || "Новый диалог"}</p>
              </div>
            </button>
          );
        })}
      </div>

      <div className="sidebar-account">
        <div className="sidebar-account__identity">
          <span className="sidebar-account__avatar" aria-hidden="true">{user ? user.email.charAt(0).toUpperCase() : "○"}</span>
          <div className="sidebar-account__text">
            <strong title={user?.email}>{user?.email || "Гостевой доступ"}</strong>
            <span>{user ? ROLE_LABELS[user.role] || "Пользователь" : "Без регистрации"}</span>
          </div>
        </div>
        <button type="button" className="sidebar-account__action" disabled={logoutBusy} onClick={user ? onLogout : onLogin} title={user ? "Выйти из аккаунта" : "Войти в аккаунт"} aria-label={user ? "Выйти из аккаунта" : "Войти в аккаунт"}>
          {logoutBusy ? "…" : user ? "Выйти" : "Войти"}
        </button>
        {logoutError && <p className="sidebar-account__error" role="alert">{logoutError}</p>}
      </div>
    </aside>
  );
}
